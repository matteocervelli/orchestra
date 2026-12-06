from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).resolve().parents[2] / "scripts" / "worker_done.py"


@pytest.mark.parametrize(
    ("payload", "expected_code", "expected_status"),
    [
        (None, 2, "invalid"),
        ("{", 2, "invalid"),
        ('{"worker":"impl","status":"completed"}', 2, "invalid"),
        (
            '{"worker":"impl","status":"blocked","reason":"approval unavailable",'
            '"next_step":"obtain approval"}',
            1,
            "blocked",
        ),
        ('{"worker":"impl","status":"blocked","reason":"waiting"}', 2, "invalid"),
        (
            '{"worker":"review","status":"completed","verification":"git diff",'
            '"result":"clean","evidence":"fixture"}',
            2,
            "invalid",
        ),
    ],
)
def test_worker_done_classifies_reports(
    tmp_path: Path, payload: str | None, expected_code: int, expected_status: str
) -> None:
    report = tmp_path / "report.json"
    if payload is not None:
        report.write_text(payload, encoding="utf-8")
    assert check_report("impl", report) == (expected_code, expected_status)


@pytest.mark.parametrize("worker", ["impl", "review", "release", "health", "stato"])
def test_worker_done_accepts_attestation(tmp_path: Path, worker: str) -> None:
    report = tmp_path / "report.json"
    report.write_text(
        json.dumps(
            {
                "worker": worker,
                "status": "completed",
                "verification": "fixture verification",
                "result": "expected output",
                "evidence": "fixture reference",
            }
        ),
        encoding="utf-8",
    )
    assert check_report(worker, report) == (0, "completed")


def check_report(worker: str, report: Path) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, str(CHECK), worker, str(report)],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout.strip()
