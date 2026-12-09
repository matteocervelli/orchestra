from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from orchestra import worktree_storage as storage
from orchestra.worktree_mounts import Blocked, LinuxMounts, Mount, identity, mount_table


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


class FixtureMounts(LinuxMounts):
    """Simulate shared directory visibility with fixture-only renames."""

    def __init__(self, scratch: Path) -> None:
        self.scratch = scratch
        self.extra: list[Mount] = []
        self.source: Path | None = None
        self.target: Path | None = None
        self.fail_bind = False

    def mounts(self) -> list[Mount]:
        rows = [Mount(501, "90:5", Path("/"), self.scratch, "fixture"), *self.extra]
        if self.target and self.source:
            rows.append(
                Mount(
                    502,
                    "90:5",
                    Path("/") / self.source.relative_to(self.scratch),
                    self.target,
                    "fixture",
                )
            )
        return rows

    def identity(self, path: Path) -> tuple[str, int]:
        if path == self.source and self.target is not None:
            return self.identity(self.target)
        if path.is_relative_to(self.scratch) or path == self.target:
            return "90:5", path.stat().st_ino
        return identity(path)

    def bind(self, source: Path, target: Path) -> None:
        if self.fail_bind:
            raise Blocked("simulated bind failure")
        target.rename(target.with_name(".fixture-mountpoint"))
        source.rename(target)
        source.mkdir()
        self.source, self.target = source, target

    def unmount(self, target: Path) -> None:
        assert self.source is not None
        target.replace(self.source)
        target.with_name(".fixture-mountpoint").rename(target)
        self.source, self.target = None, None


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "main checkout"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "fixture@example.test")
    git(root, "config", "user.name", "Fixture")
    (root / "tracked").write_text("initial\n")
    (root / ".gitignore").write_text("/.worktrees/\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "seed")
    return root


def activity(root: Path, **overrides: object) -> Path:
    check = root / "activity-check"
    data: dict[str, object] = {key: [] for key in storage.CONSUMERS}
    data.update({"fenced": True})
    data.update(overrides)
    check.write_text(
        f"#!{sys.executable}\nimport json, sys\n"
        f"result = json.loads({json.dumps(data)!r})\n"
        "result.setdefault('scope', sys.argv[1:])\n"
        "print(json.dumps(result))\n"
    )
    check.chmod(0o700)
    return check


@pytest.fixture
def tool(repo: Path) -> storage.Storage:
    scratch = repo.parent / "scratch fixture"
    scratch.mkdir()
    return storage.Storage(
        repo, scratch, "90:5", activity(repo.parent), FixtureMounts(scratch)
    )


def test_new_base_keeps_logical_git_paths_and_rolls_back(tool: storage.Storage) -> None:
    tool.logical.mkdir()
    original_identity = tool.linux.identity(tool.logical)
    dry = tool.execute("dry-run")
    assert dry["apply_ready"] is True
    assert dry["public_mount_id"] is None
    assert not tool.backing.exists()

    mounted = tool.execute("apply")
    assert mounted["public_mount_id"] == 502
    assert mounted["public_identity"] == mounted["source_identity"]
    assert tool.execute("apply") == mounted

    target = tool.logical / "checkout"
    git(tool.repo, "worktree", "add", "-qb", "fixture/new", str(target))
    assert target.resolve().parent == tool.logical
    assert git(target, "status", "--porcelain") == b""
    listed = git(tool.repo, "worktree", "list", "--porcelain", "-z")
    assert f"worktree {target}".encode() in listed
    assert str(tool.backing).encode() not in listed
    assert tool.execute("dry-run")["git_blockers"] == {}
    assert tool.execute("dry-run")["rollback_ready"] is False
    with pytest.raises(Blocked, match="drain the worktrees"):
        tool.execute("rollback")
    assert git(tool.repo, "worktree", "list", "--porcelain", "-z") == listed

    git(tool.repo, "worktree", "remove", str(target))
    assert not target.exists()
    rolled = tool.execute("rollback")
    assert rolled["public_mount_id"] is None
    assert rolled["public_identity"] == original_identity
    assert tool.execute("rollback") == rolled


def test_mounted_bind_rejects_unmanaged_entries(tool: storage.Storage) -> None:
    tool.execute("apply")
    unmanaged = tool.logical / "unmanaged"
    unmanaged.mkdir()
    report = tool.execute("dry-run")
    assert report["apply_ready"] is False
    assert report["unmanaged_entries"] == [str(unmanaged)]
    with pytest.raises(Blocked, match="unmanaged entries"):
        tool.execute("apply")
    unmanaged.rmdir()


def test_rollback_remounts_when_hidden_public_directory_is_populated(
    tool: storage.Storage,
) -> None:
    tool.execute("apply")
    hidden = tool.logical.with_name(".fixture-mountpoint")
    (hidden / "unexpected").write_text("preserve")
    with pytest.raises(Blocked, match="hidden public directory is not empty"):
        tool.execute("rollback")
    assert tool.execute("dry-run")["public_mount_id"] == 502
    assert (hidden / "unexpected").read_text() == "preserve"


def test_scratch_worktree_adapter_registers_the_public_path(
    tool: storage.Storage,
) -> None:
    with pytest.raises(Blocked, match="requires an active verified bind"):
        tool.add("launcher", "HEAD")
    report = tool.execute("apply")
    assert report["source"] == str(
        tool.scratch / "worktrees" / f"{tool.repo.parent.name}--{tool.repo.name}"
    )
    target = tool.add("launcher", "HEAD")
    assert target == tool.logical / "launcher"
    assert git(target, "branch", "--show-current") == b"launcher\n"
    registered = git(tool.repo, "worktree", "list", "--porcelain")
    assert f"worktree {target}\n".encode() in registered
    assert str(report["source"]).encode() not in registered
    with pytest.raises(Blocked, match="already exists"):
        tool.add("launcher", "HEAD")
    git(tool.repo, "worktree", "remove", str(target))


def test_shell_launcher_checks_the_mount_via_the_cli(repo: Path) -> None:
    scratch = Path("/dev/shm")
    mounted = next((row for row in mount_table() if row.target == scratch), None)
    if mounted is None or identity(repo)[0] == mounted.device:
        pytest.skip("fixture needs a second Linux mount")
    python_bin = repo.parent / "bin"
    python_bin.mkdir()
    launcher_python = python_bin / "python3.12"
    launcher_python.write_text('#!/bin/sh\nexec "$TEST_ORCHESTRA_PYTHON" "$@"\n')
    launcher_python.chmod(0o700)
    script = Path(__file__).resolve().parents[2] / "scripts" / "scratch-worktree.sh"
    result = subprocess.run(
        ["/bin/sh", str(script), str(repo), "launcher", "HEAD"],
        env={
            **os.environ,
            "PATH": str(python_bin),
            "TEST_ORCHESTRA_PYTHON": sys.executable,
            "ORCHESTRA_SCRATCH_MOUNT": str(scratch),
            "ORCHESTRA_SCRATCH_DEVICE": identity(scratch)[0],
        },
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1
    assert (
        b"creating a scratch worktree requires an active verified bind" in result.stderr
    )
    assert b"branch refs/heads/launcher\n" not in git(
        repo, "worktree", "list", "--porcelain"
    )
    assert not (repo / ".worktrees" / "launcher").exists()


@pytest.mark.parametrize("layout", ["logical", "backing"])
def test_populated_storage_is_untouched(tool: storage.Storage, layout: str) -> None:
    directory = getattr(tool, layout)
    existing = directory / "existing"
    git(tool.repo, "worktree", "add", "-qb", "fixture/old", str(existing))
    (existing / "notes").write_text("local edits")
    before = git(tool.repo, "worktree", "list", "--porcelain", "-z")
    info = existing.stat()
    result = tool.execute("dry-run")
    assert result["apply_ready"] is False
    assert result["rollback_ready"] is False
    key = "logical_worktrees" if layout == "logical" else "physical_worktrees"
    assert result[key] == [str(existing)]
    assert result["outside_worktrees"] == []
    with pytest.raises(Blocked, match="requires empty, unregistered directories"):
        tool.execute("apply")
    with pytest.raises(Blocked, match="drain the worktrees"):
        tool.execute("rollback")
    assert git(tool.repo, "worktree", "list", "--porcelain", "-z") == before
    assert (existing / "notes").read_text() == "local edits"
    assert existing.stat().st_ino == info.st_ino


@pytest.mark.parametrize("layout", ["logical", "backing"])
def test_dry_run_reports_invalid_git_checkout_without_writes(
    tool: storage.Storage,
    layout: str,
) -> None:
    path = getattr(tool, layout) / "locked"
    elsewhere = tool.repo.parent / "separate"
    git(tool.repo, "worktree", "add", "-qb", "fixture/separate", str(elsewhere))
    git(tool.repo, "worktree", "add", "-qb", "fixture/locked", str(path))
    git(tool.repo, "worktree", "lock", str(path))
    result = tool.execute("dry-run")
    assert result["git_blockers"] == {
        str(path): f"locked, missing or noncanonical worktree: {path}"
    }
    assert result["outside_worktrees"] == [str(elsewhere)]
    assert sorted(result["logical_worktrees"] + result["physical_worktrees"]) == [
        str(path)
    ]


@pytest.mark.parametrize("category", storage.CONSUMERS)
def test_active_consumer_blocks_changes(tool: storage.Storage, category: str) -> None:
    activity(tool.repo.parent, **{category: ["fixture-consumer"]})
    with pytest.raises(Blocked, match=category):
        tool.execute("apply")
    assert not tool.logical.exists()
    assert not tool.backing.exists()


@pytest.mark.parametrize("report", [{"fenced": False}, {"scope": []}, {"lanes": None}])
def test_unverified_activity_check_blocks_apply(
    tool: storage.Storage, report: dict[str, object]
) -> None:
    activity(tool.repo.parent, **report)
    with pytest.raises(Blocked, match="unverified"):
        tool.execute("apply")
    assert not tool.logical.exists()


def test_active_lane_blocks_rollback(tool: storage.Storage) -> None:
    before = tool.execute("apply")
    activity(tool.repo.parent, lanes=["fixture-lane"])
    with pytest.raises(Blocked, match="lanes"):
        tool.execute("rollback")
    assert tool._report(*tool._mounts()) == before


def test_lane_admitted_during_preparation_blocks_bind(
    tool: storage.Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    prepare = tool._prepare_empty_paths

    def prepare_then_admit() -> None:
        prepare()
        activity(tool.repo.parent, lanes=["fixture-lane"])

    monkeypatch.setattr(tool, "_prepare_empty_paths", prepare_then_admit)
    with pytest.raises(Blocked, match="lanes"):
        tool.execute("apply")
    assert tool._mounts()[1] is None


def test_failed_bind_leaves_empty_directories_and_can_resume(
    tool: storage.Storage,
) -> None:
    assert isinstance(tool.linux, FixtureMounts)
    tool.linux.fail_bind = True
    with pytest.raises(Blocked, match="simulated bind failure"):
        tool.execute("apply")
    assert tool.logical.is_dir()
    assert tool.backing.is_dir()
    assert tool.execute("dry-run")["public_mount_id"] is None
    assert tool.execute("rollback")["public_mount_id"] is None
    tool.linux.fail_bind = False
    assert tool.execute("apply")["public_mount_id"] == 502


def test_new_bases_remain_usable_after_rollback(tool: storage.Storage) -> None:
    tool.repo.chmod(0o2750)
    tool.execute("apply")
    tool.execute("rollback")
    owner = tool.repo.stat()
    for path in (tool.logical, tool.backing):
        attrs = path.stat()
        assert (attrs.st_uid, attrs.st_gid) == (owner.st_uid, owner.st_gid)
        assert stat.S_IMODE(attrs.st_mode) == 0o2750
    git(
        tool.repo,
        "worktree",
        "add",
        "-qb",
        "fixture/local",
        str(tool.logical / "local"),
    )


def test_refuse_nested_mount(tool: storage.Storage) -> None:
    assert isinstance(tool.linux, FixtureMounts)
    tool.linux.extra.append(
        Mount(711, "90:7", Path("/"), tool.logical / "mount", "fixture")
    )
    with pytest.raises(Blocked, match="unexpected mount boundary"):
        tool.execute("apply")
    assert not tool.backing.exists()


def test_refuse_backing_already_mounted_elsewhere(tool: storage.Storage) -> None:
    assert isinstance(tool.linux, FixtureMounts)
    root = Path("/") / tool.backing.relative_to(tool.scratch)
    tool.linux.extra.append(
        Mount(711, tool.device, root, tool.repo / "other", "fixture")
    )
    with pytest.raises(Blocked, match="already exposed"):
        tool.execute("apply")


def test_symlink_cannot_preserve_canonical_git_and_gc_path(
    tool: storage.Storage,
) -> None:
    tool.backing.mkdir(parents=True)
    tool.logical.symlink_to(tool.backing, target_is_directory=True)
    public = tool.logical / "existing"
    git(tool.repo, "worktree", "add", "-qb", "fixture/existing", str(public))
    assert public.resolve().parent != tool.repo / ".worktrees"
    assert str(public.resolve()).encode() in git(
        tool.repo, "worktree", "list", "--porcelain"
    )
    with pytest.raises(Blocked, match="real directory"):
        tool.execute("dry-run")


def test_real_scratch_mount_device_is_checked(repo: Path) -> None:
    scratch = Path("/dev/shm")
    expected = next((mount for mount in mount_table() if mount.target == scratch), None)
    if expected is None or identity(repo)[0] == expected.device:
        pytest.skip("fixture needs a second Linux mount")
    with tempfile.TemporaryDirectory(dir=scratch) as root:
        nested = storage.Storage(repo, Path(root), expected.device, None)
        with pytest.raises(Blocked, match="expected one mount"):
            nested.execute("dry-run")
    wrong = storage.Storage(repo, scratch, "0:0", None)
    with pytest.raises(Blocked, match="device mismatch"):
        wrong.execute("dry-run")
    real = storage.Storage(repo, scratch, expected.device, None)
    assert real.execute("dry-run")["scratch"] == {
        "mount_id": expected.mount_id,
        "device": expected.device,
        "root": str(expected.root),
        "target": str(scratch),
        "fstype": expected.fstype,
    }
