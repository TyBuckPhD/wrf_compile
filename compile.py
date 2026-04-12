#!/usr/bin/env python3

from __future__ import annotations

import shutil
import time
from pathlib import Path

from build_scripts.common import divider, format_duration, log, reset_log, section
from build_scripts.config import build_env, create_gcc_wrapper, ensure_workspace, load_config
from build_scripts.dependencies import build_dependencies
from build_scripts.geog import download_geog
from build_scripts.model import build_model
from build_scripts.verify import verify_executables


def compile_workspace() -> None:
    config_path = Path(__file__).resolve().with_name("wrf.toml")
    config = load_config(config_path)
    workspace = ensure_workspace(config_path.parent.resolve(), config)
    compile_log = workspace.logs / "compile.log"
    reset_log(compile_log)
    started = time.monotonic()

    try:
        section("⏳ Starting WRF compilation pipeline", compile_log)
        shutil.copy2(config_path, workspace.build / "wrf.toml")
        log(f"📝 Copied build config to {workspace.build / 'wrf.toml'}", compile_log)
        divider(compile_log)

        section("🔄 Setting up compiler wrappers", compile_log)
        wrapper_dir = create_gcc_wrapper(workspace.build / "bin", config.gcc_major)
        env = build_env(workspace, wrapper_dir, config.jobs)
        log(f"✅ GCC wrapper setup complete at {wrapper_dir}", compile_log)
        divider(compile_log)

        log("🔄 Writing environment.sh", compile_log)
        log(f"✅ Created environment file at {workspace.dependencies / 'environment.sh'}", compile_log)
        divider(compile_log)

        log(f"📦 Workspace root: {workspace.root}", compile_log)
        log(f"📦 GCC {config.gcc_major}", compile_log)
        log(f"📦 WRF {config.versions['wrf']} | WPS {config.versions['wps']}", compile_log)
        divider(compile_log)

        build_dependencies(config, workspace, env, compile_log)
        build_model(config, workspace, env, compile_log)

        if config.download_geog:
            download_geog(workspace, compile_log)

        verify_executables(workspace, compile_log)
        shutil.rmtree(workspace.downloads, ignore_errors=True)
        log(f"🧹 Removed temporary downloads directory: {workspace.downloads}", compile_log)
        divider(compile_log)
        log(f"⏰ Full compilation took: {format_duration(time.monotonic() - started)}", compile_log)
    except Exception as exc:
        divider(compile_log)
        log(f"❌ Build failed: {exc}", compile_log)
        raise

if __name__ == "__main__":
    compile_workspace()
