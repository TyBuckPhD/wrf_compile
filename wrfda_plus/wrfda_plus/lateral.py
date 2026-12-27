"""Update precisely one hourly WRF boundary interval using native WRFDA."""

from shutil import copyfile

from netCDF4 import Dataset
import numpy as np

from suite.runners.outputs import file_times
from suite.runners.process import run_with_workspace_environment

FIELDS = ("MU", "U", "V", "PH", "T", "QVAPOR")
SIDES = ("XS", "XE", "YS", "YE")


def update(work, workspace, exe, analysis, source, stamp):
    work.mkdir()
    times = file_times(source)
    i = times.index(stamp)
    if i + 1 >= len(times):
        raise ValueError("Missing next boundary time")
    dt = (times[i + 1] - stamp).total_seconds()
    if dt != 3600 or file_times(analysis) != [stamp]:
        raise ValueError("Expected an aligned hourly boundary interval")
    # da_update_bc updates its first time record. Isolate this interval,
    # preserving all other GFS records for WRF's time lookup on restart.
    stage = work / "interval.nc"
    with Dataset(source) as ds, Dataset(stage, "w", format="NETCDF4") as grid:
        grid.setncatts({k: ds.getncattr(k) for k in ds.ncattrs() if k != "_NCProperties"})
        for key, dim in ds.dimensions.items():
            grid.createDimension(key, None if dim.isunlimited() else len(dim))
        for key, var in ds.variables.items():
            assert var.dimensions[0] == "Time"
            v = grid.createVariable(key, var.dtype, var.dimensions)
            v.setncatts({k: var.getncattr(k) for k in var.ncattrs() if k != "_FillValue"})
            v[0:2] = var[i : i + 2]
    copyfile(analysis, work / "input.nc")
    (work / "parame.in").write_text("""&control_param
 da_file='input.nc',
 wrf_bdy_file='interval.nc',
 domain_id=1,
 update_lateral_bdy=.true.,
 update_low_bdy=.false.,
 update_lsm=.false.,
 var4d_lbc=.false.,
/
""")
    log = work / "update.log"
    result = run_with_workspace_environment(workspace, [str(exe)], work, log)
    text = log.read_text()
    if (
        result.returncode
        or "*** Update_bc completed successfully ***" not in text
        or "Lateral boundary tendency updated." not in text
    ):
        raise RuntimeError(f"Boundary update failed, see {log}")
    target = work / "wrfbdy_d01"
    copyfile(source, target)
    residual = {}
    with Dataset(target, "r+") as dest, Dataset(stage) as patch, Dataset(analysis) as state:
        mu = state["MU"][0]
        for side in SIDES:
            for field in FIELDS:
                a, b = field + "_B" + side, field + "_BT" + side
                old, rate = (np.asarray(dest[k][i], float) for k in (a, b))
                new, tend = (np.asarray(patch[k][0], float) for k in (a, b))
                err = abs((old + dt * rate) - (new + dt * tend))
                # Account for float32 rounding in the stored state and tendency.
                scale = abs(old) + abs(new) + dt * (abs(rate) + abs(tend))
                if not np.all(np.isfinite(err) & (err <= np.finfo("f4").eps * scale)):
                    raise ValueError(f"Boundary endpoint changed for {a}")
                if field == "MU":
                    n = len(new)
                    expected = {
                        "XS": mu[:, :n].T,
                        "XE": mu[:, -n:][:, ::-1].T,
                        "YS": mu[:n, :],
                        "YE": mu[-n:, :][::-1],
                    }[side]
                    np.testing.assert_array_equal(new, expected)
                dest[a][i], dest[b][i] = new, tend
                residual[a] = float(err.max())
    return dict(interval=i, max_endpoint_roundoff=residual)
