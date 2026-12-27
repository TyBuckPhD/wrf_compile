"""Reconstruct the patched sources in a scratch clone of an installed WRF tree."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from build_scripts.diagnostics import MODULES, PATCH_DIR, UPSTREAM_COMMIT, prepare_diagnostics


def check_patches(installed: Path, tmp: Path) -> None:
    source = tmp / "WRF"
    log = tmp / "prepare.log"
    patches = [PATCH_DIR / name for name in ("diagnostics.patch", "zarr.patch")]
    paths = sorted(
        {
            line.split(" b/")[1]
            for patch in patches
            for line in patch.read_text().splitlines()
            if line.startswith("diff --git ")
        }
    )
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", installed, source], check=True)
    subprocess.run(["git", "checkout", "-q", "--detach", UPSTREAM_COMMIT], cwd=source, check=True)

    def compare() -> None:
        for path in [*paths, *MODULES]:
            if (source / path).read_bytes() != (installed / path).read_bytes():
                raise AssertionError(f"Reconstructed source differs from reference in {path}")

    prepare_diagnostics(source, False, log)
    assert not any((source / name).exists() for name in MODULES)
    prepare_diagnostics(source, True, log)
    compare()
    prepare_diagnostics(source, True, log)
    compare()
    subprocess.run(["git", "apply", "--reverse", patches[1]], cwd=source, check=True)
    prepare_diagnostics(source, True, log)
    compare()
    print(
        f"Fresh, repeated and diagnostics-only installs match all {len(paths)} sources and {len(MODULES)} modules."
    )
    try:
        prepare_diagnostics(source, False, log)
    except RuntimeError as error:
        assert "clean workspace" in str(error)
    else:
        raise AssertionError("Disabled patching accepted a patched tree")

    writer = source / "external/io_netcdf/wrf_io.F90"
    edited = writer.read_bytes().replace(b"proleptic_gregorian", b"custom_calendar")
    writer.write_bytes(edited)
    try:
        prepare_diagnostics(source, True, log)
    except subprocess.CalledProcessError as error:
        assert "--check" in error.cmd and error.cmd[-1] == str(patches[1])
        assert writer.read_bytes() == edited
    else:
        raise AssertionError("A conflicting local change was accepted")
    print("Rejected a disabled rebuild and a conflicting writer edit. Preserved local changes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installed_wrf", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        check_patches(args.installed_wrf.resolve(), Path(directory))
