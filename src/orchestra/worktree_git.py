"""Read and validate the pointers that link Git worktrees to their public paths."""

from __future__ import annotations

import os
from pathlib import Path

from orchestra.worktree_mounts import SYSTEM_ENV, Blocked, directory, run


def _git(repo: Path, *args: str) -> bytes:
    env = {**SYSTEM_ENV, "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_GLOBAL": "/dev/null"}
    return run(
        "/usr/bin/git", "-c", f"safe.directory={repo}", "-C", str(repo), *args, env=env
    )


def git_add(repo: Path, target: Path, name: str, start: str) -> None:
    env = {
        name: value for name, value in os.environ.items() if not name.startswith("GIT_")
    }
    run(
        "/usr/bin/git",
        "-C",
        str(repo),
        "worktree",
        "add",
        "-b",
        name,
        "--",
        str(target),
        start,
        env=env,
    )


def git_path(repo: Path, argument: str) -> Path:
    return Path(
        os.fsdecode(
            _git(repo, "rev-parse", "--path-format=absolute", argument).removesuffix(
                b"\n"
            )
        )
    )


def git_inventory(repo: Path) -> dict[Path, list[bytes]]:
    raw = _git(repo, "worktree", "list", "--porcelain", "-z")
    paths: dict[Path, list[bytes]] = {}
    for record in raw.split(b"\0\0"):
        header, *fields = record.split(b"\0")
        if not header:
            continue
        if not header.startswith(b"worktree "):
            raise Blocked("unexpected Git worktree record")
        path = Path(os.fsdecode(header.removeprefix(b"worktree ")))
        if path != repo:
            paths[path] = fields
    return paths


def verify_checkout(
    gitdir: Path, logical_root: Path, path: Path, fields: list[bytes]
) -> None:
    if (
        path.parent != logical_root
        or not directory(path)
        or path.resolve(strict=True) != path
        or any(field.split(b" ", 1)[0] in {b"locked", b"prunable"} for field in fields)
    ):
        raise Blocked(f"locked, missing or noncanonical worktree: {path}")
    marker = path / ".git"
    if marker.is_symlink() or not marker.is_file():
        raise Blocked(f"invalid linked Git metadata at {path}")
    _verify_admin(gitdir, path, marker)


def _verify_admin(gitdir: Path, path: Path, marker: Path) -> None:
    admin = git_path(path, "--git-dir")
    if (
        admin.parent != gitdir / "worktrees"
        or admin.resolve(strict=True) != admin
        or git_path(path, "--git-common-dir") != gitdir
        or git_path(path, "--show-toplevel") != path
    ):
        raise Blocked(f"unexpected linked Git metadata at {path}")
    _verify_backlink(admin, path, marker)


def _verify_backlink(admin: Path, path: Path, marker: Path) -> None:
    link = admin / "gitdir"
    if link.is_symlink() or not link.is_file():
        raise Blocked(f"invalid Git backlink for {path}")
    backlink = admin / os.fsdecode(link.read_bytes().removesuffix(b"\n"))
    if backlink.resolve(strict=True) != marker:
        raise Blocked(f"Git backlink does not point to the public path at {path}")
