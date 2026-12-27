"""Build and install the native and coupled assimilation components together."""

from __future__ import annotations

import os
import shutil
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from build_scripts.common import format_duration, log, reset_log, run, section
from build_scripts.config import Config, Workspace
from build_scripts.diagnostics import verify_diagnostics
from build_scripts.verify import invalid_executable

REPO = Path(__file__).resolve().parents[1]
COMPONENTS = ("WRFDA", "WRFDA+")
PROGRAMS = (
    "WRFDA/var/obsproc/src/obsproc.exe",
    "WRFDA/var/build/da_wrfvar.exe",
    "WRFDA/var/build/da_update_bc.exe",
    "WRFDA+/bin/wrf.exe",
)
RESOURCES = (
    "WRFDA/var/run/be.dat.cv3",
    "WRFDA/run/LANDUSE.TBL",
    "WRFDA/var/obsproc/msfc.tbl",
    "WRFDA/var/obsproc/obserr.txt",
    "WRFDA/var/obsproc/namelist.obsproc.3dvar.wrfvar-tut",
    "WRFDA/var/test/tutorial/namelist.input",
    "WRFDA+/build.py",
    "WRFDA+/module_bc_em.patch",
    "WRFDA+/wrfda_plus/__init__.py",
    "WRFDA+/wrfda_plus/channels.py",
    "WRFDA+/wrfda_plus/lateral.py",
    "WRFDA+/wrfda_plus/profile.py",
    "WRFDA+/wrfda_plus/remap.py",
)


def verify_assimilation(root: Path, diagnostics: bool) -> None:
    missing = invalid_executable([root / name for name in PROGRAMS])
    if missing:
        raise RuntimeError(f"Missing or invalid assimilation executable: {missing}")
    for name in RESOURCES:
        path = root / name
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"Missing or empty assimilation resource: {path}")
        if path.suffix == ".py":
            compile(path.read_bytes(), str(path), "exec")
    coupled = root / "WRFDA+/bin/wrf.exe"
    if b"WRF_D01_ABSORPTION" not in coupled.read_bytes():
        raise RuntimeError(f"Missing WRFDA+ boundary treatment in {coupled}")
    if diagnostics:
        verify_diagnostics(coupled)


def _relative_links(native: Path) -> None:
    # WRFDA creates absolute symlinks to its own generated includes. Keep them
    # valid when moving the staged installation into its permanent directory.
    for directory, dirs, files in os.walk(native):
        for name in dirs + files:
            link = Path(directory) / name
            if link.is_symlink():
                target = link.readlink()
                if target.is_relative_to(native):
                    link.unlink()
                    link.symlink_to(os.path.relpath(target, directory))


def _install(stage: Path, workspace: Workspace, diagnostics: bool, log_path: Path) -> None:
    previous = [workspace.root / name for name in COMPONENTS if (workspace.root / name).exists()]
    with ExitStack() as rollback:
        if previous:
            backup = Path(mkdtemp(prefix="previous-assimilation-", dir=workspace.build))
            log(f"Saving previous assimilation installation in {backup}", log_path)
            for old in previous:
                saved = old.rename(backup / old.name)
                rollback.callback(saved.rename, old)
        for name in COMPONENTS:
            installed = (stage / name).rename(workspace.root / name)
            rollback.callback(installed.rename, stage / name)
        verify_assimilation(workspace.root, diagnostics)
        rollback.pop_all()


def build_assimilation(config: Config, workspace: Workspace, log_path: Path) -> None:
    started = time.monotonic()
    section("Building WRFDA and WRFDA+", log_path)
    for name in COMPONENTS:
        path = workspace.root / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise RuntimeError(f"Cannot replace a linked or non-directory installation: {path}")
    if b"WRF_D01_ABSORPTION" in (workspace.wrf / "main/wrf.exe").read_bytes():
        raise RuntimeError("WRFDA+ boundary treatment found in the standard WRF executable")

    with TemporaryDirectory(dir=workspace.root, prefix=".da-") as directory:
        stage = Path(directory)
        native = stage / "WRFDA"
        native_log = workspace.logs / "wrfda.log"
        plus_log = workspace.logs / "wrfda_plus.log"
        reset_log(native_log)
        reset_log(plus_log)
        log(f"Compiling native WRFDA with OBSPROC and CV3. See {native_log}", log_path)
        try:
            run([REPO / "build_wrfda.sh", workspace.root, native], log_path=native_log)
        finally:
            for name in ("config-da.log", "build-da.log"):
                if (native / name).is_file():
                    shutil.copy2(native / name, workspace.logs / name)
        _relative_links(native)
        log(f"Linking WRFDA+ against the new WRF archive. See {plus_log}", log_path)
        run([REPO / "build_wrfda_plus.sh", workspace.root, stage], log_path=plus_log)
        verify_assimilation(stage, config.diagnostics)
        _install(stage, workspace, config.diagnostics, log_path)
    log(f"Verified WRFDA and WRFDA+ in {format_duration(time.monotonic() - started)}", log_path)
