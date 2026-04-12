# Compiling WRF For Mac ARM Architecture

This repo builds WRF and WPS on Mac ARM from a root config file. The repo stays light; the build output lives under `workspace_root`.

## Layout

The default config writes to a sibling directory:

```text
../wrf-workspace/
  build/
  logs/
  dependencies/
  WRF/
  WPS/
  geog/
```

`downloads/` is used only during the build and removed after a successful run.
`build/wrf.toml` keeps the config that was used for that build.

The repo itself keeps:

```text
compile_wrf_arm/
  build_scripts/
  compile.py
  wrf.toml
```

## Config

Edit `wrf.toml` before building.

```toml
workspace_root = "../wrf-workspace"

[toolchain]
gcc = 15

[build]
jobs = 8
download_geog = false

[versions]
wrf = "4.6.1"
wps = "4.6.0"
mpich = "4.3.0"
hdf5 = "1.14.6"
netcdf_c = "4.9.3"
netcdf_fortran = "4.6.2"
pnetcdf = "1.14.0"
zlib = "1.3.1"
libpng = "1.6.47"
jasper = "1.900.1"
```

`workspace_root` can be relative. It is resolved from the repo root.
`toolchain.gcc` selects the exact Homebrew GCC major used by the build wrappers.

## Build

Deactivate conda first if you normally work inside a conda environment.

Run:

```bash
./compile.py
```

That calls the Python orchestrator, builds the libraries, clones the requested WRF/WPS versions into `workspace_root`, and verifies the expected executables at the end.

The main log is written to:

```text
<workspace_root>/logs/compile.log
```

That file keeps the same curated, milestone-style structure as the old repo-root log.

The raw step logs are written alongside it, for example:

```text
<workspace_root>/logs/dependencies.log
<workspace_root>/logs/wrf.configure.log
<workspace_root>/logs/wrf.compile.log
<workspace_root>/logs/wps.configure.log
<workspace_root>/logs/wps.compile.log
```

## Run Environment

The build writes:

```text
<workspace_root>/dependencies/environment.sh
```

Source that file before running WRF manually:

```bash
source /path/to/workspace_root/dependencies/environment.sh
```

That environment prepends the workspace compiler wrappers from `build/bin`, so `gcc`, `g++`, and `gfortran` resolve to the Homebrew GCC toolchain used by the build.

## Verification

The build automatically checks the expected WRF and WPS executables inside `workspace_root`.

That verifies:

```text
<workspace_root>/WRF/main/wrf.exe
<workspace_root>/WRF/main/real.exe
<workspace_root>/WRF/main/ndown.exe
<workspace_root>/WRF/main/tc.exe
<workspace_root>/WPS/geogrid/geogrid.exe
<workspace_root>/WPS/ungrib/ungrib.exe
<workspace_root>/WPS/metgrid/metgrid.exe
```

If you want the geography dataset, set:

```toml
[build]
download_geog = true
```

## Notes

- Jasper stays pinned to `1.900.1`.
- GCC is pinned in `wrf.toml`; `15` keeps the current WRF and PnetCDF compiler workarounds, while `14` uses the cleaner path.
- WRF and WPS versions are explicit in config; nothing resolves to "latest" at build time.
- The repo no longer edits `~/.zshrc`.
