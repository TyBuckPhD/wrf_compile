from __future__ import annotations

import shutil
import time
from pathlib import Path

from build_scripts.common import clone_repo, divider, format_duration, log, reset_log, run, run_with_input, section
from build_scripts.config import Config, Workspace
from build_scripts.diagnostics import prepare_diagnostics, verify_diagnostics, verify_nczarr
from build_scripts.verify import invalid_executable, wps_executables, wgrib2_executable, wrf_executables


WRF_REPO = "https://github.com/wrf-model/WRF.git"
WPS_REPO = "https://github.com/wrf-model/WPS.git"
WGRIB2_REPO = "https://github.com/NOAA-EMC/wgrib2.git"


def patch_wrf_configure(configure_path: Path) -> None:
    content = configure_path.read_text()
    updated = content.replace("-w -O3 -c  -DMACOS", "-std=gnu89 -w -O3 -c  -DMACOS")
    configure_path.write_text(updated)


def build_model(config: Config, workspace: Workspace, env: dict[str, str], log_path) -> None:
    env = env.copy()
    # The GRIB makefiles append DEBUG directly to compiler commands.
    env.pop("DEBUG", None)
    started = time.monotonic()
    section("🔄 Building WRF and WPS", log_path)
    log("⚠️ Does NetCDF have parallel enabled?: yes", log_path)
    divider(log_path)

    log("⏳ Cloning WRF repository", log_path)
    cloned_wrf = clone_repo(WRF_REPO, workspace.wrf, config.versions["wrf"], log_path)
    if not cloned_wrf:
        log("ℹ️ WRF repository already exists", log_path)
    if config.diagnostics:
        verify_nczarr(workspace.dependencies / "netcdf")
    prepare_diagnostics(workspace.wrf, config.diagnostics, log_path)

    wrf_configure_log = workspace.logs / "wrf.configure.log"
    reset_log(wrf_configure_log)
    log("🔄 Configuring WRF with compiler option 35 and basic nesting", log_path)
    log(f"📝 Log: {wrf_configure_log.name}", log_path)

    run_with_input(
        ["./configure"],
        "35\n1\n",
        cwd=workspace.wrf,
        env=env,
        log_path=wrf_configure_log,
    )
    wrf_configuration = workspace.wrf / "configure.wrf"
    if not wrf_configuration.is_file():
        raise RuntimeError(f"WRF configuration failed. See {wrf_configure_log}")
    if config.gcc_major >= 15:
        patch_wrf_configure(wrf_configuration)
        log("🔧 Patched configure.wrf for GNU89 C compilation", log_path)

    wrf_compile_log = workspace.logs / "wrf.compile.log"
    if config.assimilation:
        # WRFDA+ replays the boundary object's preprocessing and compile commands.
        # Force make to emit them in this build's log even on an incremental build.
        (workspace.wrf / "dyn_em/module_bc_em.o").unlink(missing_ok=True)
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
    if config.diagnostics:
        verify_diagnostics(workspace.wrf / "main" / "wrf.exe")
    log("✅ WRF compiled successfully", log_path)
    log("✅ WRF build complete", log_path)
    divider(log_path)

    log("⏳ Cloning WPS repository", log_path)
    cloned_wps = clone_repo(WPS_REPO, workspace.wps, config.versions["wps"], log_path)
    if not cloned_wps:
        log("ℹ️ WPS repository already exists", log_path)

    wps_configure_log = workspace.logs / "wps.configure.log"
    reset_log(wps_configure_log)
    log("🔄 Configuring WPS with configuration: 19", log_path)
    log(f"📝 Log: {wps_configure_log.name}", log_path)
    wps_env = env | {"WRF_DIR": str(workspace.wrf)}

    run_with_input(
        ["./configure"],
        "19\n",
        cwd=workspace.wps,
        env=wps_env,
        log_path=wps_configure_log,
    )
    if not (workspace.wps / "configure.wps").is_file():
        raise RuntimeError(f"WPS configuration failed. See {wps_configure_log}")

    wps_compile_log = workspace.logs / "wps.compile.log"
    reset_log(wps_compile_log)
    log("⏳ Compiling WPS", log_path)
    log(f"📝 Log: {wps_compile_log.name}", log_path)
    run(
        ["./compile"],
        cwd=workspace.wps,
        env=wps_env,
        log_path=wps_compile_log,
    )
    missing_wps = invalid_executable(wps_executables(workspace))
    if missing_wps:
        raise RuntimeError(f"WPS compile did not produce {missing_wps}. See {wps_compile_log}")
    log("✅ WPS compiled successfully", log_path)
    log("✅ WPS build complete", log_path)
    divider(log_path)
    log(f"⏰ WRF/WPS compilation took: {format_duration(time.monotonic() - started)}", log_path)


def build_wgrib2(config: Config, workspace: Workspace, env: dict[str, str], log_path) -> None:
    started = time.monotonic()
    version = config.versions["wgrib2"]
    section(f"🔄 Building wgrib2 v{version}", log_path)

    wgrib2_log = workspace.logs / "wgrib2.log"
    reset_log(wgrib2_log)
    log(f"📝 Log: {wgrib2_log.name}", log_path)

    source = workspace.downloads / f"wgrib2-{version}"
    cloned = clone_repo(WGRIB2_REPO, source, version, wgrib2_log)
    if not cloned:
        log("ℹ️ wgrib2 source already exists", log_path)

    build_dir = source / "build"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir()

    wgrib2_env = env.copy()
    wgrib2_env["CC"] = "gcc"
    wgrib2_env["CXX"] = "g++"
    wgrib2_env.pop("FC", None)

    log("⏳ Configuring wgrib2", log_path)
    log("🔧 Using -std=gnu17 for GCC 15 K&R C compatibility; BUILD_SHARED_LIB=OFF to avoid gctpc link failure on macOS", log_path)
    run(
        [
            "cmake",
            "..",
            f"-DCMAKE_INSTALL_PREFIX={workspace.wgrib2}",
            "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_C_FLAGS=-std=gnu17",
            "-DBUILD_SHARED_LIB=OFF",
        ],
        cwd=build_dir,
        env=wgrib2_env,
        log_path=wgrib2_log,
    )

    log("⏳ Compiling wgrib2", log_path)
    run(["make", "-j", str(config.jobs)], cwd=build_dir, env=wgrib2_env, log_path=wgrib2_log)
    run(["make", "install"], cwd=build_dir, env=wgrib2_env, log_path=wgrib2_log)
    shutil.rmtree(source)

    if invalid_executable([wgrib2_executable(workspace)]):
        raise RuntimeError(f"wgrib2 compile did not produce expected executable. See {wgrib2_log}")

    log(f"✅ wgrib2 installed to: {workspace.wgrib2}", log_path)
    divider(log_path)
    log(f"⏰ wgrib2 compilation took: {format_duration(time.monotonic() - started)}", log_path)
