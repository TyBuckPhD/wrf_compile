from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path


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


def clone_repo(url: str, destination: Path, version: str, log_path: Path | None) -> bool:
    if destination.exists():
        return False
    tag = version if version.startswith("v") else f"v{version}"
    run(["git", "init", "--quiet", destination], log_path=log_path)
    run(["git", "-C", destination, "remote", "add", "origin", url], log_path=log_path)
    run(["git", "-C", destination, "fetch", "--quiet", "--depth", "1", "origin", "tag", tag], log_path=log_path)
    run(
        ["git", "-C", destination, "-c", "advice.detachedHead=false", "checkout", "--quiet", "FETCH_HEAD"],
        log_path=log_path,
    )
    run(["git", "-C", destination, "submodule", "update", "--init", "--recursive", "--depth", "1"], log_path=log_path)
    return True
