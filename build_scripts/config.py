from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
import tomllib


DEFAULT_VERSIONS = {
    "wrf": "4.6.1",
    "wps": "4.6.0",
    "mpich": "4.3.0",
    "hdf5": "1.14.6",
    "netcdf_c": "4.9.3",
    "netcdf_fortran": "4.6.2",
    "pnetcdf": "1.14.0",
    "zlib": "1.3.1",
    "libpng": "1.6.47",
    "jasper": "1.900.1",
}

DEFAULT_BUILD = {
    "jobs": 8,
    "download_geog": False,
}


@dataclass
class Config:
    workspace_root: Path
    versions: dict[str, str]
    jobs: int
    download_geog: bool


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


def resolve_path(base: Path, raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def load_config(config_path: Path) -> Config:
    data = tomllib.loads(config_path.read_text())
    build = DEFAULT_BUILD | data.get("build", {})
    versions = DEFAULT_VERSIONS | data.get("versions", {})
    workspace_root = resolve_path(config_path.parent, data["workspace_root"])
    return Config(
        workspace_root=workspace_root,
        versions=versions,
        jobs=int(build["jobs"]),
        download_geog=bool(build["download_geog"]),
    )


def workspace_paths(root: Path) -> Workspace:
    return Workspace(
        root=root,
        build=root / "build",
        downloads=root / "downloads",
        logs=root / "logs",
        dependencies=root / "dependencies",
        wrf=root / "WRF",
        wps=root / "WPS",
        geog=root / "geog",
    )


def latest_versioned_binary(bin_dir: Path, name: str) -> Path:
    candidates = sorted(bin_dir.glob(f"{name}-*"), key=lambda path: int(path.name.split("-")[-1]))
    return candidates[-1]


def create_gcc_wrapper() -> Path:
    brew_prefix = subprocess.check_output(["brew", "--prefix", "gcc"], text=True).strip()
    bin_dir = Path(brew_prefix) / "bin"
    wrapper_dir = Path(tempfile.mkdtemp(prefix="wrf-gcc-"))
    for binary in ("gcc", "g++", "gfortran"):
        (wrapper_dir / binary).symlink_to(latest_versioned_binary(bin_dir, binary))
    return wrapper_dir


def build_env(workspace: Workspace, wrapper_dir: Path, jobs: int) -> dict[str, str]:
    env = os.environ.copy()
    env["WRF_DEP_JOBS"] = str(jobs)
    env["NETCDF"] = str(workspace.dependencies / "netcdf")
    env["GRIB2"] = str(workspace.dependencies / "grib2")
    env["PNETCDF"] = str(workspace.dependencies / "pnetcdf")
    env["MPICH_DIR"] = str(workspace.dependencies / "mpich")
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


def write_environment_script(repo_root: Path, workspace: Workspace, jobs: int) -> None:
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
                'export PATH="${MPICH_DIR}/bin:${NETCDF}/bin:${PATH}"',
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
        workspace.downloads,
        workspace.logs,
        workspace.dependencies,
        workspace.dependencies / "netcdf",
        workspace.dependencies / "grib2",
        workspace.dependencies / "pnetcdf",
        workspace.dependencies / "mpich",
    ):
        path.mkdir(parents=True, exist_ok=True)
    write_environment_script(repo_root, workspace, config.jobs)
    return workspace
