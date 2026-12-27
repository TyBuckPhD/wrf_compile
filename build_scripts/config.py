from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
import tomllib

from build_scripts.diagnostics import DIAGNOSTICS_VERSION

DEFAULT_VERSIONS = {
    "wrf": DIAGNOSTICS_VERSION,
    "wps": "4.7.0",
    "mpich": "4.3.0",
    "hdf5": "1.14.6",
    "netcdf_c": "4.9.3",
    "netcdf_fortran": "4.6.2",
    "pnetcdf": "1.14.0",
    "zlib": "1.3.1",
    "libpng": "1.6.47",
    "jasper": "1.900.1",
    "wgrib2": "3.5.0",
}

DEFAULT_BUILD = {
    "jobs": 8,
    "download_geog": False,
}

DEFAULT_TOOLCHAIN = {
    "gcc": 15,
}


@dataclass
class Config:
    workspace_root: Path
    versions: dict[str, str]
    jobs: int
    download_geog: bool
    gcc_major: int
    diagnostics: bool
    assimilation: bool = True


@dataclass
class Workspace:
    root: Path
    build: Path
    downloads: Path
    logs: Path
    dependencies: Path
    wrf: Path
    wps: Path
    geog: Path
    wgrib2: Path


def resolve_path(base: Path, raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def load_config(config_path: Path) -> Config:
    data = tomllib.loads(config_path.read_text())
    build = DEFAULT_BUILD | data.get("build", {})
    toolchain = DEFAULT_TOOLCHAIN | data.get("toolchain", {})
    versions = DEFAULT_VERSIONS | data.get("versions", {})
    workspace_root = resolve_path(config_path.parent, data["workspace_root"])
    supports_diagnostics = versions["wrf"].removeprefix("v") == DIAGNOSTICS_VERSION
    diagnostics = build.get("diagnostics", supports_diagnostics)
    if not isinstance(diagnostics, bool):
        raise ValueError("build.diagnostics must be a TOML boolean")
    if diagnostics and not supports_diagnostics:
        raise ValueError(f"The bundled diagnostics require WRF {DIAGNOSTICS_VERSION}")
    assimilation = build.get("assimilation", True)
    if not isinstance(assimilation, bool):
        raise ValueError("build.assimilation must be a TOML boolean")
    if assimilation and not supports_diagnostics:
        raise ValueError(f"WRFDA and WRFDA+ require WRF {DIAGNOSTICS_VERSION}. "
                         "Set build.assimilation = false for a base-only build.")
    return Config(
        workspace_root=workspace_root,
        versions=versions,
        jobs=int(build["jobs"]),
        download_geog=bool(build["download_geog"]),
        gcc_major=int(toolchain["gcc"]),
        diagnostics=diagnostics,
        assimilation=assimilation,
    )


def workspace_paths(root: Path) -> Workspace:
    return Workspace(
        root=root,
        build=root / "builds",
        downloads=root / "downloads",
        logs=root / "logs",
        dependencies=root / "dependencies",
        wrf=root / "WRF",
        wps=root / "WPS",
        geog=root / "geog",
        wgrib2=root / "dependencies" / "wgrib2",
    )


def versioned_binary(bin_dir: Path, name: str, major: int) -> Path:
    path = bin_dir / f"{name}-{major}"
    if not path.exists():
        raise FileNotFoundError(f"Missing Homebrew compiler: {path}")
    return path


def create_gcc_wrapper(wrapper_dir: Path, gcc_major: int) -> Path:
    brew_prefix = subprocess.check_output(["brew", "--prefix", "gcc"], text=True).strip()
    bin_dir = Path(brew_prefix) / "bin"
    wrapper_dir.mkdir(parents=True, exist_ok=True)
    for binary in ("gcc", "g++", "gfortran"):
        target = wrapper_dir / binary
        target.unlink(missing_ok=True)
        target.symlink_to(versioned_binary(bin_dir, binary, gcc_major))
    return wrapper_dir


def build_env(workspace: Workspace, wrapper_dir: Path, jobs: int) -> dict[str, str]:
    env = os.environ.copy()
    if sys.platform == "darwin":
        # Use the same deployment target as the native WRFDA builds.
        env.setdefault("MACOSX_DEPLOYMENT_TARGET", "15.0")
    env["WRF_DEP_JOBS"] = str(jobs)
    env["NETCDF"] = str(workspace.dependencies / "netcdf")
    env["GRIB2"] = str(workspace.dependencies / "grib2")
    env["PNETCDF"] = str(workspace.dependencies / "pnetcdf")
    env["MPICH_DIR"] = str(workspace.dependencies / "mpich")
    env["FI_PROVIDER"] = env.get("FI_PROVIDER") or "tcp"
    env["CFLAGS"] = "-O2"
    env["FCFLAGS"] = "-w -fallow-argument-mismatch -O2"
    env["FFLAGS"] = "-w -fallow-argument-mismatch -O2"
    env["LDFLAGS"] = f"-L{workspace.dependencies / 'netcdf/lib'}"
    env["CPPFLAGS"] = f"-I{workspace.dependencies / 'netcdf/include'}"
    env["CC"] = str(workspace.dependencies / "mpich/bin/mpicc")
    env["CXX"] = str(workspace.dependencies / "mpich/bin/mpicxx")
    env["FC"] = str(workspace.dependencies / "mpich/bin/mpifort")
    env["JASPERLIB"] = str(workspace.dependencies / "grib2/lib")
    env["JASPERINC"] = str(workspace.dependencies / "grib2/include")
    env["HDF5"] = str(workspace.dependencies / "netcdf")
    env["PHDF5"] = str(workspace.dependencies / "netcdf")
    env["PATH"] = ":".join(
        [
            str(wrapper_dir),
            str(workspace.dependencies / "mpich/bin"),
            str(workspace.dependencies / "netcdf/bin"),
            str(workspace.wgrib2 / "bin"),
            env.get("PATH", ""),
        ]
    )
    env["DYLD_LIBRARY_PATH"] = ":".join(
        [
            str(workspace.dependencies / "mpich/lib"),
            str(workspace.dependencies / "netcdf/lib"),
            str(workspace.dependencies / "pnetcdf/lib"),
            str(workspace.dependencies / "grib2/lib"),
            env.get("DYLD_LIBRARY_PATH", ""),
        ]
    )
    return env


def write_environment_script(repo_root: Path, workspace: Workspace, jobs: int, gcc_major: int) -> None:
    env_path = workspace.dependencies / "environment.sh"
    env_path.write_text(
        "\n".join(
            [
                f'export REPO_DIR="{repo_root}"',
                f'export WORKSPACE_ROOT="{workspace.root}"',
                f'export DIR="{workspace.dependencies}"',
                f"export WRF_DEP_JOBS={jobs}",
                "",
                f'export NETCDF="{workspace.dependencies / "netcdf"}"',
                f'export GRIB2="{workspace.dependencies / "grib2"}"',
                f'export PNETCDF="{workspace.dependencies / "pnetcdf"}"',
                f'export MPICH_DIR="{workspace.dependencies / "mpich"}"',
                'export FI_PROVIDER="${FI_PROVIDER:-tcp}"',
                f'export WGRIB2_DIR="{workspace.wgrib2}"',
                f'export GCC_WRAPPER_DIR="{workspace.build / "bin"}"',
                f"export GCC_VERSION={gcc_major}",
                "",
                'export CFLAGS="-O2"',
                'export FCFLAGS="-w -fallow-argument-mismatch -O2"',
                'export FFLAGS="-w -fallow-argument-mismatch -O2"',
                'export LDFLAGS="-L${NETCDF}/lib"',
                'export CPPFLAGS="-I${NETCDF}/include"',
                "",
                'export CC="${MPICH_DIR}/bin/mpicc"',
                'export CXX="${MPICH_DIR}/bin/mpicxx"',
                'export FC="${MPICH_DIR}/bin/mpifort"',
                "",
                'export JASPERLIB="${GRIB2}/lib"',
                'export JASPERINC="${GRIB2}/include"',
                'export HDF5="${DIR}/netcdf"',
                'export PHDF5="${DIR}/netcdf"',
                "",
                'export PATH="${GCC_WRAPPER_DIR}:${MPICH_DIR}/bin:${NETCDF}/bin:${WGRIB2_DIR}/bin:${PATH}"',
                'export DYLD_LIBRARY_PATH="${MPICH_DIR}/lib:${NETCDF}/lib:${PNETCDF}/lib:${GRIB2}/lib:${DYLD_LIBRARY_PATH:-}"',
                "",
            ]
        )
    )


def ensure_workspace(repo_root: Path, config: Config) -> Workspace:
    workspace = workspace_paths(config.workspace_root)
    for path in (
        workspace.root,
        workspace.build,
        workspace.build / "bin",
        workspace.downloads,
        workspace.logs,
        workspace.dependencies,
        workspace.dependencies / "netcdf",
        workspace.dependencies / "grib2",
        workspace.dependencies / "pnetcdf",
        workspace.dependencies / "mpich",
        workspace.wgrib2,
    ):
        path.mkdir(parents=True, exist_ok=True)
    write_environment_script(repo_root, workspace, config.jobs, config.gcc_major)
    return workspace
