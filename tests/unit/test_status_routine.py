import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from orchestra.status_routine import status


def runtime(tmp_path: Path, slugs: list[str]) -> Path:
    roles = tmp_path / "scratch/ruoli/lanes"
    roles.mkdir(parents=True)
    (roles / "pm-ratio.json").write_text(json.dumps(slugs))
    logs = tmp_path / "logs"
    logs.mkdir()
    return logs


def test_finished_lane_changes_status_even_if_registry_stays_the_same(
    tmp_path: Path,
) -> None:
    logs = runtime(tmp_path, ["credit"])
    (logs / "credit.err").write_text("work in progress\n")
    first = status(tmp_path, "pm-ratio", {}, lambda *_: "running", not_before=0)
    assert first["changed"]["credit"]["state"] == "running"

    (logs / "credit.err").write_text("synthetic private data\nwall=61\nEXIT=2\n")
    (logs / "credit.exit").write_text("EXIT=0\n")
    finished = status(
        tmp_path, "pm-ratio", first["current"], lambda *_: "interrupted", not_before=0
    )
    assert finished["changed"]["credit"]["state"] == "done"
    assert finished["post"]
    assert "synthetic private data" not in json.dumps(finished)


def test_heartbeat_policy_and_failed_lane(tmp_path: Path) -> None:
    logs = runtime(tmp_path, ["credit"])
    (logs / "credit.exit").write_text("EXIT=2\n")
    first = status(tmp_path, "pm-ratio", {}, lambda *_: "interrupted", not_before=0)
    assert first["changed"]["credit"]["state"] == "failed"
    for heartbeat in (True, False):
        next_tick = status(
            tmp_path,
            "pm-ratio",
            first["current"],
            lambda *_: "interrupted",
            not_before=0,
            heartbeat=heartbeat,
        )
        assert next_tick["changed"] == {}
        assert next_tick["post"] is heartbeat


def test_exit_from_a_previous_run_does_not_override_a_live_lane(tmp_path: Path) -> None:
    logs = runtime(tmp_path, ["credit"])
    (logs / "credit.exit").write_text("EXIT=0\n")
    snapshot = status(tmp_path, "pm-ratio", {}, lambda *_: "running", not_before=0)
    assert snapshot["current"]["credit"]["state"] == "running"


def test_removed_live_lane_is_reconciled_once_from_its_exit_receipt(
    tmp_path: Path,
) -> None:
    logs = runtime(tmp_path, ["credit"])
    first = status(tmp_path, "pm-ratio", {}, lambda *_: "running", not_before=0)
    (tmp_path / "scratch/ruoli/lanes/pm-ratio.json").write_text("[]")
    (logs / "credit.exit").write_text("EXIT=0\n")
    finished = status(
        tmp_path, "pm-ratio", first["current"], lambda *_: "interrupted", not_before=0
    )
    assert finished["changed"]["credit"]["state"] == "done"
    next_tick = status(
        tmp_path,
        "pm-ratio",
        finished["current"],
        lambda *_: "interrupted",
        not_before=0,
    )
    assert not next_tick["post"]


def test_cli_uses_live_metadata_and_skips_stale_history(tmp_path: Path) -> None:
    logs = runtime(tmp_path, ["credit", "old", "unknown"])
    (logs / "credit.exit").write_text("EXIT=0\n")
    old = logs / "old.exit"
    old.write_text("EXIT=0\n")
    os.utime(old, (10, 10))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/wi_liveness.py").write_text(
        "class ChildLiveness:\n"
        "    def state(self, path, slug):\n"
        '        return "interrupted"\n'
    )
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "orchestra.status_routine",
            "--runtime-root",
            str(tmp_path),
            "--role",
            "pm-ratio",
            "--since",
            "100",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    assert set(payload["changed"]) == {"credit"}
    assert payload["post"]


@pytest.mark.parametrize("role_registry", [None, "{", "{}"])
def test_registry_unavailable_preserves_previously_running_lane(
    tmp_path: Path, role_registry: str | None
) -> None:
    logs = runtime(tmp_path, ["credit"])
    first = status(tmp_path, "pm-ratio", {}, lambda *_: "running", not_before=0)
    registry = tmp_path / "scratch/ruoli/lanes/pm-ratio.json"
    if role_registry is None:
        registry.unlink()
    else:
        registry.write_text(role_registry)
    (logs / "credit.exit").write_text("EXIT=0\n")
    previous = first["current"]
    for _ in range(2):
        snapshot = status(
            tmp_path, "pm-ratio", previous, lambda *_: "unknown", not_before=0
        )
        assert snapshot["current"]["credit"] == {
            "state": "unknown",
            "exit_code": None,
            "finished_ns": None,
        }
        previous = snapshot["current"]
    finished = status(
        tmp_path, "pm-ratio", previous, lambda *_: "interrupted", not_before=0
    )
    assert finished["changed"]["credit"]["state"] == "done"


def test_only_dedicated_regular_exit_receipts_are_read(tmp_path: Path) -> None:
    logs = runtime(tmp_path, ["credit"])
    (logs / "credit.err").write_text("wall=10\nEXIT=0\n")
    (logs / "credit.exit").symlink_to(logs / "credit.err")
    snapshot = status(tmp_path, "pm-ratio", {}, lambda *_: "interrupted", not_before=0)
    assert snapshot["current"]["credit"]["state"] == "interrupted"
