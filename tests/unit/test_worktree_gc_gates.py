from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from orchestra.worktree_gc_gates import (
    GateError,
    make_verified_bundle,
    open_pr_conflict,
)

HEAD = "a" * 40
OTHER = "b" * 40


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_blocks_open_pr_head_base_and_detached_commit() -> None:
    pull = {"head": {"ref": "topic", "sha": HEAD}, "base": {"ref": "release"}}
    assert open_pr_conflict([pull], "topic", OTHER)
    assert open_pr_conflict([pull], "release", OTHER)
    assert open_pr_conflict([pull], "", HEAD)
    assert not open_pr_conflict([pull], "unrelated", OTHER)
    assert not open_pr_conflict([], "topic", HEAD)


def test_open_pr_inventory_fails_closed_even_after_a_matching_item() -> None:
    pull = {"head": {"ref": "topic", "sha": HEAD}, "base": {"ref": "main"}}
    with pytest.raises(GateError, match="Metadati PR"):
        open_pr_conflict([pull, {"head": None}], "topic", HEAD)


def test_open_pr_inventory_rejects_unsupported_object_format() -> None:
    pull = {
        "head": {"ref": "topic", "sha": "a" * 64},
        "base": {"ref": "main"},
    }
    with pytest.raises(GateError, match="Metadati PR non validi"):
        open_pr_conflict([pull], "topic", HEAD)


@pytest.fixture
def checkout(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "work"
    repo.mkdir()
    git(repo, "init", "-b", "main").check_returncode()
    git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "--allow-empty",
        "-m",
        "fixture",
    ).check_returncode()
    return repo, git(repo, "rev-parse", "HEAD").stdout.strip()


def test_bundle_recovers_expected_commit(
    checkout: tuple[Path, str], tmp_path: Path
) -> None:
    repo, head = checkout
    recovery = make_verified_bundle(repo, head, tmp_path / "archive", git)
    verify = tmp_path / "fresh.git"
    git(tmp_path, "init", "--bare", "--template=", str(verify)).check_returncode()
    git(verify, "bundle", "unbundle", str(recovery)).check_returncode()
    git(verify, "cat-file", "-e", f"{head}^{{commit}}").check_returncode()
    assert recovery.is_file()


def test_bundle_for_a_different_head_is_not_published(
    checkout: tuple[Path, str], tmp_path: Path
) -> None:
    repo, _ = checkout
    archive = tmp_path / "archive"
    with pytest.raises(GateError, match="HEAD atteso"):
        make_verified_bundle(repo, OTHER, archive, git)
    assert list(archive.iterdir()) == []


def test_bundle_verification_failure_is_not_published(
    checkout: tuple[Path, str], tmp_path: Path
) -> None:
    repo, head = checkout
    archive = tmp_path / "archive"

    def bad_pack(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
        if args[:2] == ("bundle", "verify"):
            bundle = Path(args[2])
            bundle.write_bytes(bundle.read_bytes()[:-32])
        return git(path, *args)

    with pytest.raises(GateError, match="Verifica bundle"):
        make_verified_bundle(repo, head, archive, bad_pack)
    assert list(archive.iterdir()) == []
