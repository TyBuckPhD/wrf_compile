from __future__ import annotations

import shutil
import time

from build_scripts.common import download_and_extract, divider, format_duration, log, reset_log, run, section
from build_scripts.config import Config, Workspace


VERSION_LABELS = (
    ("MPICH", "mpich"),
    ("HDF5", "hdf5"),
    ("NETCDF_C", "netcdf_c"),
    ("NETCDF_FORTRAN", "netcdf_fortran"),
    ("PNETCDF", "pnetcdf"),
    ("ZLIB", "zlib"),
    ("LIBPNG", "libpng"),
    ("JASPER", "jasper"),
)


def build_dependencies(config: Config, workspace: Workspace, env: dict[str, str], log_path) -> None:
    started = time.monotonic()
    dependencies_log = workspace.logs / "dependencies.log"
    reset_log(dependencies_log)
    section("🔄 Building libraries", log_path)
    log(f"📝 Log: {dependencies_log.name}", log_path)
    log("📦 Detected Versions:", log_path)
    for label, key in VERSION_LABELS:
        log(f" ✅ {label:<17} {config.versions[key]}", log_path)
    divider(log_path)

    mpich_env = env.copy()
    mpich_env["CC"] = "gcc"
    mpich_env["CXX"] = "g++"
    mpich_env["FC"] = "gfortran"
    mpich_env["F77"] = "gfortran"

    version = config.versions["mpich"]
    log(f"⏳ Downloading and building MPICH v{version}", log_path)
    source = download_and_extract(
        f"https://www.mpich.org/static/downloads/{version}/mpich-{version}.tar.gz",
        workspace.downloads / f"mpich-{version}.tar.gz",
        workspace.downloads / f"mpich-{version}",
        dependencies_log,
    )
    run(
        [
            "./configure",
            f"--prefix={workspace.dependencies / 'mpich'}",
            "CC=gcc",
            "FC=gfortran",
            "CXX=g++",
            "--enable-fortran",
            "--enable-shared",
        ],
        cwd=source,
        env=mpich_env,
        log_path=dependencies_log,
    )
    run(["make", "-j", str(config.jobs)], cwd=source, env=mpich_env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=mpich_env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ MPICH was installed to: {workspace.dependencies / 'mpich'}", log_path)
    log(f"✅ mpirun points to: {workspace.dependencies / 'mpich/bin/mpirun'}", log_path)
    divider(log_path)

    mpi_env = env.copy()
    mpi_env["CC"] = "mpicc"
    mpi_env["CXX"] = "mpicxx"
    mpi_env["FC"] = "mpifort"
    mpi_env["F77"] = "mpifort"

    version = config.versions["zlib"]
    log(f"⏳ Downloading and building zlib v{version}", log_path)
    source = download_and_extract(
        f"https://github.com/madler/zlib/archive/refs/tags/v{version}.tar.gz",
        workspace.downloads / f"zlib-{version}.tar.gz",
        workspace.downloads / f"zlib-{version}",
        dependencies_log,
    )
    run(["./configure", f"--prefix={workspace.dependencies / 'grib2'}"], cwd=source, env=env, log_path=dependencies_log)
    run(["make", "-j", str(config.jobs)], cwd=source, env=env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ zlib was installed to: {workspace.dependencies / 'grib2'}", log_path)
    divider(log_path)

    version = config.versions["hdf5"]
    log(f"⏳ Downloading and building parallel HDF5 v{version}", log_path)
    source = download_and_extract(
        f"https://github.com/HDFGroup/hdf5/archive/refs/tags/hdf5-{version}.tar.gz",
        workspace.downloads / f"hdf5-{version}.tar.gz",
        workspace.downloads / f"hdf5-hdf5-{version}",
        dependencies_log,
    )
    run(
        [
            "./configure",
            f"--prefix={workspace.dependencies / 'netcdf'}",
            "CC=mpicc",
            "FC=mpifort",
            f"--with-zlib={workspace.dependencies / 'grib2'}",
            "--enable-fortran",
            "--enable-shared",
            "--enable-parallel",
        ],
        cwd=source,
        env=mpi_env,
        log_path=dependencies_log,
    )
    run(["make", "-j", str(config.jobs)], cwd=source, env=mpi_env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=mpi_env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ HDF5 was installed to: {workspace.dependencies / 'netcdf'}", log_path)
    divider(log_path)

    version = config.versions["libpng"]
    log(f"⏳ Downloading and building libpng v{version}", log_path)
    source = download_and_extract(
        f"https://download.sourceforge.net/libpng/libpng-{version}.tar.gz",
        workspace.downloads / f"libpng-{version}.tar.gz",
        workspace.downloads / f"libpng-{version}",
        dependencies_log,
    )
    run(["./configure", f"--prefix={workspace.dependencies / 'grib2'}"], cwd=source, env=env, log_path=dependencies_log)
    run(["make", "-j", str(config.jobs)], cwd=source, env=env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ libpng was installed to: {workspace.dependencies / 'grib2'}", log_path)
    divider(log_path)

    version = config.versions["jasper"]
    log(f"⏳ Downloading and building jasper v{version}", log_path)
    source = download_and_extract(
        f"https://www2.mmm.ucar.edu/wrf/OnLineTutorial/compile_tutorial/tar_files/jasper-{version}.tar.gz",
        workspace.downloads / f"jasper-{version}.tar.gz",
        workspace.downloads / f"jasper-{version}",
        dependencies_log,
    )
    jasper_env = env.copy()
    jasper_env["CFLAGS"] = "-Wno-error=implicit-function-declaration -Wno-error=stringop-overflow"
    run(
        ["./configure", f"--prefix={workspace.dependencies / 'grib2'}", "--build=aarch64-unknown-linux-gnu"],
        cwd=source,
        env=jasper_env,
        log_path=dependencies_log,
    )
    run(["make", "-j", str(config.jobs)], cwd=source, env=jasper_env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=jasper_env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ jasper was installed to: {workspace.dependencies / 'grib2'}", log_path)
    divider(log_path)

    version = config.versions["pnetcdf"]
    pnetcdf_env = mpi_env.copy()
    if config.gcc_major >= 15:
        pnetcdf_env["CFLAGS"] = "-std=gnu17 -O2"
    log(f"⏳ Downloading and building PnetCDF v{version}", log_path)
    source = download_and_extract(
        f"https://parallel-netcdf.github.io/Release/pnetcdf-{version}.tar.gz",
        workspace.downloads / f"pnetcdf-{version}.tar.gz",
        workspace.downloads / f"pnetcdf-{version}",
        dependencies_log,
    )
    run(
        [
            "./configure",
            f"--prefix={workspace.dependencies / 'pnetcdf'}",
            "CC=mpicc",
            "CXX=mpicxx",
            "F77=mpifort",
        ],
        cwd=source,
        env=pnetcdf_env,
        log_path=dependencies_log,
    )
    run(["make", "-j", str(config.jobs)], cwd=source, env=pnetcdf_env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=pnetcdf_env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ PnetCDF was installed to: {workspace.dependencies / 'pnetcdf'}", log_path)
    divider(log_path)

    version = config.versions["netcdf_c"]
    log(f"⏳ Downloading and building netcdf-c v{version}", log_path)
    source = download_and_extract(
        f"https://github.com/Unidata/netcdf-c/archive/refs/tags/v{version}.tar.gz",
        workspace.downloads / f"netcdf-c-{version}.tar.gz",
        workspace.downloads / f"netcdf-c-{version}",
        dependencies_log,
    )
    netcdf_c_env = mpi_env.copy()
    netcdf_c_env["CPPFLAGS"] = f"-I{workspace.dependencies / 'netcdf/include'} -I{workspace.dependencies / 'pnetcdf/include'}"
    netcdf_c_env["LDFLAGS"] = f"-L{workspace.dependencies / 'netcdf/lib'} -L{workspace.dependencies / 'pnetcdf/lib'}"
    run(
        [
            "./configure",
            f"--prefix={workspace.dependencies / 'netcdf'}",
            "--disable-dap",
            "--enable-netcdf-4",
            "--enable-hdf5",
            "--enable-shared",
            "--enable-pnetcdf",
            "--enable-parallel-tests",
            f"LIBS=-L{workspace.dependencies / 'pnetcdf/lib'} -lpnetcdf",
        ],
        cwd=source,
        env=netcdf_c_env,
        log_path=dependencies_log,
    )
    run(["make", "-j", str(config.jobs)], cwd=source, env=netcdf_c_env, log_path=dependencies_log)
    run(["make", "check"], cwd=source, env=netcdf_c_env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=netcdf_c_env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ netcdf-c was installed to: {workspace.dependencies / 'netcdf'}", log_path)
    divider(log_path)

    version = config.versions["netcdf_fortran"]
    log(f"⏳ Downloading and building netcdf-fortran v{version}", log_path)
    source = download_and_extract(
        f"https://github.com/Unidata/netcdf-fortran/archive/refs/tags/v{version}.tar.gz",
        workspace.downloads / f"netcdf-fortran-{version}.tar.gz",
        workspace.downloads / f"netcdf-fortran-{version}",
        dependencies_log,
    )
    netcdf_fortran_env = mpi_env.copy()
    netcdf_fortran_env["LIBS"] = "-lnetcdf -lz"
    run(
        [
            "./configure",
            f"--prefix={workspace.dependencies / 'netcdf'}",
            "--disable-hdf5",
            "--enable-shared",
        ],
        cwd=source,
        env=netcdf_fortran_env,
        log_path=dependencies_log,
    )
    run(["make", "-j", str(config.jobs)], cwd=source, env=netcdf_fortran_env, log_path=dependencies_log)
    run(["make", "check"], cwd=source, env=netcdf_fortran_env, log_path=dependencies_log)
    run(["make", "install"], cwd=source, env=netcdf_fortran_env, log_path=dependencies_log)
    shutil.rmtree(source)
    log(f"✅ netcdf-fortran was installed to: {workspace.dependencies / 'netcdf'}", log_path)
    divider(log_path)
    log(f"⏰ Library compilation took: {format_duration(time.monotonic() - started)}", log_path)
