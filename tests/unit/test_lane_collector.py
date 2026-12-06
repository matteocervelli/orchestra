import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from orchestra.collect import measure

ROOT = Path(__file__).resolve().parents[2]


def test_producer_to_report(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir(mode=0o700)
    captures = logs / ".h6-captures"
    inbox = tmp_path / "inbox"
    output = tmp_path / "report.json"
    producer = [sys.executable, "-B", str(ROOT / "scripts/lane_manifest.py")]

    for provider, payload, seconds in (
        (
            "codex",
            '{"type":"turn.completed","usage":{"input_tokens":8,"output_tokens":2}}',
            "60",
        ),
        ("pi", "synthetic human text", "0"),
        ("claude", '{"type":"result"}', "3"),
    ):
        result = subprocess.run(
            [
                *producer,
                "begin",
                str(logs),
                str(logs / "shared.jsonl"),
                "infra",
                provider,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        key, device, inode = result.stdout.split()
        stdout = captures / key / "stdout.jsonl"
        stdout.write_text(payload + "\n")
        subprocess.run(
            [
                *producer,
                "finish",
                str(logs),
                str(inbox),
                key,
                "infra",
                provider,
                device,
                inode,
                seconds,
                "0",
            ],
            check=True,
        )
        if provider == "claude":
            stdout.write_text("changed after finalization\n")

    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "orchestra.collect",
            "--inbox",
            str(inbox),
            "--captures",
            str(captures),
            "--output",
            str(output),
        ],
        check=True,
    )
    report = json.loads(output.read_text())
    assert report["rejected_manifests"] == 1
    assert report["areas"] == {
        "infra": {
            "duration_lane_count": 2,
            "duration_minutes": 1.0,
            "lane_count": 2,
            "token_lane_count": 1,
            "tokens": 10,
        }
    }
    assert "synthetic human text" not in output.read_text()
    assert output.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("schema", True),
        ("run_key", "different-run"),
        ("area", "../other-area"),
        ("provider", "unknown"),
        ("duration_seconds", -1),
        ("exit_code", 256),
        ("capture", []),
    ],
)
def test_measure_returns_none_for_invalid_manifest(
    tmp_path: Path, field: str, invalid_value: object
) -> None:
    key = "a" * 32
    record = {
        "schema": 1,
        "run_key": key,
        "area": "infra",
        "provider": "codex",
        "duration_seconds": 60,
        "exit_code": 0,
        "capture": None,
    }
    manifest = tmp_path / f"{key}.json"
    manifest.write_text(json.dumps({**record, field: invalid_value}))

    assert measure(manifest, tmp_path / "captures") is None


@pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="systemd-analyze unavailable"
)
def test_systemd_units_verify(tmp_path: Path) -> None:
    source = ROOT / "deploy/systemd"
    service = tmp_path / "orchestra-h6.service"
    timer = tmp_path / "orchestra-h6.timer"
    template = (source / "orchestra-h6.service.in").read_text()
    service.write_text(
        template.replace("@H6_CAPTURE_ROOT@", str(tmp_path / "captures"))
    )
    shutil.copyfile(source / timer.name, timer)
    result = subprocess.run(
        ["systemd-analyze", "verify", "--man=no", str(service), str(timer)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
