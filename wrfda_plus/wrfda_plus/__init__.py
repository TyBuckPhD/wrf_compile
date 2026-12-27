"""WRFDA+, hourly CV3, with one information path per observation."""

from dataclasses import replace
from datetime import timezone
from pathlib import Path
from shutil import copyfile
from time import monotonic
from netCDF4 import Dataset
import numpy as np
import f90nml

from suite.assimilation import wrfda
from suite.assimilation.sources import atomic_json
from suite.assimilation.wrfda import native, reports
from suite.assimilation.wrfda.handoff import transfer
from suite.runners.outputs import file_times
from suite.runners.process import run_with_workspace_environment

from .remap import inherit, Nest
from .lateral import update
from .channels import accepted, mask
from .profile import write_profile

METHOD = (
    "WRFDA+, WRFDA 4.8.1 CV3, D01 TEMP and pressure, D02 local SYNOP, external-mode relaxation"
)
HERE = Path(__file__).resolve().parent


def inputs(config):
    files = wrfda.inputs(config)
    files["bc"] = files["wrfda"].with_name("da_update_bc.exe")
    files["wrfda_plus"] = HERE.parent / "bin/wrf.exe"
    files.update({p.name: p for p in HERE.glob("*.py")})
    return files


def configure(work, domain):
    path = work / "namelist.input"
    nml = f90nml.read(path)
    cv = nml["wrfvar7"]
    if cv != {"cv_options": 3}:
        raise ValueError("WRFDA+ requires the native CV3 template")
    if domain == 1:
        cv["as2"] = [0.0, 1.0, 1.5]
    else:
        cv["as1"] = cv["as2"] = [0.0005853399533527835, 1 / 3, 1.5]
    nml.write(path, force=True)


def route(stamp, groups, catalog, withheld):
    """Keep original outside SYNOP first. Transfer intact local reports for OBSPROC only."""
    parent, req = reports.export(stamp, groups[1], catalog, withheld)
    child, local = reports.export(stamp, groups[2], catalog, withheld)
    if set(req["synop"]) & set(local["synop"]) or set(req["temp"]) & set(local["temp"]):
        raise ValueError("Non-disjoint station assignment")
    pressure = set()
    lines = child.splitlines(keepends=True)
    n = 4 * len(local["synop"])
    seq = len(req["synop"]) + len(req["temp"])
    for j in range(0, n, 4):
        record = lines[j : j + 4]
        header = record[0]
        if header[120:160].strip() != "FM-12 SYNOP":
            raise ValueError("Invalid LITTLE_R surface record")
        if float(record[1][:13]) > 0:
            pressure.add(header[40:80].strip())
            seq += 1
            record[0] = header[:250] + f"{seq:10d}" + header[260:]
            parent += "".join(record)
    count = 0
    for line in lines[n:]:
        if line[120:160].strip() == "FM-35 TEMP":
            seq += 1
            count += 1
            line = line[:250] + f"{seq:10d}" + line[260:]
        parent += line
    if count != len(local["temp"]):
        raise ValueError("Invalid TEMP report count")
    return {
        1: (
            parent,
            {
                "synop": sorted(req["synop"] + list(pressure)),
                "temp": sorted(req["temp"] + local["temp"]),
            },
        ),
        2: ("".join(lines[:n]), dict(local, temp=[])),
    }, pressure


