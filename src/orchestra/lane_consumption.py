"""Read optional consumption metrics from a caller-owned lane capture."""

import json
import re
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from typing import BinaryIO

_WALL = re.compile(rb"wall=([0-9]{1,12})\r?\n")
_EXIT = re.compile(rb"EXIT=[0-9]{1,3}\r?\n")
_CODEX_FIELDS = ("input_tokens", "output_tokens")
_CLAUDE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


@dataclass(frozen=True)
class LaneConsumption:
    lane: str
    area: str
    provider: str
    duration_seconds: int | None
    tokens: int | None

    @property
    def duration_minutes(self) -> float | None:
        return self.duration_seconds / 60 if self.duration_seconds is not None else None


@dataclass(frozen=True)
class AreaConsumption:
    lane_count: int
    duration_lane_count: int
    token_lane_count: int
    duration_minutes: float | None
    tokens: int | None


def _duration(stderr: BinaryIO) -> int | None:
    previous = None
    seconds = None
    for line in stderr:
        if previous is not None and _EXIT.fullmatch(line):
            seconds = int(previous[1])
        previous = _WALL.fullmatch(line)
    return seconds


def _token_count(event: dict[str, object], fields: tuple[str, ...]) -> int | None:
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    total = 0
    for field in fields:
        count = usage.get(field)
        if type(count) is not int or count < 0:
            return None
        total += count
    return total


def _tokens(events: BinaryIO, provider: str) -> int | None:
    terminal = "turn.completed" if provider == "codex" else "result"
    fields = _CODEX_FIELDS if provider == "codex" else _CLAUDE_FIELDS
    last_type = None
    total = 0
    for line in events:
        event = json.loads(line)
        if not isinstance(event, dict):
            return None
        last_type = event.get("type")
        if last_type == terminal:
            count = _token_count(event, fields)
            if count is None:
                return None
            total = total + count if provider == "codex" else count
    return total if last_type == terminal else None


def observe_lane(
    lane: str,
    area: str,
    provider: str,
    stderr: BinaryIO | None,
    events: BinaryIO | None,
) -> LaneConsumption:
    """Observe one isolated capture. Absent or unreadable metrics are independent."""
    seconds = None
    tokens = None
    if stderr is not None:
        with suppress(OSError, ValueError):
            seconds = _duration(stderr)
    if events is not None and provider in {"codex", "claude"}:
        with suppress(OSError, ValueError, RecursionError):
            tokens = _tokens(events, provider)
    return LaneConsumption(lane, area, provider, seconds, tokens)


def aggregate_by_area(rows: Iterable[LaneConsumption]) -> dict[str, AreaConsumption]:
    """Sum observed values. Each row represents one lane run."""
    groups: dict[str, list[LaneConsumption]] = {}
    for row in rows:
        groups.setdefault(row.area, []).append(row)
    result = {}
    for area, group in groups.items():
        durations = [
            row.duration_seconds for row in group if row.duration_seconds is not None
        ]
        tokens = [row.tokens for row in group if row.tokens is not None]
        result[area] = AreaConsumption(
            lane_count=len(group),
            duration_lane_count=len(durations),
            token_lane_count=len(tokens),
            duration_minutes=sum(durations) / 60 if durations else None,
            tokens=sum(tokens) if tokens else None,
        )
    return result
