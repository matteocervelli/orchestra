#!/usr/bin/env python3
"""Validate a lane handoff on exit or provide it to a new task."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from worker_done import WORKERS, classify_report

SECTIONS = ("Stato", "SHA", "Prossimo passo", "Blocchi", "Da non ripetere")
SHA = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64}|N/A)")


def read_handoff(path: Path) -> str:
    """Read the fixed Markdown format without interpreting any lane content."""
    if not path.is_file():
        raise ValueError("file assente o non regolare")
    with path.open(encoding="utf-8", newline="") as handle:
        content = handle.read(65537)
    if len(content) > 65536:
        raise ValueError("file oltre 65536 caratteri")

    lines = content.strip().splitlines()
    if not lines or lines[0] != "# Handoff":
        raise ValueError("intestazione # Handoff richiesta")
    headings = [
        index for index, line in enumerate(lines[1:], 1) if line.startswith("#")
    ]
    boundaries = [*headings, len(lines)]
    if any(line.strip() for line in lines[1 : boundaries[0]]):
        raise ValueError("testo prima della sezione Stato")
    for i, section in enumerate(SECTIONS):
        start = boundaries[i]
        if start == len(lines) or lines[start] != f"## {section}":
            raise ValueError(f"sezione {section} richiesta")
        body = "\n".join(lines[start + 1 : boundaries[i + 1]]).strip()
        if not body:
            raise ValueError(f"sezione {section} vuota")
        if section == "SHA" and not SHA.fullmatch(body):
            raise ValueError("SHA integrale Git o N/A richiesto")
    if len(headings) != len(SECTIONS):
        raise ValueError("sezione oltre Da non ripetere")
    return content


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    resume = commands.add_parser("resume")
    resume.add_argument("handoff", type=Path)
    record = commands.add_parser("record-exit")
    record.add_argument("--hook", type=Path, required=True)
    record.add_argument("--root", type=Path)
    record.add_argument("--handoff", type=Path)
    record.add_argument("--worker", choices=WORKERS)
    record.add_argument("--worker-report", type=Path)
    record.add_argument("--provider-exit", type=int)
    record.add_argument("slug")
    record.add_argument("workdir", type=Path)
    record.add_argument("task", type=Path)
    args = parser.parse_args()
    closure: str | None = None

    try:
        if args.action == "resume":
            sys.stdout.write(read_handoff(args.handoff))
            return 0

        if (args.worker is None) != (args.worker_report is None):
            raise ValueError("worker e worker-report richiesti insieme")
        if args.worker is not None:
            closure, code = classify_report(args.worker, args.worker_report)
            if code == 2:
                print(f"WORKER_CLOSURE={closure}", file=sys.stderr)
                return 2
            if closure == "completed" and args.provider_exit != 0:
                print(f"WORKER_CLOSURE={closure}", file=sys.stderr)
                print(
                    "Handoff: worker completato con provider fallito", file=sys.stderr
                )
                return 2
        if args.handoff is not None:
            read_handoff(args.handoff)
    except (OSError, UnicodeError):
        if closure is not None:
            print(f"WORKER_CLOSURE={closure}", file=sys.stderr)
        print("Handoff: file illeggibile", file=sys.stderr)
        return 2
    except ValueError as exc:
        if closure is not None:
            print(f"WORKER_CLOSURE={closure}", file=sys.stderr)
        print(f"Handoff: {exc}", file=sys.stderr)
        return 2

    command = [sys.executable, str(args.hook)]
    if args.root is not None:
        command.extend(("--root", str(args.root)))
    command.extend(("record-exit", "--", args.slug, str(args.workdir), str(args.task)))
    try:
        result = subprocess.run(command, check=False).returncode
    except OSError:
        print("Cleanup hook non avviabile", file=sys.stderr)
        return 2
    if closure is not None:
        print(f"WORKER_CLOSURE={closure}", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
