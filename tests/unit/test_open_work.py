from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orchestra.open_work import (
    CommandResult,
    InputError,
    RepositorySpec,
    collect_repository,
    load_repository_config,
)
from orchestra.open_work_delivery import atomic_write, render_markdown
from orchestra.open_work_runtime import collect_lanes, collect_queue

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/lavori_aperti"


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def repository(tmp_path: Path) -> tuple[RepositorySpec, Path]:
    repo = tmp_path / "demo"
    worktree = tmp_path / "demo-feature"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Synthetic Test")
    git(repo, "config", "user.email", "synthetic@example.invalid")
    (repo / "tracked.txt").write_text("base\n")
    git(repo, "add", "tracked.txt")
    git(repo, "commit", "-m", "base")
    git(repo, "worktree", "add", "-b", "feature/open", str(worktree))
    (worktree / "tracked.txt").write_text("candidate\n")
    git(worktree, "commit", "-am", "candidate")
    return (
        RepositorySpec(
            name="demo",
            path=repo,
            base="main",
            forgejo="example/demo",
            github="example/demo",
        ),
        worktree,
    )


def fake_forges(argv: tuple[str, ...]) -> CommandResult:
    if argv[:3] == ("fj", "pr", "list"):
        return CommandResult(
            0,
            "  #7     Forgejo synthetic change"
            "                                      feature/fj -> main\n",
        )
    if argv[:3] == ("gh", "pr", "list"):
        return CommandResult(
            0,
            json.dumps(
                [
                    {
                        "number": 8,
                        "title": "GitHub synthetic change",
                        "url": "https://github.com/example/demo/pull/8",
                        "headRefName": "feature/gh",
                        "baseRefName": "main",
                    }
                ]
            ),
        )
    raise AssertionError(argv)


def test_collects_unmerged_worktree_branch_and_open_prs(tmp_path: Path) -> None:
    spec, worktree = repository(tmp_path)
    result = collect_repository(spec, forge_runner=fake_forges)

    assert [(item.branch, item.head) for item in result.worktrees] == [
        ("feature/open", git(worktree, "rev-parse", "HEAD").strip())
    ]
    assert [item.branch for item in result.branches] == ["feature/open"]
    assert [(item.forge, item.number) for item in result.pull_requests] == [
        ("forgejo", 7),
        ("github", 8),
    ]
    assert result.errors == []


def test_forge_errors_are_metadata_only_and_do_not_hide_git_work(
    tmp_path: Path,
) -> None:
    spec, _ = repository(tmp_path)

    def failed(argv: tuple[str, ...]) -> CommandResult:
        forge = argv[0]
        return CommandResult(9, "", f"secret response from {forge}")

    result = collect_repository(spec, forge_runner=failed)

    assert [item.branch for item in result.branches] == ["feature/open"]
    assert [(error.source, error.code) for error in result.errors] == [
        ("forgejo", 9),
        ("github", 9),
    ]
    assert "secret response" not in repr(result.errors)


def test_github_collects_more_than_one_hundred_open_prs(tmp_path: Path) -> None:
    spec, _ = repository(tmp_path)

    def many(argv: tuple[str, ...]) -> CommandResult:
        if argv[0] == "fj":
            return CommandResult(0, "  (no open PRs)\n")
        rows = [
            {
                "number": number,
                "title": f"Synthetic PR {number}",
                "url": "https://untrusted.invalid/ignored",
                "headRefName": f"feature/{number}",
                "baseRefName": "main",
            }
            for number in range(1, 102)
        ]
        return CommandResult(0, json.dumps(rows))

    result = collect_repository(spec, forge_runner=many)

    github = [item for item in result.pull_requests if item.forge == "github"]
    assert len(github) == 101
    assert github[-1].url == "https://github.com/example/demo/pull/101"
    assert result.errors == []


