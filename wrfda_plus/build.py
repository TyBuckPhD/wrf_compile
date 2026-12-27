"""Relink the local MPI WRF 4.8.1 build with the maintained boundary module.

Run after sourcing ../dependencies/environment.sh. Never edit the base archive,
generated sources or default executable. Use the original compiler/link flags.
"""

from hashlib import sha256
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory

here = Path(__file__).resolve().parent
wrf = here.parent / "WRF"
main = wrf / "main"
dyn = wrf / "dyn_em"
log = (wrf.parent / "logs/wrf.compile.log").read_text().splitlines()


def command(start, end):
    lines = [s for s in log if s.startswith(start) and s.rstrip().endswith(end)]
    if len(lines) != 1:
        raise ValueError(f"Cannot identify unique build step {start} ... {end}")
    args = shlex.split(lines[0])
    return [
        re.sub(
            r"^(-[IL])?/.*/\.wrf_model_upgrade-[^/ ]+/",
            lambda m: (m[1] or "") + str(wrf.parent) + "/",
            arg,
        ).replace(str(wrf.parent / "build") + "/", str(wrf.parent / "builds") + "/")
        for arg in args
    ]


def run(args, cwd=dyn, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, **kwargs)


def build(out):
    src = out / "module_bc_em.F"
    shutil.copyfile(dyn / src.name, src)
    run(["patch", "-s", "-f", src.name, str(here / "module_bc_em.patch")], out)
    if sha256(src.read_bytes()).hexdigest() != "258fea597e6c626d65be7a1230aba82e0e837072e8aa085766a4dc60ef87c57c":
        raise ValueError("Unexpected WRF 4.8.1 boundary source")
    stripped = out / "module_bc_em.G"
    stripped.write_text(re.sub(r"^ *!.*'.*$", "", src.read_text(), flags=re.M))
    cpp = command("cpp ", "/module_bc_em.bb")
    intermediate = out / "module_bc_em.bb"
    with intermediate.open("wb") as dest:
        run(cpp[:-3] + [str(stripped)], stdout=dest)
    second = command("/", "> ../dyn_em/module_bc_em.f90")
    std = run([str(wrf / "tools/standard.exe"), str(intermediate)], capture_output=True)
    source = out / "module_bc_em.f90"
    with source.open("wb") as dest:
        run(second[second.index("|") + 1 : -2], input=std.stdout, stdout=dest)
    compile_cmd = command("time mpif90 -o ", "/module_bc_em.f90")[1:]
    obj = out / "module_bc_em.o"
    compile_cmd[2] = str(obj)
    run(compile_cmd[:-1] + ["-J" + str(out), str(source)])
    lib = "libwrflib.a"
    shutil.copyfile(main / lib, out / lib)
    run(["ar", "r", lib, obj.name], out)
    run(["ranlib", lib], out)
    if run(["ar", "p", lib, obj.name], out, capture_output=True).stdout != obj.read_bytes():
        raise RuntimeError("Boundary object replacement failed")
    link = command("time mpif90 -o wrf.exe ", "")[1:]
    exe = out / "wrf.exe"
    link[2] = str(exe)
    link[link.index(lib)] = str(out / lib)
    run(link, main)
    target = here / "bin" / exe.name
    target.parent.mkdir(exist_ok=True)
    exe.replace(target)
    print(target)


if __name__ == "__main__":
    with TemporaryDirectory(dir=here) as tmp:
        build(Path(tmp))
