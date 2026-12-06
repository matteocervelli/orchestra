#!/usr/bin/env python3
"""Check an explicit worker report without running its verification command."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

WORKERS = ("impl", "review", "release", "health", "stato")


def classify_report(worker: str, report_path: Path) -> tuple[str, int]:
    """Classify one report without executing its claimed verification."""
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = None

    if isinstance(report, dict) and report.get("worker") == worker:
        status = report.get("status")
        if status == "completed" and has_text(
            report, "verification", "result", "evidence"
        ):
            return "completed", 0
        if status == "blocked" and has_text(report, "reason", "next_step"):
            return "blocked", 1
    return "invalid", 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worker", choices=WORKERS)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    status, code = classify_report(args.worker, args.report)
    print(status)
    return code


def has_text(report: dict[str, object], *fields: str) -> bool:
    values = (report.get(field) for field in fields)
    return all(isinstance(value, str) and value.strip() for value in values)


if __name__ == "__main__":
    raise SystemExit(main())
