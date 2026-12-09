"""Validate new role events and read historic JSONL records."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

_TEXT_FIELDS = ("da", "a", "tipo", "testo")
_PRIORITIES = frozenset({"P0", "P1", "P2", "P3"})
_SLUG = re.compile(r"[A-Za-z0-9_-]+")
_INVALID_URL_CHAR = re.compile(r"[\s\x00-\x1f\x7f\\]")
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


class RoleEventError(ValueError):
    """The input is invalid JSONL or violates the versioned envelope."""


@dataclass(frozen=True)
class RoleEvent:
    """Common fields with the original JSON object for event-specific data."""

    da: str | None
    a: str
    tipo: str | None
    slug: str | None
    testo: str | None
    link: str | None
    priorita: str | None
    scadenza: str | None
    raw: dict[str, object]


def _first_text(row: dict[str, object], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _is_timestamp(value: object) -> bool:
    if not isinstance(value, str) or _TIMESTAMP.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_http_url(value: object) -> bool:
    if not isinstance(value, str) or _INVALID_URL_CHAR.search(value):
        return False
    try:
        url = urlsplit(value)
        port = url.port
        return (
            url.scheme in {"http", "https"}
            and bool(url.hostname)
            and (port is None or port > 0)
        )
    except ValueError:
        return False


def _is_slug(value: object) -> bool:
    return isinstance(value, str) and _SLUG.fullmatch(value) is not None


def _is_priority(value: object) -> bool:
    return isinstance(value, str) and value in _PRIORITIES


_NULLABLE_FIELDS = {
    "slug": (_is_slug, "a string of ASCII letters, digits, _ or -"),
    "link": (_is_http_url, "an absolute HTTP(S) URL"),
    "priorità": (_is_priority, "P0, P1, P2, P3"),
    "scadenza": (_is_timestamp, "an ISO 8601 timestamp with timezone"),
}
_REQUIRED = frozenset({"schema_version", *_TEXT_FIELDS, *_NULLABLE_FIELDS})
_ALLOWED = _REQUIRED | {"ts", "payload"}


def _validate_envelope_keys(row: dict[str, object]) -> None:
    missing = _REQUIRED - row.keys()
    if missing:
        raise RoleEventError(f"missing fields: {', '.join(sorted(missing))}")
    if row.keys() - _ALLOWED:
        raise RoleEventError("unexpected fields. Put event-specific data in payload.")
    version = row["schema_version"]
    if type(version) is not int or version != 1:
        raise RoleEventError("schema_version must be 1")


def validate_role_event(row: object) -> None:
    """Validate a new event before serializing it for a role inbox."""
    if not isinstance(row, dict):
        raise RoleEventError("expected a JSON object")
    _validate_envelope_keys(row)
    for field in _TEXT_FIELDS:
        if _first_text(row, field) is None:
            raise RoleEventError(f"{field} must be a non-blank string")

    for field, (is_valid, expected) in _NULLABLE_FIELDS.items():
        value = row[field]
        if value is not None and not is_valid(value):
            raise RoleEventError(f"{field} must be {expected} or null")
    if "ts" in row and not _is_timestamp(row["ts"]):
        raise RoleEventError("ts must be an ISO 8601 timestamp with timezone")
    if "payload" in row:
        _validate_payload(row["payload"])


def _validate_payload(value: object) -> None:
    if not isinstance(value, dict):
        raise RoleEventError("payload must be a JSON object")
    _require_string_object_keys(value)
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise RoleEventError("payload must be a JSON object") from None


def _require_string_object_keys(value: object) -> None:
    pending = [value]
    visited: set[int] = set()
    while pending:
        current = pending.pop()
        if not isinstance(current, (dict, list, tuple)):
            continue
        identity = id(current)
        if identity in visited:
            continue
        visited.add(identity)
        if isinstance(current, dict):
            if any(not isinstance(key, str) for key in current):
                raise RoleEventError("payload JSON objects must use string keys")
            pending.extend(current.values())
        else:
            pending.extend(current)


def _reject_json_constant(_: str) -> None:
    raise ValueError("non-standard JSON number")


def parse_role_event(line: str | bytes, *, default_recipient: str = "cto") -> RoleEvent:
    """Decode one JSONL record without modifying the source or its metadata."""
    try:
        if isinstance(line, bytes):
            line = line.decode("utf-8-sig")
        row: object = json.loads(line, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError):
        raise RoleEventError("invalid JSON in role event") from None
    if not isinstance(row, dict):
        raise RoleEventError("expected a JSON object in role event")
    if "schema_version" in row:
        validate_role_event(row)

    return RoleEvent(
        da=_first_text(row, "da", "from", "role"),
        a=_first_text(row, "a", "to", "destinatario", "ruolo") or default_recipient,
        tipo=_first_text(row, "tipo", "kind", "type"),
        slug=_first_text(row, "slug", "lane_slug", "lane"),
        testo=_first_text(row, "testo", "text", "message", "messaggio"),
        link=_first_text(row, "link", "url", "permalink"),
        priorita=_first_text(row, "priorità", "priorita", "priority"),
        scadenza=_first_text(
            row, "scadenza", "deadline", "decisione_richiesta_entro", "scade"
        ),
        raw=row,
    )


def _check_lines(lines: Iterable[bytes], *, require_version: bool) -> int:
    versioned = legacy = invalid = 0
    for number, line in enumerate(lines, start=1):
        try:
            event = parse_role_event(line)
            is_legacy = "schema_version" not in event.raw
            if require_version and is_legacy:
                raise RoleEventError("schema_version is required")
        except RoleEventError as error:
            print(f"line {number}: {error}", file=sys.stderr)
            invalid += 1
            continue
        if is_legacy:
            legacy += 1
        else:
            versioned += 1

    print(f"{versioned} versioned, {legacy} legacy, {invalid} invalid")
    return int(invalid > 0)


def main(argv: list[str] | None = None) -> int:
    """Check all records in a role-event JSONL file."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("path", type=Path, help="JSONL file to check")
    parser.add_argument(
        "--require-version",
        action="store_true",
        help="require the versioned envelope on every line",
    )
    args = parser.parse_args(argv)
    try:
        with args.path.open("rb") as stream:
            return _check_lines(stream, require_version=args.require_version)
    except OSError as error:
        print(f"cannot read input: {error.strerror}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
