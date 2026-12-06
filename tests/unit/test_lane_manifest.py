import importlib.util
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "lane_manifest.py"
spec = importlib.util.spec_from_file_location("lane_manifest", SCRIPT)
producer = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = producer
spec.loader.exec_module(producer)


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path, Path]:
    logs = tmp_path / "logs"
    logs.mkdir()
    return logs, tmp_path / "inbox", logs / "shared-slug.jsonl"


def test_unique_captures_survive_reuse_of_slug(roots: tuple[Path, Path, Path]) -> None:
    logs, inbox, alias = roots
    first = producer.begin(logs, alias, "orchestra", "codex")
    first.stdout.write_text("first run\n")
    second = producer.begin(logs, alias, "orchestra", "claude")
    second.stdout.write_text("second run\n")
    assert re.fullmatch(r"[0-9a-f]{32}", first.key)
    assert first.key != second.key
    assert alias.read_text() == "second run\n"
    assert first.stdout.read_text() == "first run\n"

    receipt = producer.finish(inbox, first, 9, 17)
    assert receipt == inbox / f"{first.key}.json"
    record = json.loads(receipt.read_text())
    assert record["run_key"] == first.key
    assert record["area"] == "orchestra"
    assert record["provider"] == "codex"
    assert record["duration_seconds"] == 9
    assert record["exit_code"] == 17
    metadata = first.stdout.stat()
    assert record["capture"]["identity"] == [
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    ]
    assert "first run" not in receipt.read_text()
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert producer.finish(inbox, first, 9, 17) == receipt
    with pytest.raises(FileExistsError):
        producer.finish(inbox, first, 10, 0)
    assert json.loads(receipt.read_text()) == record


def test_replaced_capture_is_omitted_but_exit_preserved(
    roots: tuple[Path, Path, Path],
) -> None:
    logs, inbox, alias = roots
    run = producer.begin(logs, alias, "infra", "codex")
    replacement = run.stdout.with_name("replacement.jsonl")
    replacement.write_text("other capture")
    os.replace(replacement, run.stdout)
    record = json.loads(producer.finish(inbox, run, 0, 0).read_text())
    assert record["capture"] is None
    assert record["duration_seconds"] == 0 and record["exit_code"] == 0


def test_pi_has_no_attested_event_capture(roots: tuple[Path, Path, Path]) -> None:
    logs, inbox, alias = roots
    run = producer.begin(logs, alias, "infra", "pi")
    run.stdout.write_text("synthetic text")
    record = json.loads(producer.finish(inbox, run, 11, 0).read_text())
    assert record["capture"] is None
    assert "synthetic text" not in json.dumps(record)


def test_invalid_area_and_run_key_are_rejected(roots: tuple[Path, Path, Path]) -> None:
    logs, inbox, alias = roots
    with pytest.raises(ValueError):
        producer.begin(logs, alias, "../unknown", "codex")
    with pytest.raises(ValueError):
        run = producer.begin(logs, alias, "infra", "codex")
        producer.finish(inbox, replace(run, key="../unknown"), 1, 0)
    assert not inbox.exists()
