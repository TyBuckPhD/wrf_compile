#!/bin/bash
# Isolated conventional-observation WRFDA for the existing Darwin workspace.
# The optional second argument is a new output directory for a verification build.
set -eo pipefail
workspace="$(cd "${1:-$(dirname "$0")/../wrf_model}" && pwd)"
source "$workspace/dependencies/environment.sh"
source_dir="$workspace/WRF"
target="${2:-$workspace/WRFDA}"
commit=e209f84a1a811424990a8f2f373a0b77c0d35f0d
[[ $(uname -s) = Darwin && $(git -C "$source_dir" rev-parse 'v4.8.1^{commit}') = "$commit" ]] || {
    echo 'Expected macOS and local WRF v4.8.1 sources.' >&2
    exit 1
}
# Never configure or clean the forecast tree, or overwrite an existing build.
mkdir "$target"
cd "$target"
trap 'echo "WRFDA build failed in $PWD. Inspect config-da.log and build-da.log." >&2' ERR
# A private Git index reads the pinned sources independently of local WRF patches.
export GIT_INDEX_FILE="$PWD/.wrfda-source-index"
copy_tree() {
    git -C "$1" read-tree "$2"
    git -C "$1" checkout-index --prefix="$PWD/$3" -a
}
copy_tree "$source_dir" "$commit" ""
for d in $(git -C "$source_dir" ls-tree -r "$commit" | awk '$1=="160000" && $4~/^phys\// {print $4}'); do
    copy_tree "$source_dir/$d" "$(git -C "$source_dir" rev-parse "$commit:$d")" "$d/"
done
rm "$GIT_INDEX_FILE"
unset GIT_INDEX_FILE DEBUG PNETCDF PHDF5
# Keep GCC and the Apple linker on a common deployment target.
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-15.0}" CRTM=0
printf '15\n0\n' | ./configure wrfda > config-da.log 2>&1
grep -Eq '^SFC +.*gfortran' configure.wrf
grep -Eq '^RWORDSIZE +.*8' configure.wrf
sed -i '' '/^CFLAGS_LOCAL/s/-w -O3 -c  -DMACOS/-std=gnu89 -w -O3 -c  -DMACOS/' configure.wrf
grep -q '^CFLAGS_LOCAL.*-std=gnu89' configure.wrf
grep -q '^CFLAGS_LOCAL.*-DRPC_TYPES' configure.wrf || sed -i '' '/^CFLAGS_LOCAL/s/-DMACOS/-DMACOS -DRPC_TYPES=1/' configure.wrf
./compile all_wrfvar -j "$WRF_DEP_JOBS" > build-da.log 2>&1
for binary in var/obsproc/src/obsproc.exe var/build/da_wrfvar.exe var/build/da_update_bc.exe; do
    test -x "$binary"
done
shasum -a 256 var/obsproc/src/obsproc.exe var/build/da_wrfvar.exe var/build/da_update_bc.exe var/run/be.dat.cv3
