# WRF 4.8.1 diagnostics and native history

The diagnostic sources were ported from the Gold Coast replay build in `wrf_testing/modified` on upstream [WRF v4.8.1](https://github.com/wrf-model/WRF/releases/tag/v4.8.1), commit `e209f84a1a811424990a8f2f373a0b77c0d35f0d`.

- The gust module samples paired grid-relative winds after surface physics and closes the accumulation on the diagnostic stream alarm. [Gust and wind peaks](phys/module_diag_gust10.F)
- The convection module derives parcel CAPE and CIN, mixed-layer LCL and LFC, K-index, 0–1 km convergence, trailing hourly precipitation and the storm-risk fields. [Convective diagnostics](phys/module_diag_convective.F)
- The first patch adds the Registry, namelist, build and scheduling changes. Each domain captures `REFL_COMPOSITE` and `REFL_M10C` from its own microphysics volume before two-way feedback. [Integration patch](diagnostics.patch)
- The second patch preserves the five native history edits from the installed WRF tree. [History patch](zarr.patch)

The environmental outlook retains the last hour of valid samples farther than 9 km from 30 dBZ echoes or unavailable radar pixels. A 30 km FWHM Gaussian combines the retained samples. Where they contribute less than half the local Gaussian weight, smoothed instantaneous risk with at least half coverage makes up the shortfall. Forecast starts use instantaneous risk until retained samples accumulate. Cells with insufficient coverage from both sources remain missing.

WRF scores initiation and conditional intensity separately. In pulse, organised and supercell-favourable environments the ordinal risk rows are 000, 112, 123 and 223 as initiation rises. Strongly inhibited but viable supercell environments can yield Conditional Moderate. High requires at least moderate initiation and supercell potential. Model echoes influence initiation alongside convergence, rain and parcel inhibition. High can precede echoes. The effective layer and cyclonic Bunkers motion supply signed SRH and effective bulk shear. Both history formats expose the indices, wind diagnostics and instantaneous and regional Conditional masks. The V2 clean-sample cache starts empty on older restarts.

Routine restarts can reuse both 2-D radar fields saved at the checkpoint timestep. Cold starts, older or off-cycle restarts, and spin-up handoffs write missing reflectivity until a current sample is available. Spin-up handoffs also clear gust peaks and the outlook cache.

The lowest −10 °C crossing defines `REFL_M10C`, linearly interpolated in dBZ. `CONV_1KM` is the depth-mean convergence on model levels through 1 km AGL. `PRECIP_1H` sums the previous 3,600 seconds of domain precipitation before nest feedback. Use fixed timesteps. The rain buffer survives spin-up handoffs and regular restarts. A missing buffer or timestep change requires a fresh hour of data.

The suite enables `refresh_surface_at_0h_rst` after an external forecast-start analysis. WRF then writes the first main history frame after the native surface call, while the atmospheric state and clock still represent the start of that timestep.

## Native history

The [build installer](../../build_scripts/diagnostics.py) applies `diagnostics.patch` before `zarr.patch`. Their hunks share context. When upgrading WRF, port them in this order, check both modules and update the upstream pin. Keep WRFDA+ boundary relaxation in its separate relinker.

| File | Responsibility |
|---|---|
| `Registry/Registry.EM_COMMON` | Adds `history_output_format` and `history_fields_filename` to `&time_control`. |
| `frame/module_domain.F` | Validates the requested names and selects fields on the main history stream. |
| `share/output_wrf.F` | Applies the selection when preparing output. |
| `share/mediation_integrate.F` | Checks format and streams, opens per-domain stores and keeps each store open across frames. |
| `external/io_netcdf/wrf_io.F90` | Handles NCZarr chunks, compression, numeric UTC time and reuse of file handles for NetCDF. |

The WRF defaults are `netcdf` and `NONE_SPECIFIED`. A field list selects compact output. Native `zarr` requires that list, `io_form_history=2` and both diagnostic streams on stream 0. Restart output stays in NetCDF.

## Source and history regression

From `wrf_compile/`, run these checks against an installed, patched workspace. The first test uses a temporary local clone and compares source bytes. It exercises fresh, repeated, diagnostics-only and conflicting installations. The second compiles [a small Fortran driver](tests/history_io.F90) against `libwrfio_nf.a`, writes Zarr followed by NetCDF and reads both back with the suite Python environment.

```sh
PYTHONPATH=. python3 -B wrf_patches/4.8.1/tests/check_patches.py ../wrf_model/WRF
PYTHONPATH=. ../wrf_suite/.venv/bin/python -B wrf_patches/4.8.1/tests/check_history.py ../wrf_model
```

Append a second built workspace to the history command to compare every output byte using the same library versions. The fixture checks real `T2` and integer `STORM_RISK` on a 102 × 102 grid over leap-day midnight, the Zarr and NetCDF time axes, chunk layout and compression. Both tests use temporary files. Full model scheduling, restart continuity and forecast skill require separate checks.

## Storm support regression

Run this from the patch directory with the WRF source tree in `$WRF` and its compiler environment active. The test isolates the numerical module and checks missing inputs, threshold equality, non-square cells and physical boundaries.

```sh
work=$(mktemp -d)
sed -n '/^MODULE module_diag_convective$/,/^END MODULE module_diag_convective$/p' \
    phys/module_diag_convective.F > "$work/diag.f90"
gfortran -J"$work" -ffree-form -ffree-line-length-none -DEM_CORE=1 \
    -fcheck=all -ffpe-trap=invalid,zero,overflow "$WRF/share/module_model_constants.F" \
    "$work/diag.f90" tests/storm_support.f90 -o "$work/check"
"$work/check"
gfortran -J"$work" -ffree-form -ffree-line-length-none -DEM_CORE=1 \
    -fcheck=all -ffpe-trap=invalid,zero,overflow "$WRF/share/module_model_constants.F" \
    "$work/diag.f90" tests/storm_v2.f90 -o "$work/check_v2"
"$work/check_v2"
```
