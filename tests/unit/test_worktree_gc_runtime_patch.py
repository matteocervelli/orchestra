"""Mandatory rehearsal against the pinned operational runtime source."""

from __future__ import annotations

import hashlib
import importlib
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from orchestra import worktree_gc_gates

ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIGESTS = {
    "cleanup_safety.py": (
        "7fef7af2640b2cfc999f8569b3603e8161f5c72301c5daf89210799852e592af"
    ),
    "post_merge.py": "442da7b4f3b9d8918efc6ef87e6b07a16574f2d786a8dbab51baf947febf9e77",
    "worktree_gc.py": (
        "867a005aa79be983a0ff966ce9b30ef9c630bb94bfb3e9c7e77863a61a51e222"
    ),
    "worktree_gc_daily.py": (
        "4ab713296ec397534aeed7e26cc3832f8d9d171647841ed1409e66fee8010481"
    ),
}


def test_patched_runtime_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_base = os.environ.get("ORCHESTRA_TEST_GC_RUNTIME_SOURCE")
    base = configured_base or str(ROOT / "tests/fixtures/worktree_gc_runtime")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    others = (
        "cleanup_config_paths.py",
        "post_merge_cleanup.py",
        "worktree_gc_report.py",
    )
    for filename in (*RUNTIME_DIGESTS, *others):
        source_name = filename if configured_base else f"{filename}.txt"
        source = Path(base) / "bin" / source_name
        if filename in RUNTIME_DIGESTS:
            assert (
                hashlib.sha256(source.read_bytes()).hexdigest()
                == RUNTIME_DIGESTS[filename]
            )
        shutil.copy2(source, binaries / filename)
    shutil.copy2(Path(worktree_gc_gates.__file__), binaries / "worktree_gc_gates.py")
    patch = ROOT / "deploy/patches/worktree-gc-gates.patch"
    for mode in [("--check",), ()]:
        subprocess.run(["git", "apply", *mode, str(patch)], check=True, cwd=tmp_path)
    monkeypatch.syspath_prepend(str(binaries))
    safety = importlib.import_module("cleanup_safety")
    gc = importlib.import_module("worktree_gc")
    post_merge = importlib.import_module("post_merge")
    repo = tmp_path / "repo"
    worktree = repo / ".worktrees" / "topic"
    head = "a" * 40
    aliases = ("github", "mirror/fixture", "forgejo", "forge/fixture")
    row = {
        "worktree": str(worktree),
        "branch": "topic",
        "head": head,
        "class": "REMOVIBILE_PULITO",
        "merged_check": True,
    }
    report = {"worktrees": [row], "bases": {"github/main": head, "forgejo/main": head}}
    assert not gc.is_class_a({**row, "branch": "release"})
    assert not gc.is_class_a({**row, "branch": "release/v1"})
    assert not gc.is_class_a({**row, "class": "RECENTE"})

    now = 48 * 3600 + 1
    activity = Mock(return_value=0)
    open_github = Mock(return_value=[])
    open_forgejo = Mock(return_value=[])
    make_bundle = Mock(return_value=tmp_path / "bundle")
    check_runtime = Mock(return_value=None)
    remove = Mock(return_value={"status": "fatto"})
    for obj, name, value in [
        (gc, "Inspector", lambda *_, **__: Mock(last_activity=activity)),
        (gc, "process_cwds", lambda: ({}, [], {})),
        (gc, "tmux_windows", list),
        (gc, "forge_protected_any", lambda *_: False),
        (gc.time, "time", lambda: now),
        (safety, "forge_urls", lambda _: aliases),
        (safety, "Forges", lambda: Mock(forgejo_open_prs=open_forgejo)),
        (safety, "worktree_blocker", check_runtime),
        (safety, "remove_local", remove),
        (gc.gates, "github_open_prs", open_github),
        (gc.gates, "make_verified_bundle", make_bundle),
    ]:
        monkeypatch.setattr(obj, name, value)

    activity.return_value = 2
    assert gc.execute_class_a(repo, report)[0]["motivo"] == "worktree recente"
    activity.return_value = 0

    pull = {"head": {"ref": "topic", "sha": head}, "base": {"ref": "main"}}
    for inventory in [open_github, open_forgejo]:
        inventory.return_value = [pull]
        assert gc.execute_class_a(repo, report)[0]["motivo"] == "PR aperta"
        inventory.return_value = []
        inventory.side_effect = gc.gates.GateError("inventario non leggibile")
        assert gc.execute_class_a(repo, report)[0]["status"] == "errore"
        inventory.side_effect = None

    check_runtime.return_value = "worktree usato da unit"
    assert gc.execute_class_a(repo, report)[0]["motivo"] == "worktree usato da unit"
    check_runtime.return_value = None
    make_bundle.assert_not_called()
    remove.assert_not_called()
    make_bundle.side_effect = gc.gates.GateError("bundle corrotto")
    assert gc.execute_class_a(repo, report)[0]["status"] == "errore"
    make_bundle.side_effect = None
    remove.assert_not_called()

    activity.side_effect = [0, 2]
    assert gc.execute_class_a(repo, report)[0]["motivo"] == "worktree recente"
    activity.side_effect = None
    remove.assert_not_called()

    # With every gate satisfied the executor requests a guarded removal exactly once.
    assert gc.execute_class_a(repo, report)[0]["status"] == "fatto"
    assert remove.call_args.kwargs["bundled_head"] == head

    # Exercise the real lower-level guard using only in-memory Git responses.
    monkeypatch.undo()
    repo.mkdir()
    worktree.mkdir(parents=True)
    records = [
        {"worktree": str(repo)},
        {"worktree": str(worktree), "branch": "refs/heads/topic"},
    ]
    monkeypatch.setattr(safety, "require_unreferenced", lambda *_: None)
    monkeypatch.setattr(safety, "worktree_entries", Mock(return_value=records))
    monkeypatch.setattr(safety, "merged_into_all", lambda *_: True)
    monkeypatch.setattr(safety, "runtime_blocker", lambda _: "runtime in uso")

    def git_response(_repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        answer = "" if args[0] == "status" else head
        return subprocess.CompletedProcess([], 0, stdout=answer, stderr="")

    git = Mock(side_effect=git_response)
    monkeypatch.setattr(safety, "git", git)
    blocked = safety.remove_local(
        repo, "topic", [head], cwds={}, windows=[], worktree=worktree, bundled_head=head
    )
    assert blocked["motivo"] == "runtime in uso"
    assert call(repo, "worktree", "remove", str(worktree)) not in git.call_args_list
    monkeypatch.setattr(safety, "runtime_blocker", lambda _: None)
    monkeypatch.setattr(
        safety, "worktree_entries", Mock(side_effect=[records, records, records[:1]])
    )
    result = safety.remove_local(
        repo, "topic", [head], cwds={}, windows=[], worktree=worktree, bundled_head=head
    )
    assert result["status"] == "fatto"
    assert call(repo, "worktree", "remove", str(worktree)) in git.call_args_list
    assert git.call_args == call(
        repo, "update-ref", "--no-deref", "-d", "refs/heads/topic", head
    )
    assert all("--force" not in invocation.args for invocation in git.call_args_list)
    assert worktree.exists()

    switched = [
        records[0],
        {"worktree": str(worktree), "branch": "refs/heads/protected"},
    ]
    monkeypatch.setattr(
        safety, "worktree_entries", Mock(side_effect=[records, switched])
    )
    git.reset_mock()
    result = safety.remove_local(
        repo, "topic", [head], cwds={}, windows=[], worktree=worktree, bundled_head=head
    )
    assert result["motivo"] == "Ramo del worktree cambiato"
    assert call(repo, "worktree", "remove", str(worktree)) not in git.call_args_list

    enqueue = Mock()
    monkeypatch.setattr(
        post_merge, "find_target", lambda *_: Mock(forgejo_repo="forge/fixture")
    )
    monkeypatch.setattr(post_merge, "activity", lambda: ({}, []))
    monkeypatch.setattr(post_merge, "post_merge", lambda *_, **__: {"ok": True})
    monkeypatch.setattr(post_merge, "enqueue_cleanup", enqueue)
    assert post_merge.main(["mirror/fixture", "20", head]) == 0
    enqueue.assert_not_called()
    assert (
        post_merge.main(
            [
                "--after-push",
                "forge/fixture",
                "mirror/fixture",
                "refs/heads/main",
                head,
            ]
        )
        == 0
    )
    enqueue.assert_called_once()
    enqueue.reset_mock()
    assert (
        post_merge.main(
            [
                "--after-push",
                "forge/other",
                "mirror/fixture",
                "refs/heads/main",
                head,
            ]
        )
        == 2
    )
    enqueue.assert_not_called()
