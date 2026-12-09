"""Manage a Linux bind for new worktrees under the repository's public path."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from orchestra.worktree_git import git_add, git_inventory, git_path, verify_checkout
from orchestra.worktree_mounts import (
    SYSTEM_ENV,
    Blocked,
    LinuxMounts,
    Mount,
    directory,
)

CONSUMERS = ("processes", "panes", "services", "containers", "lanes")


@contextmanager
def _lock(path: Path) -> Iterator[None]:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Blocked(
                f"another storage operation holds the lock at {path}"
            ) from exc
        yield
    finally:
        os.close(fd)


def _check_quiescence(check: Path, scope: list[str]) -> None:
    try:
        output = subprocess.run(
            [str(check), *scope],
            env=SYSTEM_ENV,
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
        report = json.loads(output)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Blocked("activity check failed") from exc
    if not isinstance(report, dict):
        raise Blocked("exclusive maintenance fence or activity inventory is unverified")
    if report.get("fenced") is not True or report.get("scope") != scope:
        raise Blocked("exclusive maintenance fence or activity inventory is unverified")
    active = [key for key in CONSUMERS if _references(report.get(key))]
    if active:
        raise Blocked(f"active users of the target: {', '.join(active)}")


def _references(values: object) -> list[str]:
    if not isinstance(values, list) or any(
        not isinstance(value, str) for value in values
    ):
        raise Blocked("exclusive maintenance fence or activity inventory is unverified")
    return values


def _exact_mount(
    mounts: list[Mount], path: Path, *, required: bool = False
) -> Mount | None:
    matches = [row for row in mounts if row.target == path]
    if len(matches) > 1 or (required and not matches):
        raise Blocked(f"expected one mount at {path}; observed {len(matches)}")
    return matches[0] if matches else None


def _empty(path: Path) -> bool:
    return not directory(path) or not any(path.iterdir())


class Storage:
    def __init__(
        self,
        repo: Path,
        scratch: Path,
        device: str,
        activity_check: Path | None,
        linux: LinuxMounts | None = None,
    ) -> None:
        self.repo = repo.absolute()
        self.scratch = scratch.absolute()
        self.device = device
        self.activity_check = activity_check
        self.linux = linux if linux is not None else LinuxMounts()
        self.logical = self.repo / ".worktrees"
        self.gitdir = self.repo / ".git"
        self.backing = (
            self.scratch / "worktrees" / f"{self.repo.parent.name}--{self.repo.name}"
        )

    def _guard(self) -> None:
        if self.activity_check is None:
            raise Blocked("apply and rollback require --activity-check")
        _check_quiescence(
            self.activity_check, list(map(str, (self.repo, self.logical, self.backing)))
        )

    def _path_checks(self) -> None:
        for path in (self.repo, self.scratch):
            if path != path.resolve(strict=True):
                raise Blocked(f"expected a canonical path: {path}")
        if (
            not directory(self.gitdir)
            or git_path(self.repo, "--show-toplevel") != self.repo
            or git_path(self.repo, "--git-common-dir") != self.gitdir
        ):
            raise Blocked("expected a primary Git checkout with its own .git directory")
        for path in (self.logical, self.backing.parent, self.backing):
            directory(path)
        repo_device, _ = self.linux.identity(self.repo)
        if (
            self.linux.identity(self.gitdir)[0] != repo_device
            or repo_device == self.device
        ):
            raise Blocked(
                "Git metadata and repo need the same device, distinct from scratch"
            )

    def _mounts(self) -> tuple[Mount, Mount | None]:
        mounts = self.linux.mounts()
        scratch = _exact_mount(mounts, self.scratch, required=True)
        assert scratch is not None
        if (
            scratch.device != self.device
            or self.linux.identity(self.scratch)[0] != self.device
        ):
            raise Blocked(
                f"scratch device mismatch: expected {self.device}, got {scratch.device}"
            )
        root = scratch.root / self.backing.relative_to(self.scratch)
        self._verify_mount_boundaries(mounts, root)
        if (
            self.backing.exists()
            and self.linux.identity(self.backing)[0] != self.device
        ):
            raise Blocked("scratch bucket is on an unexpected device")
        public = _exact_mount(mounts, self.logical)
        if public is not None:
            self._verify_bind(scratch, public, root)
        elif (
            self.logical.exists()
            and self.linux.identity(self.logical)[0]
            != self.linux.identity(self.repo)[0]
        ):
            raise Blocked("unmounted public directory is on an unexpected device")
        return scratch, public

    def _verify_mount_boundaries(self, mounts: list[Mount], root: Path) -> None:
        for row in mounts:
            if row.target == self.logical:
                continue
            if _inside_managed_boundary(
                row.target, self.gitdir, self.logical, self.backing
            ):
                raise Blocked(f"unexpected mount boundary: {row.target}")
            if row.device == self.device and row.root.is_relative_to(root):
                raise Blocked(f"scratch bucket already exposed at {row.target}")

    def _verify_bind(self, scratch: Mount, public: Mount, root: Path) -> None:
        if (
            not directory(self.backing)
            or public.device != self.device
            or public.fstype != scratch.fstype
            or public.root != root
            or self.linux.identity(self.logical) != self.linux.identity(self.backing)
        ):
            raise Blocked(f"unmanaged or mismatched bind mount: {self.logical}")

    def _git_report(self) -> dict[str, list[str] | dict[str, str]]:
        paths = git_inventory(self.repo)
        logical = {
            path: fields
            for path, fields in paths.items()
            if path.is_relative_to(self.logical)
        }
        physical = {
            path: fields
            for path, fields in paths.items()
            if path.is_relative_to(self.backing)
        }
        outside = [
            path for path in paths if path not in logical and path not in physical
        ]
        return {
            "logical_worktrees": list(map(str, logical)),
            "physical_worktrees": list(map(str, physical)),
            "outside_worktrees": list(map(str, outside)),
            "git_blockers": {
                **self._git_issues(self.logical, logical),
                **self._git_issues(self.backing, physical),
            },
        }

    def _git_issues(self, root: Path, paths: dict[Path, list[bytes]]) -> dict[str, str]:
        issues: dict[str, str] = {}
        for path, fields in paths.items():
            try:
                verify_checkout(self.gitdir, root, path, fields)
            except (Blocked, OSError) as exc:
                issues[str(path)] = str(exc)
        return issues

    def _identity(self, path: Path) -> tuple[str, int] | None:
        return self.linux.identity(path) if path.exists() else None

    def _report(self, scratch: Mount, public: Mount | None) -> dict[str, object]:
        git = self._git_report()
        unmanaged = self._unmanaged_entries(git, public)
        return {
            "repo": str(self.repo),
            "public": str(self.logical),
            "source": str(self.backing),
            "mount_namespace": os.readlink("/proc/self/ns/mnt"),
            "scratch": {
                **asdict(scratch),
                "target": str(scratch.target),
                "root": str(scratch.root),
            },
            "repo_device": self.linux.identity(self.repo)[0],
            "public_mount_id": public.mount_id if public else None,
            "public_identity": self._identity(self.logical),
            "source_identity": self._identity(self.backing),
            "apply_ready": not git["git_blockers"]
            and not unmanaged
            and (
                (public is not None and not git["physical_worktrees"])
                or self._empty_and_unregistered(git)
            ),
            "rollback_ready": public is None and self._empty_and_unregistered(git),
            "unmanaged_entries": unmanaged,
            **git,
        }

    def _unmanaged_entries(
        self,
        git: dict[str, list[str] | dict[str, str]],
        public: Mount | None,
    ) -> list[str]:
        roots = [(self.logical, git["logical_worktrees"])]
        if public is None:
            roots.append((self.backing, git["physical_worktrees"]))
        unmanaged: list[str] = []
        for root, registered in roots:
            known = {Path(value) for value in registered}
            if directory(root):
                unmanaged.extend(
                    str(path) for path in root.iterdir() if path not in known
                )
        return sorted(unmanaged)

    def _empty_and_unregistered(
        self, git: dict[str, list[str] | dict[str, str]]
    ) -> bool:
        return (
            not git["logical_worktrees"]
            and not git["physical_worktrees"]
            and _empty(self.logical)
            and _empty(self.backing)
        )

    def execute(self, action: str) -> dict[str, object]:
        self._path_checks()
        if action == "dry-run":
            if self.activity_check is not None:
                self._guard()
            return self._report(*self._mounts())
        with _lock(self.scratch), _lock(self.gitdir):
            self._guard()
            _, public = self._mounts()
            if action == "apply":
                self._apply(public)
            elif action == "rollback":
                self._rollback()
            else:
                raise ValueError(f"unknown storage action: {action}")
            return self._report(*self._mounts())

    def _apply(self, public: Mount | None) -> None:
        git = self._git_report()
        if public is not None:
            if git["git_blockers"] or git["physical_worktrees"]:
                raise Blocked("mounted worktree Git metadata needs operator attention")
            if self._unmanaged_entries(git, public):
                raise Blocked("mounted worktree storage contains unmanaged entries")
            return
        if not self._empty_and_unregistered(git):
            raise Blocked("new checkout setup requires empty, unregistered directories")
        self._guard()
        self._mounts()
        self._prepare_empty_paths()
        self._guard()
        if self._mounts()[1] is not None or not self._empty_and_unregistered(
            self._git_report()
        ):
            raise Blocked("a mount, file or registration appeared before cutover")
        self.linux.bind(self.backing, self.logical)
        if self._mounts()[1] is None:
            raise Blocked("bind mount was not observed")

    def _prepare_empty_paths(self) -> None:
        self.backing.parent.mkdir(exist_ok=True)
        owner = self.repo.stat()
        _prepare_directory(self.backing, owner)
        source = self.backing.stat()
        if source.st_uid != owner.st_uid or source.st_mode & 0o300 != 0o300:
            raise Blocked(
                "scratch directory must be writable and searchable by the repo owner"
            )
        _prepare_directory(self.logical, owner)

    def _rollback(self) -> None:
        self._guard()
        _, public = self._mounts()
        if not self._empty_and_unregistered(self._git_report()):
            raise Blocked("drain the worktrees and empty the directory before rollback")
        if public is None:
            return
        self.linux.unmount(self.logical)
        if self._mounts()[1] is not None:
            raise Blocked("bind mount is still present")
        if not self._empty_and_unregistered(self._git_report()):
            self.linux.bind(self.backing, self.logical)
            if self._mounts()[1] is None:
                raise Blocked("failed to restore bind over populated public directory")
            raise Blocked("hidden public directory is not empty; bind restored")

    def add(self, name: str, start: str) -> Path:
        self._path_checks()
        if self.repo.stat().st_uid != os.geteuid():
            raise Blocked("run worktree creation as the repository owner")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name):
            raise Blocked("invalid worktree or branch name")
        target = self.logical / name
        with _lock(self.gitdir):
            if self._mounts()[1] is None:
                raise Blocked(
                    "creating a scratch worktree requires an active verified bind"
                )
            if target.exists() or target.is_symlink():
                raise Blocked(f"worktree already exists: {target}")
            git_add(self.repo, target, name, start)
        return target


def _prepare_directory(path: Path, owner: os.stat_result) -> None:
    if directory(path):
        return
    stage = Path(tempfile.mkdtemp(prefix=".worktree-prep-", dir=path.parent))
    fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        stage_info = os.fstat(fd)
        if (stage_info.st_uid, stage_info.st_gid) != (owner.st_uid, owner.st_gid):
            os.fchown(fd, owner.st_uid, owner.st_gid)
        mode = stat.S_IMODE(owner.st_mode)
        os.fchmod(fd, mode)
        if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
            raise Blocked(f"could not preserve repository permissions for {path}")
    finally:
        os.close(fd)
    if directory(path):
        raise Blocked(f"directory appeared during preparation: {path}")
    stage.rename(path)


def _inside_managed_boundary(
    target: Path, gitdir: Path, logical: Path, backing: Path
) -> bool:
    return (
        target == backing.parent
        or target.is_relative_to(backing)
        or target.is_relative_to(logical)
        or target.is_relative_to(gitdir)
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("dry-run", "apply", "rollback", "add"))
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--scratch-mount", default=Path("/scratch"), type=Path)
    parser.add_argument("--scratch-device", required=True, metavar="MAJOR:MINOR")
    parser.add_argument("--activity-check", type=lambda value: Path(value).absolute())
    parser.add_argument("--name")
    parser.add_argument("--start-point", default="HEAD")
    args = parser.parse_args()
    tool = Storage(
        args.repo, args.scratch_mount, args.scratch_device, args.activity_check
    )
    try:
        if args.action == "add":
            if args.name is None:
                parser.error("add requires --name")
            print(tool.add(args.name, args.start_point))
            return 0
        result = tool.execute(args.action)
    except (Blocked, OSError, ValueError) as exc:
        print(
            json.dumps({"repo": str(tool.repo), "blocked": str(exc)}), file=sys.stderr
        )
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
