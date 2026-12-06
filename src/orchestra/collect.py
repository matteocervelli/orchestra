"""Read finalized H6 manifests and atomically write an aggregate report."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import stat
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from orchestra.lane_consumption import (
    LaneConsumption,
    aggregate_by_area,
    observe_lane,
)

KEY = re.compile(r"[a-f0-9]{32}")
AREA = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
PROVIDERS = {"claude", "codex", "pi"}


def identity(metadata: os.stat_result) -> list[int]:
    return [
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    ]


def private(path: Path) -> None:
    metadata = path.lstat()
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise ValueError("state directory is not private")


def read_record(path: Path) -> object:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 16384:
            raise ValueError("invalid manifest file")
        return json.load(stream)


def manifest_area_and_provider(record: dict[str, object], key: str) -> tuple[str, str]:
    area, provider = record.get("area"), record.get("provider")
    if (
        type(record.get("schema")) is not int
        or record["schema"] != 1
        or record.get("run_key") != key
        or not isinstance(area, str)
        or AREA.fullmatch(area) is None
        or not isinstance(provider, str)
        or provider not in PROVIDERS
    ):
        raise ValueError("invalid manifest metadata")
    return area, provider


def exit_receipt(record: dict[str, object]) -> io.BytesIO:
    seconds, code = record.get("duration_seconds"), record.get("exit_code")
    if type(seconds) is not int or seconds < 0:
        raise ValueError("invalid duration")
    if type(code) is not int or not 0 <= code <= 255:
        raise ValueError("invalid exit code")
    return io.BytesIO(f"wall={seconds}\nEXIT={code}\n".encode())


def capture_identity(capture: object, stdout: Path) -> list[int]:
    if not isinstance(capture, dict):
        raise ValueError("invalid capture metadata")
    if capture.get("path") != str(stdout) or stdout.parent.is_symlink():
        raise ValueError("invalid capture path")
    expected = capture.get("identity")
    if (
        not isinstance(expected, list)
        or len(expected) != 5
        or any(type(value) is not int for value in expected)
    ):
        raise ValueError("invalid capture identity")
    return expected


def measure(path: Path, captures: Path) -> LaneConsumption | None:
    try:
        record = read_record(path)
        if not isinstance(record, dict):
            return None
        area, provider = manifest_area_and_provider(record, path.stem)
        args = (path.stem, area, provider, exit_receipt(record))
        capture = record.get("capture")
        if provider == "pi" or capture is None:
            return observe_lane(*args, None)
        stdout = captures / path.stem / "stdout.jsonl"
        expected = capture_identity(capture, stdout)
    except ValueError:
        return None
    try:
        descriptor = os.open(stdout, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return observe_lane(*args, None)
    with os.fdopen(descriptor, "rb") as events:
        metadata = os.fstat(events.fileno())
        if not stat.S_ISREG(metadata.st_mode) or identity(metadata) != expected:
            return None
        row = observe_lane(*args, events)
        if identity(os.fstat(events.fileno())) != expected:
            return None
        return row


def collect(inbox: Path, captures: Path, output: Path) -> None:
    private(inbox)
    private(output.parent)
    if captures.exists() or captures.is_symlink():
        private(captures)
    rows = []
    rejected = 0
    for path in sorted(inbox.glob("*.json")):
        if KEY.fullmatch(path.stem) is None:
            continue
        try:
            row = measure(path, captures)
        except (OSError, ValueError, RecursionError):
            row = None
        if row is None:
            rejected += 1
        else:
            rows.append(row)
    result = {
        "schema": 1,
        "observed_at": datetime.now(UTC).isoformat(),
        "rejected_manifests": rejected,
        "areas": {
            area: asdict(value) for area, value in aggregate_by_area(rows).items()
        },
    }
    descriptor, name = tempfile.mkstemp(prefix=".h6-report-", dir=output.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(result, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", required=True, type=Path)
    parser.add_argument("--captures", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        collect(args.inbox, args.captures, args.output)
    except (OSError, ValueError):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
