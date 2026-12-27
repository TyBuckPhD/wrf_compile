from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from build_scripts.common import log, run


DIAGNOSTICS_VERSION = "4.8.1"
UPSTREAM_COMMIT = "e209f84a1a811424990a8f2f373a0b77c0d35f0d"
PATCH_DIR = Path(__file__).resolve().parents[1] / "wrf_patches" / DIAGNOSTICS_VERSION
MODULES = ("phys/module_diag_gust10.F", "phys/module_diag_convective.F")


def verify_nczarr(netcdf: Path) -> None:
    nc_config = netcdf / "bin/nc-config"
    support = subprocess.check_output([nc_config, "--has-nczarr"], text=True).strip()
    if support != "yes":
        raise RuntimeError(f"Native WRF history requires NetCDF-C with NCZarr support in {netcdf}")


def _apply_patch(source: Path, name: str, log_path: Path, *, overlaps: bool = False) -> None:
    patch = PATCH_DIR / name
    # The second patch changes context beside the diagnostics hunks. Relax only
    # the read-only probe for the first patch, never the actual application.
    probe = ["git", "apply", "--check", "--reverse"]
    if overlaps:
        probe.append("-C0")
    if subprocess.run([*probe, patch], cwd=source, capture_output=True).returncode == 0:
        log(f"Already applied {name}", log_path)
        return
    run(["git", "apply", "--check", patch], cwd=source, log_path=log_path)
    run(["git", "apply", patch], cwd=source, log_path=log_path)


def prepare_diagnostics(source: Path, enabled: bool, log_path: Path) -> None:
    if not enabled:
        if any((source / name).exists() for name in MODULES):
            raise RuntimeError(f"{source} already contains custom diagnostics. Use a clean workspace to disable them.")
        return

    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if commit != UPSTREAM_COMMIT:
        raise RuntimeError(f"The WRF diagnostics patch requires v{DIAGNOSTICS_VERSION} at commit {UPSTREAM_COMMIT}")

    for name in MODULES:
        installed = source / name
        if installed.exists() and installed.read_bytes() != (PATCH_DIR / name).read_bytes():
            raise RuntimeError(f"Local changes in {installed} conflict with the bundled diagnostics")

    _apply_patch(source, "diagnostics.patch", log_path, overlaps=True)
    _apply_patch(source, "zarr.patch", log_path)
    for name in MODULES:
        if not (source / name).exists():
            shutil.copy2(PATCH_DIR / name, source / name)
    log(f"✅ WRF {DIAGNOSTICS_VERSION} diagnostics, compact history and native Zarr ready", log_path)


def verify_diagnostics(executable: Path) -> None:
    symbols = subprocess.check_output(["nm", "-gjU", executable], text=True).splitlines()
    defined = {symbol.strip("_") for symbol in symbols}
    expected = {
        "sample_domain_gust10", "sample_domain_convective", "update_domain_precip",
        "sample_domain_storm_outlook", "apply_domain_storm_support",
        "sample_domain_reflectivity", "capture_domain_reflectivity",
        "module_diag_convective_MOD_storm_winds", "module_diag_convective_MOD_classify_storm",
        "module_domain_MOD_select_history_fields",
        "nl_get_history_fields_filename", "nl_get_history_output_format",
    }
    missing = expected - defined
    if missing:
        raise RuntimeError(f"{executable} is missing diagnostics or history symbols: {', '.join(sorted(missing))}")
    # Check the history route and NCZarr backend as well as the Registry.
    binary = executable.read_bytes()
    if b".zarr#mode=nczarr,file" not in binary or b"proleptic_gregorian" not in binary:
        raise RuntimeError(f"{executable} is missing the native Zarr writer")
