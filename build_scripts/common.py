from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def log(message: str, log_path: Path) -> None:
    print(message)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a") as handle:
        handle.write(f"{message}\n")


def reset_log(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("")


def divider(log_path: Path) -> None:
    log("------------------", log_path)


def section(message: str, log_path: Path) -> None:
    divider(log_path)
    log(message, log_path)


def format_duration(seconds: float) -> str:
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def shell_join(command: list[str | Path]) -> str:
    return " ".join(shlex.quote(str(part)) for part in command)


def run(
    command: list[str | Path],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    log_path: Path | None = None,
) -> None:
    if log_path:
        with log_path.open("a") as handle:
            handle.write(f"$ {shell_join(command)}\n")
            subprocess.run(
                [str(part) for part in command],
                cwd=cwd,
                env=env,
                check=True,
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
        return

    subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env=env,
        check=True,
    )


def run_with_input(
    command: list[str | Path],
    user_input: str,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    log_path: Path | None = None,
) -> None:
    if log_path:
        with log_path.open("a") as handle:
            handle.write(f"$ {shell_join(command)}\n")
            subprocess.run(
                [str(part) for part in command],
                cwd=cwd,
                env=env,
                input=user_input,
                check=True,
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
        return

    subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env=env,
        input=user_input,
        check=True,
        text=True,
    )


def download(url: str, archive: Path, log_path: Path | None) -> None:
    run(["curl", "-fsSL", url, "-o", archive], log_path=log_path)


def extract(archive: Path, destination: Path, log_path: Path | None) -> None:
    run(["tar", "-xzf", archive, "-C", destination], log_path=log_path)


def download_and_extract(url: str, archive: Path, source_dir: Path, log_path: Path | None) -> Path:
    archive.unlink(missing_ok=True)
    if source_dir.exists():
        shutil.rmtree(source_dir)
    download(url, archive, log_path)
    extract(archive, source_dir.parent, log_path)
    archive.unlink(missing_ok=True)
    return source_dir


def require_source_version(destination: Path, version: str) -> None:
    tag = version if version.startswith("v") else f"v{version}"
    if (destination / ".git").exists():
        commits = []
        for ref in ("HEAD", f"refs/tags/{tag}^{{commit}}"):
            result = subprocess.run(
                ["git", "rev-parse", "--verify", ref],
                cwd=destination, capture_output=True, text=True,
            )
            if result.returncode != 0:
                break
            commits.append(result.stdout.strip())
        if len(commits) == 2 and commits[0] == commits[1]:
            return
    raise RuntimeError(
        f"{destination} is not checked out at {tag}. Select a new workspace for this version."
    )


def clone_repo(url: str, destination: Path, version: str, log_path: Path | None) -> bool:
    if destination.exists():
        require_source_version(destination, version)
        return False
    tag = version if version.startswith("v") else f"v{version}"
    with TemporaryDirectory(dir=destination.parent, prefix=f".{destination.name}-") as staging_dir:
        checkout = Path(staging_dir) / destination.name
        run(
            [
                "git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1",
                "--branch", tag, "--recurse-submodules", "--shallow-submodules", url, checkout,
            ],
            log_path=log_path,
        )
        checkout.rename(destination)
    return True
