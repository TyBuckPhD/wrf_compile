#!/bin/bash
# Install the WRFDA+ extension alongside the existing MPI build and native WRFDA.
set -eo pipefail
src="$(cd "$(dirname "$0")/wrfda_plus" && pwd)"
workspace="$(cd "${1:-$src/../../wrf_model}" && pwd)"
# The full build stages both components together before installing them.
destination="${2:-$workspace}"
target="$destination/WRFDA+"
if [[ -e "$target" || -L "$target" ]]; then
    echo "Existing installation at $target. Use its build.py to relink." >&2
    exit 1
fi
source "$workspace/dependencies/environment.sh"
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-15.0}"
test -x "$destination/WRFDA/var/build/da_update_bc.exe"
stage="$(mktemp -d "$workspace/.wrfda-plus.XXXXXXXX")"
trap 'rm -rf "$stage"' EXIT
mkdir "$stage/wrfda_plus"
cp "$src/"{*.py,*.patch,README.md} "$stage/"
cp "$src/wrfda_plus/"*.py "$stage/wrfda_plus/"
python3 -B "$stage/build.py"
mv "$stage" "$target"
echo "Installed $target"
