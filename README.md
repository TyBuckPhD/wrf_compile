# Compiling WRF For Mac ARM Architecture

Run one command from `wrf_compile/` on Apple Silicon.

```sh
python3 compile.py
```

The default [wrf.toml](wrf.toml) builds the libraries, WRF with diagnostics and native history, WPS, wgrib2, WRFDA and WRFDA+. It downloads the mandatory geography dataset if absent. The suite still defaults to `"None"` for forecast assimilation.

## Layout

The default config writes to a sibling directory:

```text
../wrf_model/
  builds/
  logs/
  dependencies/
  WRF/
  WPS/
  geog/
  downloads/
  WRFDA/
  WRFDA+/
```

`downloads/` is used only during the build and removed after a successful run.
`builds/wrf.toml` keeps the config that was used for that build.

## Assimilation build and replacement

The [orchestrator](build_scripts/assimilation.py) runs after the base executables pass verification. It builds the pinned WRF 4.8.1 conventional WRFDA in serial double precision, then installs the [coupling package](wrfda_plus/) and relinks its MPI forecast executable. The latter uses a private copy of `libwrflib.a`. Only `WRFDA+/bin/wrf.exe` carries the additional D01 boundary treatment. The base build refreshes `module_bc_em.o` so incremental builds record the commands required by the relinker. Retain the archive, generated modules and `logs/wrf.compile.log`.

Both components are built in a temporary directory and verified before installation. The driver preserves existing WRFDA directories together under `builds/previous-assimilation-*/` and restores them if the switch or final checks fail. A previous pair occupies approximately 580 MiB on this machine. Review older backups after validation. The rollback covers these two directories only. The base WRF build and libraries are updated in place, so use a separate `workspace_root` for a fully isolated rebuild.

`[build]` defaults to `assimilation = true`. Set it to `false` only for an intentional base-only build. That leaves existing assimilation directories untouched and potentially out of date. The standalone [WRFDA](build_wrfda.sh) and [WRFDA+](build_wrfda_plus.sh) installers remain available for isolated checks and require fresh destinations.

## Source layout

The repo itself keeps:

```text
wrf_compile/
  build_scripts/
  wrf_patches/
  wrfda_plus/
  build_wrfda.sh
  build_wrfda_plus.sh
  compile.py
  wrf.toml
```

## Config

Edit `wrf.toml` before building.

```toml
workspace_root = "../wrf_model"

[toolchain]
gcc = 15

[build]
jobs = 8
download_geog = true
diagnostics = true
assimilation = true

[versions]
wrf = "4.8.1"
wps = "4.7.0"
mpich = "4.3.0"
hdf5 = "1.14.6"
netcdf_c = "4.9.3"
netcdf_fortran = "4.6.2"
pnetcdf = "1.14.0"
zlib = "1.3.1"
libpng = "1.6.47"
jasper = "1.900.1"
wgrib2 = "3.5.0"
```

`workspace_root` can be relative. It is resolved from the repo root.
`toolchain.gcc` selects the exact Homebrew GCC major used by the build wrappers.

## Build details

Deactivate conda first if you normally work inside a conda environment. The driver resolves the destination from `workspace_root` and refuses incompatible existing WRF or WPS checkouts.

### WRF diagnostics and native history

For WRF 4.8.1, setting `diagnostics = true` under `[build]` installs the [forecast extensions](wrf_patches/4.8.1/) before configuration. The build checks the upstream commit and requires `dependencies/netcdf/bin/nc-config --has-nczarr` to report `yes`. On macOS the build environment defaults to `MACOSX_DEPLOYMENT_TARGET=15.0` when unset.

1. [diagnostics.patch](wrf_patches/4.8.1/diagnostics.patch) integrates gusts, convection, storm outlook, reflectivity, restart state and history scheduling.
2. [zarr.patch](wrf_patches/4.8.1/zarr.patch) adds field selection, compact NetCDF and native NCZarr. Its context depends on the first patch.
3. The installer copies both [Fortran modules](wrf_patches/4.8.1/phys/). After linking it checks diagnostic and history symbols, the NCZarr URI and the calendar marker in `wrf.exe`.

The installer recognises each applied patch separately, so a diagnostics-only tree can be upgraded. Review any conflicts before retrying. Use a fresh workspace for `diagnostics = false`, which omits both patches and modules, or when changing WRF versions. The runtime options `history_output_format` and `history_fields_filename` select the output. See the [source and history regression tests](wrf_patches/4.8.1/README.md#source-and-history-regression) for verification without a forecast.

Enable gusts and convection by domain in the WRF `&diagnostics` namelist. Set `do_radar_ref = 1` in `&physics` to request reflectivity from a supported scheme. The patched `WRF/run/README.namelist` documents the storm risk and outlook switches and their prerequisites.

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
<workspace_root>/logs/wgrib2.log
<workspace_root>/logs/wrfda.log
<workspace_root>/logs/config-da.log
<workspace_root>/logs/build-da.log
<workspace_root>/logs/wrfda_plus.log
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

That environment prepends the workspace compiler wrappers from `builds/bin`, so `gcc`, `g++`, and `gfortran` resolve to the Homebrew GCC toolchain used by the build.

The generated environment defaults to `FI_PROVIDER=tcp` to avoid an MPICH shutdown hang on macOS. Set `FI_PROVIDER` before sourcing the script to override it. [MPICH issue](https://github.com/pmodels/mpich/issues/6856)

## Verification

The driver checks WRF (`wrf`, `real`, `ndown` and `tc`), WPS (`geogrid`, `ungrib` and `metgrid`) and wgrib2. The assimilation stage checks OBSPROC, `da_wrfvar.exe`, `da_update_bc.exe`, CV3, the namelists and tables used by the suite, Python package files and the isolated coupled binary. The diagnostics checks also apply to the coupled executable when enabled.

Run `python3 -B -m unittest discover -s tests -v` from the repository root to check orchestration and rollback with simulated installers. See the [native output regression](wrf_patches/4.8.1/README.md#source-and-history-regression) to test the compiled I/O library. Neither check launches a forecast.

## Notes

- Jasper stays pinned to `1.900.1`.
- GCC is pinned in `wrf.toml`; `15` keeps the current WRF and PnetCDF compiler workarounds, while `14` uses the cleaner path.
- WRF and WPS versions are explicit in config; nothing resolves to "latest" at build time.
- The repo no longer edits `~/.zshrc`.
