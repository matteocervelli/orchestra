#!/usr/bin/env python3
"""Bind a launched provider to an isolated stdout capture and publish exit metadata."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

_PROVIDERS = {"claude", "codex", "pi"}
_AREA = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_KEY = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True)
class Run:
    key: str
    stdout: Path
    area: str
    provider: str
    device: int
    inode: int


def _private_directory(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=True, parents=True)
    metadata = path.lstat()
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise ValueError("the manifest directory must be private")


def begin(logs: Path, alias: Path, area: str, provider: str) -> Run:
    """Create one capture for this launch, retaining the usual live log alias."""
    logs = logs.resolve(strict=True)
    if (
        _AREA.fullmatch(area) is None
        or provider not in _PROVIDERS
        or alias.parent.resolve() != logs
        or alias.suffix != ".jsonl"
    ):
        raise ValueError("invalid dispatch metadata")
    capture_store = logs / ".h6-captures"
    _private_directory(capture_store)

    key = uuid.uuid4().hex
    directory = capture_store / key
    directory.mkdir(mode=0o700)
    stdout = directory / "stdout.jsonl"
    with os.fdopen(
        os.open(stdout, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
    ) as stream:
        metadata = os.fstat(stream.fileno())
    staged_alias = logs / f".h6-alias-{key}"
    staged_alias.symlink_to(stdout)
    try:
        staged_alias.replace(alias)
    finally:
        staged_alias.unlink(missing_ok=True)
    return Run(key, stdout, area, provider, metadata.st_dev, metadata.st_ino)


def _capture(run: Run) -> dict[str, object] | None:
    try:
        metadata = run.stdout.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(metadata.st_mode) or (metadata.st_dev, metadata.st_ino) != (
        run.device,
        run.inode,
    ):
        return None
    return {
        "path": str(run.stdout),
        "identity": [
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_size,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
        ],
    }


def _publish(inbox: Path, key: str, payload: str) -> Path:
    _private_directory(inbox)
    target = inbox / f"{key}.json"
    descriptor, name = tempfile.mkstemp(prefix=".manifest-", dir=inbox)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if target.is_symlink() or target.read_text(encoding="utf-8") != payload:
                raise
    finally:
        temporary.unlink()
    return target


def finish(inbox: Path, run: Run, seconds: int, exit_code: int) -> Path:
    """Publish once per run after its launcher records the exit."""
    if (
        _KEY.fullmatch(run.key) is None
        or _AREA.fullmatch(run.area) is None
        or run.provider not in _PROVIDERS
        or seconds < 0
        or not 0 <= exit_code <= 255
    ):
        raise ValueError("invalid dispatch or exit metadata")
    directory = run.stdout.parent
    if directory.is_symlink() or directory.parent.is_symlink():
        raise ValueError("invalid capture directory")
    payload = json.dumps(
        {
            "schema": 1,
            "run_key": run.key,
            "area": run.area,
            "provider": run.provider,
            "duration_seconds": seconds,
            "exit_code": exit_code,
            "capture": _capture(run) if run.provider != "pi" else None,
        },
        sort_keys=True,
    )
    return _publish(inbox, run.key, payload + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    launch = actions.add_parser("begin")
    launch.add_argument("logs", type=Path)
    launch.add_argument("alias", type=Path)
    launch.add_argument("area")
    launch.add_argument("provider")
    record = actions.add_parser("finish")
    record.add_argument("logs", type=Path)
    record.add_argument("inbox", type=Path)
    record.add_argument("key")
    record.add_argument("area")
    record.add_argument("provider")
    record.add_argument("device", type=int)
    record.add_argument("inode", type=int)
    record.add_argument("seconds", type=int)
    record.add_argument("exit_code", type=int)
    args = parser.parse_args()
    try:
        if args.action == "begin":
            run = begin(args.logs, args.alias, args.area, args.provider)
            print(run.key, run.device, run.inode)
        else:
            stdout = (
                args.logs.resolve(strict=True)
                / ".h6-captures"
                / args.key
                / "stdout.jsonl"
            )
            run = Run(
                args.key, stdout, args.area, args.provider, args.device, args.inode
            )
            finish(args.inbox, run, args.seconds, args.exit_code)
    except (OSError, ValueError):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
