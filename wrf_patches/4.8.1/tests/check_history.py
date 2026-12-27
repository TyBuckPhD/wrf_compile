"""Compile a tiny client of each WRF history library and check its actual files."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import netCDF4
import numpy as np
import xarray as xr

from build_scripts.config import build_env, workspace_paths
from build_scripts.diagnostics import verify_diagnostics, verify_nczarr


def check_output(out: Path) -> dict[str, bytes]:
    store = out / "d02.zarr"
    dates = ["2024-02-29_23:50:00", "2024-03-01_00:00:00"]
    frame, j, i = np.indices((2, 102, 102)) + 1
    temp = np.float32(270 + frame + (i + 2 * j) / 16)
    fields = {"T2": temp, "STORM_RISK": temp.astype("i4") % 4}
    with (
        xr.open_zarr(store, consolidated=False, chunks=None, mask_and_scale=False) as z,
        netCDF4.Dataset(out / "history.nc") as nc,
    ):
        expected_time = np.array([d.replace("_", "T") for d in dates], dtype="datetime64[s]")
        np.testing.assert_array_equal(z.time.values, expected_time)
        assert z.time.encoding["calendar"] == "proleptic_gregorian"
        assert z.time.encoding["units"] == "seconds since 1970-01-01 00:00:00"
        np.testing.assert_array_equal(netCDF4.chartostring(nc["Times"][:]), dates)
        for name, expected in fields.items():
            np.testing.assert_array_equal(z[name].values, expected)
            np.testing.assert_array_equal(nc[name][:], expected)
            assert z[name].dims == ("time", "south_north", "west_east")
            assert nc[name].dimensions == ("Time", "south_north", "west_east")
            assert z[name].dtype == nc[name].dtype == expected.dtype
            metadata = json.loads((store / name / ".zarray").read_text())
            assert metadata["chunks"] == [1, 51, 51]
            codec = metadata["compressor"]
            assert codec["id"] == "zlib" and int(codec["level"]) == 2
    return {str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()}


def exercise(root: Path) -> dict[str, bytes]:
    ws = workspace_paths(root.resolve())
    env = build_env(ws, ws.build / "bin", 1)
    verify_nczarr(ws.dependencies / "netcdf")
    verify_diagnostics(ws.wrf / "main/wrf.exe")
    with TemporaryDirectory() as tmp:
        exe = Path(tmp) / "test"
        out = Path(tmp) / "output"
        out.mkdir()
        subprocess.run(
            [
                "gfortran",
                "-fcheck=all",
                f"-I{ws.wrf / 'inc'}",
                Path(__file__).with_name("history_io.F90"),
                ws.wrf / "external/io_netcdf/libwrfio_nf.a",
                f"-L{ws.dependencies / 'netcdf/lib'}",
                "-lnetcdff",
                "-lnetcdf",
                "-o",
                exe,
            ],
            env=env,
            check=True,
        )
        subprocess.run([exe, out], env=env, check=True)
        files = check_output(out)
        print(f"{ws.root} passed. Verified T2, STORM_RISK, timestamps, chunks and compression.")
        return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("comparison", type=Path, nargs="?")
    args = parser.parse_args()
    reference = exercise(args.workspace)
    if args.comparison:
        candidate = exercise(args.comparison)
        changed = [k for k in reference.keys() | candidate.keys() if reference.get(k) != candidate.get(k)]
        if changed:
            raise AssertionError(f"Files differ between builds: {sorted(changed)}")
        print(f"All {len(reference)} files in the Zarr and NetCDF outputs are byte-identical.")
