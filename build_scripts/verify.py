from __future__ import annotations

import os
from pathlib import Path

from build_scripts.common import divider, log, section
from build_scripts.config import Workspace


def wrf_executables(workspace: Workspace) -> list[Path]:
    return [
        workspace.wrf / "main" / "wrf.exe",
        workspace.wrf / "main" / "real.exe",
        workspace.wrf / "main" / "ndown.exe",
        workspace.wrf / "main" / "tc.exe",
    ]


def wps_executables(workspace: Workspace) -> list[Path]:
    return [
        workspace.wps / "geogrid" / "geogrid.exe",
        workspace.wps / "ungrib" / "ungrib.exe",
        workspace.wps / "metgrid" / "metgrid.exe",
    ]


def invalid_executable(executables: list[Path]) -> Path | None:
    for executable in executables:
        if not executable.is_file() or not os.access(executable, os.X_OK) or executable.stat().st_size == 0:
            return executable
    return None


def verify_executables(workspace: Workspace, log_path) -> None:
    section("🔄 Running post-build tests for WRF/WPS executables", log_path)
    divider(log_path)

    for executable in wrf_executables(workspace):
        if invalid_executable([executable]):
            raise RuntimeError(f"Missing or invalid executable: {executable}")
        log(f"✅ {executable.relative_to(workspace.root)} exists and is built correctly", log_path)
    log("✅ All WRF executable tests passed successfully", log_path)
    divider(log_path)

    for executable in wps_executables(workspace):
        if invalid_executable([executable]):
            raise RuntimeError(f"Missing or invalid executable: {executable}")
        log(f"✅ {executable.relative_to(workspace.root)} exists and is built correctly", log_path)
    log("✅ All WRF/WPS executable tests passed successfully", log_path)
