"""Collect lane and CTO-queue metadata without reading task or log corpus."""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from orchestra.open_work import (
    InputError,
    LaneWork,
    Liveness,
    QueueResult,
    QueueWork,
    SourceError,
)

_SLUG: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_EXIT: Final = re.compile(rb"EXIT=(\d{1,3})\n")
_GO_REQUEST: Final = re.compile(
    r"(?:richiest[ae]?[-_ ]?go|go[-_ ]?request(?:ed)?|request[-_ ]?go|"
    r"go[-_ ]?pending|pending[-_ ]?go|go[-_ ]?richiest[oa])",
    re.IGNORECASE,
)
_FOLLOW_UP: Final = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"approv(?:al|e|ed|ing|ato|ata|ati|ate|azione)?|"
    r"ack(?:nowledg(?:e|ed|ement))?|"
    r"ricevut(?:o|a|i|e)?|negat(?:o|a|i|e)?|"
    r"reject(?:ed|ion)?|decision(?:e|i)?|rispost(?:a|e)?|"
    r"follow[-_ ]?up|sblocc(?:o|a|ato|ata|ati|ate)?|procedi|"
    r"concess(?:o|a|i|e|ione)?"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_MAX_EXIT_BYTES: Final = 9
_MAX_REGISTRY_BYTES: Final = 1024 * 1024
_MAX_QUEUE_BYTES: Final = 32 * 1024 * 1024
_IDENTITY_KEYS: Final = ("event_id", "request_id", "correlation_id", "ts")
_REFERENCE_KEYS: Final = (
    "related_event_ids",
    "reply_to",
    "reply_to_ts",
    "hold_id",
    "parent_event_id",
    "corrects_event_id",
    "request_id",
    "correlation_id",
)
_SUBJECT_KEYS: Final = ("lane_slug", "slug", "task_id")
_SAFE_METADATA: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}")


def _regular_metadata(path: Path) -> os.stat_result | None:
    try:
        metadata = path.lstat()
    except OSError:
        return None
    return metadata if stat.S_ISREG(metadata.st_mode) else None


def _read_registry(path: Path) -> object:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, encoding="utf-8") as stream:
            metadata = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > _MAX_REGISTRY_BYTES
            ):
                return None
            return json.loads(stream.read(_MAX_REGISTRY_BYTES + 1))
    except (OSError, UnicodeError, ValueError):
        return None


def _read_exit(path: Path) -> int | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_EXIT_BYTES:
                return None
            match = _EXIT.fullmatch(stream.read(_MAX_EXIT_BYTES + 1))
    except OSError:
        return None
    return int(match[1]) if match is not None and int(match[1]) <= 255 else None


def collect_lanes(
    root: Path, liveness: Liveness
) -> tuple[list[LaneWork], list[SourceError]]:
    directory = root / "scratch/ruoli/lanes"
    found: list[LaneWork] = []
    errors: list[SourceError] = []
    for registry in sorted(directory.glob("*.json")):
        rows, error = _lane_registry(registry)
        if error is not None:
            errors.append(error)
            continue
        role = registry.stem
        for slug in _lane_slugs(rows):
            _collect_lane(root, role, slug, liveness, found, errors)
    return sorted(found, key=lambda item: (item.state, item.role, item.slug)), errors


def _lane_registry(registry: Path) -> tuple[list[object] | None, SourceError | None]:
    role = registry.stem
    if not _SLUG.fullmatch(role) or len(role) > 160:
        return None, SourceError("lane-registry", "invalid-registry", 65)
    rows = _read_registry(registry)
    if not isinstance(rows, list):
        return None, SourceError("lane-registry", role, 65)
    return rows, None


def _lane_slugs(rows: list[object] | None) -> list[str]:
    if rows is None:
        return []
    return sorted(
        {
            value
            for row in rows
            if isinstance(
                (value := row.get("slug") if isinstance(row, dict) else row), str
            )
            and _SLUG.fullmatch(value)
        }
    )


def _collect_lane(
    root: Path,
    role: str,
    slug: str,
    liveness: Liveness,
    found: list[LaneWork],
    errors: list[SourceError],
) -> None:
    try:
        state = liveness(root / "logs" / f"{slug}.pid", slug)
    except (OSError, ValueError, RuntimeError):
        errors.append(SourceError("lane-liveness", slug, 1))
        return
    if state == "running":
        found.append(LaneWork(role, slug, "running"))
    elif state == "interrupted" and _read_exit(root / "logs" / f"{slug}.exit") is None:
        found.append(LaneWork(role, slug, "no_outcome"))
    elif state not in {"interrupted", "unknown"}:
        errors.append(SourceError("lane-liveness", slug, 65))


def _timestamp(value: object) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d+(?:\.\d+)?", value):
            return datetime.fromtimestamp(float(value), UTC)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (
            parsed.replace(tzinfo=UTC)
            if parsed.tzinfo is None
            else parsed.astimezone(UTC)
        )
    except (OverflowError, OSError, ValueError):
        return None


def _strings(row: dict[str, object], keys: Sequence[str]) -> set[str]:
    found: set[str] = set()
    for key in keys:
        value = row.get(key)
        values = value if isinstance(value, list) else [value]
        found.update(
            str(item) for item in values if isinstance(item, (str, int, float))
        )
    return found


