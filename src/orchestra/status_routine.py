"""Read current lane lifecycle metadata for an existing role status routine."""

import argparse
import importlib
import json
import os
import re
import stat
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict, cast

_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_EXIT = re.compile(rb"^wall=\d+\r?\nEXIT=(-?\d{1,3})\r?\n", re.MULTILINE)
_RECEIPT_TAIL = 64 * 1024


class LaneState(TypedDict):
    state: str
    exit_code: int | None
    finished_ns: int | None


class Status(TypedDict):
    current: dict[str, LaneState]
    changed: dict[str, LaneState]
    post: bool


def registered_lanes(root: Path, role: str) -> set[str]:
    if not _SLUG.fullmatch(role):
        raise ValueError("Invalid role name")
    path = root / "scratch" / "ruoli" / "lanes" / f"{role}.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(registry, list):
        raise ValueError("Lane registry must be a list")
    candidates = (
        item.get("slug") if isinstance(item, dict) else item for item in registry
    )
    return {
        item for item in candidates if isinstance(item, str) and _SLUG.fullmatch(item)
    }


def read_exit(path: Path) -> tuple[int, int] | None:
    """Use only the last complete EXIT marker of a regular receipt file."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            return None
        stream.seek(max(0, before.st_size - _RECEIPT_TAIL))
        matches = list(_EXIT.finditer(stream.read(_RECEIPT_TAIL)))
        after = os.fstat(stream.fileno())
        if matches and (before.st_mtime_ns, before.st_size) == (
            after.st_mtime_ns,
            after.st_size,
        ):
            return int(matches[-1][1]), after.st_mtime_ns
    return None


def observe_lane(path: Path, live: str) -> LaneState:
    trailer = None if live == "running" else read_exit(path.with_suffix(".err"))
    if trailer is None:
        return LaneState(state=live, exit_code=None, finished_ns=None)
    code, finished_ns = trailer
    return LaneState(
        state="done" if code == 0 else "failed", exit_code=code, finished_ns=finished_ns
    )


def changed_since(lane: LaneState, previous: LaneState | None, not_before: int) -> bool:
    if previous is not None:
        return lane != previous
    if lane["state"] == "running":
        return True
    finished_ns = lane["finished_ns"]
    return finished_ns is not None and finished_ns >= not_before * 1_000_000_000


def status(
    root: Path,
    role: str,
    previous: dict[str, LaneState],
    liveness: Callable[[Path, str], str],
    *,
    not_before: int,
    heartbeat: bool = False,
) -> Status:
    slugs = registered_lanes(root, role)
    slugs.update(
        slug
        for slug, lane in previous.items()
        if lane["state"] == "running" and _SLUG.fullmatch(slug)
    )
    current: dict[str, LaneState] = {}
    changed: dict[str, LaneState] = {}
    for slug in sorted(slugs):
        path = root / "logs" / slug
        live = liveness(path.with_suffix(".pid"), slug)
        lane = observe_lane(path, live)
        current[slug] = lane
        if changed_since(lane, previous.get(slug), not_before):
            changed[slug] = lane
    return Status(current=current, changed=changed, post=heartbeat or bool(changed))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument("--role", required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--since", type=int, default=int(time.time()) - 900)
    parser.add_argument("--heartbeat", action="store_true")
    args = parser.parse_args()
    previous = json.loads(args.previous.read_text()) if args.previous else {}
    sys.path.insert(0, str(args.runtime_root / "bin"))
    module = importlib.import_module("wi_liveness")
    probe = cast(Callable[[Path, str], str], module.ChildLiveness().state)
    result = status(
        args.runtime_root,
        args.role,
        previous,
        probe,
        not_before=args.since,
        heartbeat=args.heartbeat,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