def test_forgejo_limit_is_reported_instead_of_silently_truncated(
    tmp_path: Path,
) -> None:
    spec, _ = repository(tmp_path)

    def capped(argv: tuple[str, ...]) -> CommandResult:
        if argv[0] == "gh":
            return CommandResult(0, "[]")
        lines = [
            f"  #{number:<5} Synthetic {number:<60}  feature/{number} -> main"
            for number in range(1, 51)
        ]
        return CommandResult(0, "\n".join(lines) + "\n")

    result = collect_repository(spec, forge_runner=capped)

    assert result.pull_requests == []
    assert [(error.source, error.code) for error in result.errors] == [("forgejo", 75)]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"version": 2, "repositories": []},
        {
            "version": 1,
            "repositories": [
                {
                    "name": "demo",
                    "path": "relative/path",
                    "base": "main",
                    "forgejo": "example/demo",
                    "github": "example/demo",
                }
            ],
        },
    ],
)
def test_repository_config_rejects_invalid_input(
    tmp_path: Path, payload: object
) -> None:
    path = tmp_path / "repositories.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(InputError):
        load_repository_config(path)


def test_repository_config_rejects_oversized_input(tmp_path: Path) -> None:
    path = tmp_path / "repositories.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))

    with pytest.raises(InputError, match="byte bound"):
        load_repository_config(path)


def test_lane_metadata_never_reads_log_corpus(tmp_path: Path) -> None:
    registry = tmp_path / "scratch/ruoli/lanes"
    logs = tmp_path / "logs"
    registry.mkdir(parents=True)
    logs.mkdir()
    (registry / "pm-demo.json").write_text(
        json.dumps(["live", "finished-without-outcome", "done", "unknown"])
    )
    (logs / "finished-without-outcome.err").write_text(
        "synthetic customer corpus that must never appear\n"
    )
    (logs / "done.exit").write_text("EXIT=0\n")

    states = {
        "live": "running",
        "finished-without-outcome": "interrupted",
        "done": "interrupted",
        "unknown": "unknown",
    }
    lanes, errors = collect_lanes(
        tmp_path, lambda _path, slug: states.get(slug, "unknown")
    )

    assert [(lane.slug, lane.state) for lane in lanes] == [
        ("finished-without-outcome", "no_outcome"),
        ("live", "running"),
    ]
    assert errors == []
    assert all(lane.slug != "unknown" for lane in lanes)
    assert "customer corpus" not in repr(lanes)


def test_lane_registries_reject_unsafe_names_and_symlinks(tmp_path: Path) -> None:
    registries = tmp_path / "scratch/ruoli/lanes"
    registries.mkdir(parents=True)
    (registries / "bad`\nrole.json").write_text(json.dumps(["hidden-lane"]))
    target = tmp_path / "outside.json"
    target.write_text(json.dumps(["linked-lane"]))
    (registries / "linked.json").symlink_to(target)

    lanes, errors = collect_lanes(tmp_path, lambda _path, _slug: "running")

    assert lanes == []
    assert [(error.source, error.subject, error.code) for error in errors] == [
        ("lane-registry", "invalid-registry", 65),
        ("lane-registry", "linked", 65),
    ]
    assert "bad`" not in repr(errors)


def test_queue_tolerates_malformed_rows_and_keeps_only_pending_metadata(
    tmp_path: Path,
) -> None:
    scratch = tmp_path / "scratch"
    queues = scratch / "ruoli"
    queues.mkdir(parents=True)
    shutil.copy(FIXTURES / "a-cto.jsonl.txt", queues / "a-cto.jsonl")
    go_file = scratch / "fixture-go-20261206.md"
    go_file.write_text("content is never rendered")
    now = datetime(2026, 12, 6, 13, 30, tzinfo=UTC)
    old = now - timedelta(days=30)
    os.utime(go_file, (old.timestamp(), old.timestamp()))

    result = collect_queue(tmp_path, now=now)

    assert result.malformed_rows == 2
    assert [item.identifier for item in result.pending_go] == [
        "fixture-go-20261206.md",
        "go-open",
    ]
    assert [item.identifier for item in result.stale_holds] == ["hold-open"]
    assert "Synthetic fixture" not in repr(result)


def test_queue_replaces_unsafe_metadata_with_stable_line_identity(
    tmp_path: Path,
) -> None:
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    queue.write_text(
        json.dumps(
            {
                "event_id": "../customer corpus",
                "ts": "2026-12-06T09:00:00+00:00",
                "da": "pm demo with spaces",
                "tipo": "HOLD",
                "repo": "/private/customer",
            }
        )
        + "\n"
    )

    result = collect_queue(tmp_path, now=datetime(2026, 12, 6, 13, 30, tzinfo=UTC))

    assert result.stale_holds[0].identifier == "line-1"
    assert result.stale_holds[0].source == "unknown"
    assert result.stale_holds[0].subject is None
    assert "customer" not in repr(result)


