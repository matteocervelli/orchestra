from __future__ import annotations

import json
from pathlib import Path

import pytest

from orchestra.project_control.models import DIMENSIONS, Observation, Report
from orchestra.project_control.projection import project_report


def report(time: str = "2026-11-25T10:00:00+00:00") -> Report:
    observations = [
        Observation(d, d, "not_configured", "synthetic", time, {}, "PM", "Verify.")
        for d in DIMENSIONS
    ]
    observations[0].status = "ok"
    observations[0].facts = {"service_status": "healthy", "version": "1.0.0"}
    return Report("example", time, observations)


def messages(root: Path) -> list[dict[str, object]]:
    path = root / "scratch/ruoli/a-cto.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_projection_preserves_pm_and_unknowns(tmp_path: Path) -> None:
    pm = tmp_path / "stato/example.md"
    pm.parent.mkdir()
    pm.write_text("Authored PM text")
    result = project_report(report(), tmp_path, enqueue=True)
    assert result["enqueued"] is True
    assert pm.read_text() == "Authored PM text"
    assert (tmp_path / "stato/controllo-example.md").exists()
    assert len(messages(tmp_path)) == 1
    assert len(str(messages(tmp_path)[0]["testo"]).splitlines()) <= 12
    dashboard = json.loads(Path(str(result["dashboard"])).read_text())
    unknown = dashboard["health"]["gates"][1]
    assert unknown["status"] == "WARN"
    assert unknown["verified"] is False


def test_clock_change_does_not_repeat_notification(tmp_path: Path) -> None:
    first = project_report(report(), tmp_path, enqueue=True)
    second = project_report(report("2026-11-25T11:00:00+00:00"), tmp_path, enqueue=True)
    assert first["run_id"] != second["run_id"]
    assert second["enqueued"] is False
    assert len(messages(tmp_path)) == 1


def test_changed_status_notifies_again(tmp_path: Path) -> None:
    project_report(report(), tmp_path, enqueue=True)
    changed = report("2026-11-25T11:00:00+00:00")
    changed.observations[0].status = "error"
    changed.observations[0].facts["service_status"] = "unhealthy"
    project_report(changed, tmp_path, enqueue=True)
    assert len(messages(tmp_path)) == 2


def test_unqueued_run_does_not_suppress_later_queue(tmp_path: Path) -> None:
    project_report(report(), tmp_path)
    result = project_report(report("2026-11-25T11:00:00+00:00"), tmp_path, enqueue=True)
    assert result["enqueued"] is True
    assert len(messages(tmp_path)) == 1


def test_old_metadata_after_append_recovers_without_duplicate(tmp_path: Path) -> None:
    first = project_report(report(), tmp_path, enqueue=True)
    delivery = tmp_path / "scratch/controllo-progetti/example/delivery.json"
    delivery.write_text("{}")
    retry = project_report(report("2026-11-25T11:00:00+00:00"), tmp_path, enqueue=True)
    assert retry["event_id"] == first["event_id"]
    assert len(messages(tmp_path)) == 1


def test_foreign_status_symlink_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / (tmp_path.name + "-authored.txt")
    outside.write_text("Preserve")
    state = tmp_path / "stato"
    state.mkdir()
    (state / "controllo-example.md").symlink_to(outside)
    with pytest.raises(ValueError):
        project_report(report(), tmp_path)
    assert outside.read_text() == "Preserve"