class Experiment(wrfda.Experiment):
    def __init__(self, context, model, batches, times, stations=None):
        super().__init__(
            context,
            model,
            [b for b in batches if b.domain == 2],
            times,
            stations,
            require_local=False,
        )
        self.root = context.case.wrf_run
        self.template = {i: self.root / f"wrfinput_d0{i}" for i in (1, 2)}
        self.files.update(inputs(context.config))
        for path in self.files.values():
            if not path.is_file():
                raise FileNotFoundError(path)
        # The D02 serializer uses only geographic metadata after partitioning.
        outside = [replace(b, domain=2) for b in batches if b.domain == 1]
        self.parent, self.skipped_parent = reports.select(
            outside, times, context.config.forecast_start
        )
        self.skipped = {"parent": self.skipped_parent, "local": self.skipped}
        dims = model["domains"]
        bc = model["bdy_control"]
        if (
            model["time_control"]["interval_seconds"] != 3600
            or self.width != 5
            or not bc.get("specified")
            or bc.get("spec_zone", 1) != 1
            or bc.get("relax_zone", 4) != 4
            or dims["e_vert"] != [50, 50]
            or dims["time_step"] != 45
            or dims.get("time_step_fract_num", 0)
            or dims.get("use_adaptive_time_step", False)
            or dims["parent_time_step_ratio"] != [1, 3]
            or dims["parent_grid_ratio"] != [1, 3]
            or dims["dx"] != [9000, 3000]
            or dims["dy"] != [9000, 3000]
            or dims.get("numtiles", 1) != 1
        ):
            raise ValueError(
                "WRFDA+ requires hourly boundaries, 9/3 km, 45/15 s, 49 layers and 1+4 boundary rows"
            )
        if not any(self.parent.values()) and not any(self.queues.values()):
            raise ValueError("No eligible observations in the six WRFDA+ cycles")

    def solve(self, domain, stamp, work, inputs, sites):
        text, req = inputs
        (work / "reports.little_r").write_text(text, encoding="ascii")
        for name in ("be.dat", "LANDUSE.TBL", "msfc.tbl", "obserr.txt"):
            (work / name).symlink_to(self.files[name].resolve(strict=True))
        model = {
            s: {k: v[domain - 1] if isinstance(v, list) else v for k, v in self.model[s].items()}
            for s in ("physics", "dynamics")
        }
        native.namelists(self.files, work, stamp, model)
        configure(work, domain)
        for stage in ("obsproc", "wrfda"):
            log = work / f"{stage}.log"
            solver = self.files[stage]
            ret = run_with_workspace_environment(self.workspace, [str(solver)], work, log)
            if ret.returncode:
                raise RuntimeError(f"{stage} failed, see {log}")
            if stage == "obsproc":
                mask(
                    work / f"obs_gts_{stamp:{native.FORMAT}}.3DVAR",
                    work / "ob.ascii",
                    sites,
                    domain,
                )
        result = native.diagnostics(work, req, stamp)
        if file_times(work / "wrfvar_output") != [stamp]:
            raise RuntimeError("Wrong WRFDA analysis time")
        paired = accepted(work)
        if len(paired) != result["used"].get("synop", 0):
            raise RuntimeError("Inconsistent WRFDA scalar count")
        if domain == 1:
            if any(k != "p" for s, k in paired if s in sites):
                raise RuntimeError("D01 used a non-pressure local observation")
        elif any(k == "p" for s, k in paired) or result["used"].get("sound"):
            raise RuntimeError("D02 used a D01 observation")
        report = dict(requested=req, **result)
        atomic_json(work / "audit.json", report)
        return report, paired

    def analyse(self, stamp, background, work):
        start = monotonic()
        work.mkdir()
        targets = {d: work / path.name for d, path in background.items()}
        if set(background) != {1, 2} or any(file_times(f) != [stamp] for f in background.values()):
            raise ValueError("Invalid WRFDA+ background")
        groups = {1: self.parent[stamp], 2: self.queues[stamp]}
        report = dict(
            analysis_time_utc=stamp.replace(tzinfo=timezone.utc).isoformat(),
            receipts=[
                dict(
                    domain=i,
                    source=b.observation.name,
                    time=b.ready.isoformat(),
                    basis=b.availability_basis,
                )
                for i, group in groups.items()
                for b in group
            ],
        )
        parent, child = work / "parent", work / "child"
        parent.mkdir()
        native.first_guess(self.template[1], background[1], parent / "fg", stamp, domain=1)
        report["external_speed_ms"] = write_profile(parent / "fg", work)
        if not any(groups.values()):
            for i, path in background.items():
                copyfile(path, targets[i])
            report.update(status="no eligible observations", used={})
        else:
            routing, sites = route(stamp, groups, self.catalog, self.withheld)
            child.mkdir()
            p = c = {"used": {}}
            outer, inner = {}, {}
            changes1, bc, inherited = None, None, None
            if routing[1][0]:
                p, outer = self.solve(1, stamp, parent, routing[1], sites)
                changes1 = transfer(
                    background[1], parent / "wrfvar_output", targets[1], stamp, self.width, domain=1
                )
                # da_update_bc requires the actual post-handoff state in wrfinput format.
                native.first_guess(
                    targets[1] if background[1] == self.template[1] else self.template[1],
                    targets[1],
                    parent / "analysis.nc",
                    stamp,
                    domain=1,
                )
                bc = update(
                    work / "boundary",
                    self.workspace,
                    self.files["bc"],
                    parent / "analysis.nc",
                    self.root / "wrfbdy_d01",
                    stamp,
                )
            else:
                copyfile(background[1], targets[1])
            native.first_guess(self.template[2], background[2], work / "prior.nc", stamp)
            if routing[1][0]:
                inherited = inherit(
                    parent / "fg", parent / "wrfvar_output", work / "prior.nc", child / "fg"
                )
            else:
                copyfile(work / "prior.nc", child / "fg")
            result = child / "fg"
            if routing[2][0]:
                c, inner = self.solve(2, stamp, child, routing[2], sites)
                result = child / "wrfvar_output"
            if outer.keys() & inner.keys():
                raise RuntimeError("Duplicate accepted station-channel across nests")
            # Apply the TOTAL change relative to the original D02 state once, on both time levels.
            changes2 = transfer(background[2], result, targets[2], stamp, self.width)
            with (
                Dataset(parent / "fg") as bg,
                Dataset(parent / ("analysis.nc" if bc else "fg")) as da,
                Dataset(work / "prior.nc") as base,
                Dataset(targets[2]) as final,
            ):
                nest = Nest(bg, base)
                projected = nest.project(da["PSFC"][0] - bg["PSFC"][0])
                diff = final["PSFC"][0] - base["PSFC"][0] - projected
                y, x = np.indices(diff.shape)
                rim = (
                    np.minimum.reduce([x, y, diff.shape[0] - 1 - y, diff.shape[1] - 1 - x])
                    <= self.width
                )
                rms = float(np.sqrt(np.mean(diff[rim] ** 2)))
            report.update(
                status="analysed",
                used={"parent": p["used"], "child": c["used"]},
                parent=p,
                child=c,
                rerouted_pressure=sorted(sites),
                accepted_rerouted_pressure=sorted(s for s, k in outer if s in sites and k == "p"),
                inherited=inherited,
                boundary=bc,
                rim_psfc_rms_pa=rms,
                increments={"parent": changes1, "child": changes2},
            )
        report["wall_seconds"] = monotonic() - start
        atomic_json(work / "analysis.json", report)
        return targets, report