def test_queue_does_not_treat_ack_substring_as_follow_up(tmp_path: Path) -> None:
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    rows = [
        {
            "event_id": "hold-open",
            "ts": "2026-12-06T09:00:00+00:00",
            "da": "pm-demo",
            "tipo": "HOLD",
            "slug": "stalled-work",
        },
        {
            "event_id": "unrelated",
            "ts": "2026-12-06T09:30:00+00:00",
            "da": "pm-demo",
            "tipo": "fallback",
            "slug": "stalled-work",
        },
    ]
    queue.write_text("".join(json.dumps(row) + "\n" for row in rows))

    result = collect_queue(tmp_path, now=datetime(2026, 12, 6, 13, 30, tzinfo=UTC))

    assert [item.identifier for item in result.stale_holds] == ["hold-open"]


def test_pending_go_accepts_only_safe_regular_files_and_markers(
    tmp_path: Path,
) -> None:
    scratch = tmp_path / "scratch"
    acks = scratch / "acks"
    acks.mkdir(parents=True)
    valid = scratch / "demo-go-20261206.md"
    valid.write_text("corpus is not read")
    (scratch / "bad`\n-go-20261206.md").write_text("must not surface")
    (scratch / "directory-go-20261206.md").mkdir()
    target = tmp_path / "outside-go.md"
    target.write_text("must not surface")
    (scratch / "linked-go-20261206.md").symlink_to(target)
    (acks / "demo-go-20261206.json").mkdir()
    (scratch / "demo-central-20261206.md").mkdir()

    result = collect_queue(tmp_path, now=datetime(2026, 12, 6, 13, 30, tzinfo=UTC))

    assert [item.identifier for item in result.pending_go] == [valid.name]
    assert "bad`" not in repr(result)


def test_pending_go_ignores_older_ack_and_central_markers(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    acks = scratch / "acks"
    acks.mkdir(parents=True)
    go = scratch / "history-go-20261206.md"
    ack = acks / "history-go-20261206.json"
    central = scratch / "history-central-20261201.md"
    go.write_text("request corpus is not read")
    ack.write_text("{}")
    central.write_text("historical corpus is not read")
    os.utime(ack, (1_800_000_000, 1_800_000_000))
    os.utime(central, (1_800_000_001, 1_800_000_001))
    os.utime(go, (1_800_000_100, 1_800_000_100))

    pending = collect_queue(tmp_path).pending_go
    assert [item.identifier for item in pending] == [go.name]

    os.utime(central, (1_800_000_200, 1_800_000_200))
    assert collect_queue(tmp_path).pending_go == []


def test_large_unmatched_queue_is_collected_with_bounded_work(tmp_path: Path) -> None:
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    rows = [
        {
            "event_id": f"hold-{index}",
            "ts": "2026-12-06T09:00:00+00:00",
            "da": "pm-demo",
            "tipo": "HOLD",
            "slug": f"work-{index}",
        }
        for index in range(2_000)
    ]
    queue.write_text("".join(json.dumps(row) + "\n" for row in rows))

    result = collect_queue(tmp_path, now=datetime(2026, 12, 6, 13, 30, tzinfo=UTC))

    assert len(result.stale_holds) == len(rows)


def test_queue_rejects_symlink_input(tmp_path: Path) -> None:
    target = tmp_path / "not-the-queue.jsonl"
    target.write_text("{}\n")
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    queue.symlink_to(target)

    with pytest.raises(InputError, match="queue is unreadable"):
        collect_queue(tmp_path)


def test_atomic_report_write_is_idempotent_and_markdown_is_stable(
    tmp_path: Path,
) -> None:
    output = tmp_path / "scratch/lavori-aperti.md"
    markdown = render_markdown([], [], [], [], malformed_queue_rows=0)

    assert atomic_write(output, markdown)
    first = output.stat()
    assert not atomic_write(output, markdown)
    second = output.stat()
    assert (first.st_ino, first.st_mtime_ns) == (second.st_ino, second.st_mtime_ns)
    assert "Generato" not in markdown
