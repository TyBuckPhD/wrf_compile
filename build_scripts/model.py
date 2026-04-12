from __future__ import annotations

import time
from pathlib import Path

from build_scripts.common import clone_repo, divider, format_duration, log, reset_log, run, run_with_input, section
from build_scripts.config import Config, Workspace
from build_scripts.verify import invalid_executable, wps_executables, wrf_executables


WRF_REPO = "https://github.com/wrf-model/WRF.git"
WPS_REPO = "https://github.com/wrf-model/WPS.git"


def patch_wrf_configure(configure_path: Path) -> None:
    content = configure_path.read_text()
    updated = content.replace("-w -O3 -c  -DMACOS", "-std=gnu89 -w -O3 -c  -DMACOS")
    configure_path.write_text(updated)


def build_model(config: Config, workspace: Workspace, env: dict[str, str], log_path) -> None:
    started = time.monotonic()
    section("🔄 Building WRF and WPS", log_path)
    log("⚠️ Does NetCDF have parallel enabled?: yes", log_path)
    divider(log_path)

    log("⏳ Cloning WRF repository", log_path)
    cloned_wrf = clone_repo(WRF_REPO, workspace.wrf, config.versions["wrf"], None)
    if not cloned_wrf:
        log("ℹ️ WRF repository already exists", log_path)

    wrf_configure_log = workspace.logs / "wrf.configure.log"
    reset_log(wrf_configure_log)
    log("🔄 Configuring WRF with model configuration: 35 and compiler option: 1", log_path)
    log(f"📝 Log: {wrf_configure_log.name}", log_path)

    run_with_input(
        ["./configure"],
        "35\n1\n",
        cwd=workspace.wrf,
        env=env,
        log_path=wrf_configure_log,
    )
    if config.gcc_major >= 15:
        patch_wrf_configure(workspace.wrf / "configure.wrf")
        log("🔧 Patched configure.wrf for GNU89 C compilation", log_path)

    wrf_compile_log = workspace.logs / "wrf.compile.log"
    reset_log(wrf_compile_log)
    log("⏳ Compiling WRF", log_path)
    log(f"📝 Log: {wrf_compile_log.name}", log_path)
    run(
        ["./compile", "em_real", "-j", str(config.jobs)],
        cwd=workspace.wrf,
        env=env,
        log_path=wrf_compile_log,
    )
    missing_wrf = invalid_executable(wrf_executables(workspace))
    if missing_wrf:
        raise RuntimeError(f"WRF compile did not produce {missing_wrf}. See {wrf_compile_log}")
    log("✅ WRF compiled successfully", log_path)
    log("✅ WRF build complete", log_path)
    divider(log_path)

    log("⏳ Cloning WPS repository", log_path)
    cloned_wps = clone_repo(WPS_REPO, workspace.wps, config.versions["wps"], None)
    if not cloned_wps:
        log("ℹ️ WPS repository already exists", log_path)

    wps_configure_log = workspace.logs / "wps.configure.log"
    reset_log(wps_configure_log)
    log("🔄 Configuring WPS with configuration: 19", log_path)
    log(f"📝 Log: {wps_configure_log.name}", log_path)

    run_with_input(
        ["./configure"],
        "19\n",
        cwd=workspace.wps,
        env=env,
        log_path=wps_configure_log,
    )

    wps_compile_log = workspace.logs / "wps.compile.log"
    reset_log(wps_compile_log)
    log("⏳ Compiling WPS", log_path)
    log(f"📝 Log: {wps_compile_log.name}", log_path)
    run(
        ["./compile"],
        cwd=workspace.wps,
        env=env,
        log_path=wps_compile_log,
    )
    missing_wps = invalid_executable(wps_executables(workspace))
    if missing_wps:
        raise RuntimeError(f"WPS compile did not produce {missing_wps}. See {wps_compile_log}")
    log("✅ WPS compiled successfully", log_path)
    log("✅ WPS build complete", log_path)
    divider(log_path)
    log(f"⏰ WRF/WPS compilation took: {format_duration(time.monotonic() - started)}", log_path)
