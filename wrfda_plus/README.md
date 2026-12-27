# WRFDA+

This extension implements the frozen 27 December 2026 coupled experiment with WRF and WRFDA 4.8.1.
The suite imports the wrfda_plus package from the selected model workspace only for WRFDA+.
It provides the shared WRFDA, observation and restart interfaces. No site list is bundled here.

The Fortran patch is applied to a private copy. Only bin/wrf.exe includes the additional
D01 boundary treatment. Rebuilding needs the matching WRF library, compiler environment
and logs/wrf.compile.log. From this installed directory, relink with

    source ../dependencies/environment.sh
    MACOSX_DEPLOYMENT_TARGET=15.0 python3 -B build.py

For a full installation or rebuild, run `python3 compile.py` from `wrf_compile/`.
The default build stages and verifies WRFDA and WRFDA+ together.
See wrf_suite/docs/WRFDA_PLUS.md for configuration and verification.
