"""Linux mount and device checks for the worktree storage maintenance tool."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class Blocked(RuntimeError):
    """The operation cannot safely continue."""


SYSTEM_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}


def run(*argv: str, env: dict[str, str] | None = None) -> bytes:
    try:
        return subprocess.run(
            argv,
            env=SYSTEM_ENV if env is None else env,
            capture_output=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise Blocked(f"{argv[0]} failed with exit status {exc.returncode}") from exc


def directory(path: Path) -> bool:
    """Check optional directories without following symlinks."""
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise Blocked(f"expected a real directory at {path}")
    return path.is_dir()


def identity(path: Path) -> tuple[str, int]:
    info = path.stat()
    return f"{os.major(info.st_dev)}:{os.minor(info.st_dev)}", info.st_ino


@dataclass(frozen=True)
class Mount:
    mount_id: int
    device: str
    root: Path
    target: Path
    fstype: str


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field)


def mount_table() -> list[Mount]:
    mounts = []
    for line in (
        Path("/proc/self/mountinfo")
        .read_text(encoding="utf-8", errors="surrogateescape")
        .rstrip("\n")
        .split("\n")
    ):
        fields = line.split(" ")
        separator = fields.index("-")
        mounts.append(
            Mount(
                int(fields[0]),
                fields[2],
                Path(_unescape(fields[3])),
                Path(_unescape(fields[4])),
                fields[separator + 1],
            )
        )
    return mounts


class LinuxMounts:
    def mounts(self) -> list[Mount]:
        return mount_table()

    def identity(self, path: Path) -> tuple[str, int]:
        return identity(path)

    def bind(self, source: Path, target: Path) -> None:
        run(
            "/usr/bin/mount",
            "--internal-only",
            "--no-mtab",
            "--bind",
            str(source),
            str(target),
        )

    def unmount(self, target: Path) -> None:
        run("/usr/bin/umount", "--internal-only", "--no-mtab", str(target))