def test_invalid_project_never_creates_output(tmp_path: Path) -> None:
    value = report()
    value.project = "../foreign"
    with pytest.raises(ValueError):
        project_report(value, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_job_requires_explicit_write_before_loading_config(tmp_path: Path) -> None:
    from orchestra.project_control.job import main

    code = main(
        [
            "example",
            "--config",
            str(tmp_path / "absent.toml"),
            "--runtime-root",
            str(tmp_path / "runtime"),
        ]
    )
    assert code == 1
    assert list(tmp_path.iterdir()) == []


def test_status_returning_to_old_value_is_a_new_event(tmp_path: Path) -> None:
    project_report(report(), tmp_path, enqueue=True)
    changed = report("2026-11-25T11:00:00+00:00")
    changed.observations[0].status = "error"
    project_report(changed, tmp_path, enqueue=True)
    project_report(report("2026-11-25T12:00:00+00:00"), tmp_path, enqueue=True)
    assert len(messages(tmp_path)) == 3


def test_malformed_legacy_queue_record_is_preserved(tmp_path: Path) -> None:
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    queue.write_text("legacy invalid record\n")
    project_report(report(), tmp_path, enqueue=True)
    lines = queue.read_text().splitlines()
    assert lines[0] == "legacy invalid record"
    assert len(lines) == 2


def test_queue_idempotency_reads_only_event_id_token(tmp_path: Path) -> None:
    first = project_report(report(), tmp_path, enqueue=True)
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    event = json.loads(queue.read_text())
    event["unrelated_shared_payload"] = "not project-control input"
    queue.write_text(json.dumps(event) + "\n")

    second = project_report(report("2026-11-25T11:00:00+00:00"), tmp_path, enqueue=True)

    assert first["event_id"] == second["event_id"]
    assert second["enqueued"] is False
    assert len(queue.read_text().splitlines()) == 1


@pytest.mark.parametrize("oversized", [b"x" * (64 * 1024 + 1), b"{}\n" * 1_400_000])
def test_oversized_queue_is_rejected_without_append(
    tmp_path: Path, oversized: bytes
) -> None:
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    queue.write_bytes(oversized)

    with pytest.raises(ValueError, match="acquisition bound"):
        project_report(report(), tmp_path, enqueue=True)

    assert queue.read_bytes() == oversized


def test_snapshot_collision_cannot_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    import orchestra.project_control.projection as projection

    monkeypatch.setattr(projection, "uuid4", lambda: SimpleNamespace(hex="a" * 32))
    first = project_report(report(), tmp_path, enqueue=True)
    snapshot = Path(str(first["snapshot"]))
    original = snapshot.read_bytes()
    with pytest.raises(FileExistsError):
        project_report(report(), tmp_path, enqueue=True)
    assert snapshot.read_bytes() == original
    assert len(messages(tmp_path)) == 1


def test_same_project_runs_are_serialized(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(project_report, report(), tmp_path, enqueue=True)
            for _ in range(2)
        ]
        results = [f.result(timeout=5) for f in futures]
    assert sum(bool(r["enqueued"]) for r in results) == 1
    assert len(messages(tmp_path)) == 1


def test_freshness_changes_notify_but_timestamp_changes_do_not(tmp_path: Path) -> None:
    first = report()
    first.observations[4].facts = {
        "source_timestamp": "2026-11-25T09:00:00+00:00",
        "freshness": "fresh",
        "age_seconds": 3600,
    }
    project_report(first, tmp_path, enqueue=True)
    newer = report("2026-11-25T12:00:00+00:00")
    newer.observations[4].facts = {
        "source_timestamp": "2026-11-25T11:00:00+00:00",
        "freshness": "fresh",
        "age_seconds": 3600,
    }
    project_report(newer, tmp_path, enqueue=True)
    assert len(messages(tmp_path)) == 1
    newer.observed_at = "2026-11-27T12:00:00+00:00"
    newer.observations[4].facts["freshness"] = "stale"
    project_report(newer, tmp_path, enqueue=True)
    assert len(messages(tmp_path)) == 2


def test_job_cannot_write_inside_the_observed_repository(tmp_path: Path) -> None:
    from orchestra.project_control.job import execute
    from orchestra.project_control.models import Config

    config = Config(
        "example",
        str(tmp_path),
        "test/example",
        "test/example",
        "forgejo",
        "https://example.invalid/health",
        "PM",
        15,
    )
    with pytest.raises(ValueError):
        execute(config, tmp_path / "runtime", collector=lambda _: report())
    assert list(tmp_path.iterdir()) == []


def test_unterminated_legacy_queue_tail_does_not_swallow_event(tmp_path: Path) -> None:
    queue = tmp_path / "scratch/ruoli/a-cto.jsonl"
    queue.parent.mkdir(parents=True)
    queue.write_text("legacy interrupted record")
    project_report(report(), tmp_path, enqueue=True)
    lines = queue.read_text().splitlines()
    assert lines[0] == "legacy interrupted record"
    assert len(lines) == 2
    assert json.loads(lines[1])["project"] == "example"


def test_job_usage_error_is_not_partial_run() -> None:
    from orchestra.project_control.job import main

    with pytest.raises(SystemExit) as error:
        main(["example"])
    assert error.value.code == 1
