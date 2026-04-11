from __future__ import annotations

import time

from build_scripts.common import clone_repo, divider, format_duration, log, reset_log, run, run_with_input, section
from build_scripts.config import Config, Workspace


WRF_REPO = "https://github.com/wrf-model/WRF.git"
WPS_REPO = "https://github.com/wrf-model/WPS.git"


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
    log("✅ WPS compiled successfully", log_path)
    log("✅ WPS build complete", log_path)
    divider(log_path)
    log(f"⏰ WRF/WPS compilation took: {format_duration(time.monotonic() - started)}", log_path)