def _searchable(row: dict[str, object]) -> str:
    return " ".join(
        value
        for key in (
            "tipo",
            "type",
            "kind",
            "status",
            "stato",
            "action",
            "testo",
            "text",
        )
        if isinstance((value := row.get(key)), str)
    )


def _is_hold(row: dict[str, object]) -> bool:
    return (
        re.search(r"(?<![A-Za-z0-9])HOLD(?![A-Za-z0-9])", _searchable(row), re.I)
        is not None
    )


def _is_go_request(row: dict[str, object]) -> bool:
    return _GO_REQUEST.search(_searchable(row)) is not None


def _followed_flags(rows: list[dict[str, object]]) -> list[bool]:
    """Index later direct replies and subject outcomes in one reverse pass."""
    direct_references: set[str] = set()
    outcome_subjects: set[str] = set()
    followed = [False] * len(rows)
    for index in range(len(rows) - 1, -1, -1):
        row = rows[index]
        followed[index] = bool(
            _strings(row, _IDENTITY_KEYS) & direct_references
            or _strings(row, _SUBJECT_KEYS) & outcome_subjects
        )
        outcome = _FOLLOW_UP.search(_searchable(row)) is not None
        if row.get("da") == "cto" or outcome:
            direct_references.update(_strings(row, _REFERENCE_KEYS))
        if outcome and not _is_hold(row):
            outcome_subjects.update(_strings(row, _SUBJECT_KEYS))
    return followed


def _queue_item(row: dict[str, object], kind: str, line: int) -> QueueWork:
    def safe(value: object) -> str | None:
        candidate = str(value) if isinstance(value, (str, int, float)) else ""
        if (
            _SAFE_METADATA.fullmatch(candidate)
            and ".." not in candidate
            and not candidate.startswith("/")
        ):
            return candidate
        return None

    identifier = next(
        (
            candidate
            for key in _IDENTITY_KEYS
            if (candidate := safe(row.get(key))) is not None
        ),
        f"line-{line}",
    )
    created = _timestamp(row.get("ts") or row.get("at") or row.get("created_at"))
    subject = next(
        (
            candidate
            for key in ("repo", "repository", *_SUBJECT_KEYS)
            if (candidate := safe(row.get(key))) is not None
        ),
        None,
    )
    source = safe(row.get("da")) or "unknown"
    return QueueWork(
        kind,
        identifier,
        source,
        created.isoformat() if created else "unknown",
        subject,
    )


def _pending_go_files(root: Path) -> list[QueueWork]:
    scratch = root / "scratch"
    found: list[QueueWork] = []
    for path in sorted(scratch.glob("*go-20*.md")):
        metadata = _regular_metadata(path)
        if metadata is None or not _SAFE_METADATA.fullmatch(path.name):
            continue
        created = datetime.fromtimestamp(metadata.st_mtime, UTC)
        prefix = path.name.split("-go-", 1)[0]
        ack = _regular_metadata(scratch / "acks" / f"{path.stem}.json")
        if ack is not None and ack.st_mtime >= metadata.st_mtime:
            continue
        if any(
            _SAFE_METADATA.fullmatch(candidate.name)
            and (candidate_metadata := _regular_metadata(candidate)) is not None
            and candidate_metadata.st_mtime >= metadata.st_mtime
            for candidate in scratch.glob(f"{prefix}-central-*.md")
        ):
            continue
        found.append(QueueWork("go", path.name, "scratch", created.isoformat()))
    return found


def collect_queue(root: Path, *, now: datetime | None = None) -> QueueResult:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    rows, malformed = _queue_rows(root)
    pending = _pending_go_files(root)
    holds = _queue_items(rows, current, pending)
    return QueueResult(
        sorted(pending, key=lambda item: (item.created_at, item.identifier)),
        sorted(holds, key=lambda item: (item.created_at, item.identifier)),
        malformed,
    )


def _queue_rows(root: Path) -> tuple[list[dict[str, object]], int]:
    path = root / "scratch/ruoli/a-cto.jsonl"
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        lines: list[str] = []
    except OSError as error:
        raise InputError("CTO queue is unreadable") from error
    else:
        try:
            with os.fdopen(descriptor, encoding="utf-8") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_QUEUE_BYTES:
                    raise InputError("CTO queue exceeds the metadata collector bound")
                lines = stream.read(_MAX_QUEUE_BYTES + 1).splitlines()
        except UnicodeError as error:
            raise InputError("CTO queue is not UTF-8") from error
    parsed, malformed = _parse_queue_lines(lines)
    return parsed, malformed


def _parse_queue_lines(lines: list[str]) -> tuple[list[dict[str, object]], int]:
    parsed: list[dict[str, object]] = []
    malformed = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            value: object = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if not isinstance(value, dict):
            malformed += 1
            continue
        parsed.append(value)
    return parsed, malformed


def _queue_items(
    rows: list[dict[str, object]], current: datetime, pending: list[QueueWork]
) -> list[QueueWork]:
    holds: list[QueueWork] = []
    followed = _followed_flags(rows)
    for index, row in enumerate(rows):
        if _is_go_request(row) and not followed[index]:
            pending.append(_queue_item(row, "go", index + 1))
        created = _timestamp(row.get("ts") or row.get("at") or row.get("created_at"))
        if (
            _is_hold(row)
            and created is not None
            and current - created > timedelta(hours=2)
            and not followed[index]
        ):
            holds.append(_queue_item(row, "hold", index + 1))
    return holds
