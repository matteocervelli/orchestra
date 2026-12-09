"""Render and deliver the open-work snapshot with atomic, scoped writes."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from orchestra.open_work import (
    CanvasApi,
    CanvasError,
    InputError,
    LaneWork,
    QueueWork,
    RepositoryResult,
)

CANVAS_SECTION_IDENTITY = "orchestra-open-work-v1"
_CANVAS_SECTION_ID = re.compile(r"[A-Za-z0-9:_-]{1,200}")


def _none(lines: list[str]) -> list[str]:
    return lines or ["- nessuno"]


def _markdown_text(value: str) -> str:
    one_line = " ".join(value.split())[:200]
    return re.sub(r"([\\`*_[\]<>])", r"\\\1", one_line)


def render_markdown(
    repositories: Sequence[RepositoryResult],
    lanes: Sequence[LaneWork],
    pending_go: Sequence[QueueWork],
    stale_holds: Sequence[QueueWork],
    *,
    malformed_queue_rows: int,
) -> str:
    sections = [
        ("Worktree non fusi", _git_lines(repositories, "worktrees")),
        ("Rami non fusi", _git_lines(repositories, "branches")),
        ("PR aperte", _pull_request_lines(repositories)),
        ("Lane vive", _lane_lines(lanes, "running")),
        ("Lane finite prive di esito", _lane_lines(lanes, "no_outcome")),
        ("Richieste GO in attesa", _queue_lines(pending_go)),
        (
            "HOLD senza seguito da oltre 2 ore",
            _queue_lines(stale_holds, include_time=True),
        ),
        ("Errori di acquisizione", _error_lines(repositories, malformed_queue_rows)),
    ]
    lines = ["# Lavori aperti"]
    for title, values in sections:
        lines.extend(("", f"## {title}", "", *_none(values)))
    return "\n".join(lines) + "\n"


def _git_lines(repositories: Sequence[RepositoryResult], kind: str) -> list[str]:
    return [
        f"- `{item.repository}` · `{item.branch}` · `{item.head[:12]}`"
        for result in repositories
        for item in getattr(result, kind)
    ]


def _pull_request_lines(repositories: Sequence[RepositoryResult]) -> list[str]:
    return [
        f"- [{item.forge} `{item.repository}` #{item.number}]({item.url}) · "
        f"{_markdown_text(item.title)} · `{_markdown_text(item.head)}` → "
        f"`{_markdown_text(item.base)}`"
        for result in repositories
        for item in result.pull_requests
    ]


def _lane_lines(lanes: Sequence[LaneWork], state: str) -> list[str]:
    return [f"- `{item.role}` · `{item.slug}`" for item in lanes if item.state == state]


def _queue_lines(
    items: Sequence[QueueWork], *, include_time: bool = False
) -> list[str]:
    return [
        f"- `{item.identifier}` · da `{item.source}`"
        + (f" · {item.created_at}" if include_time else "")
        + (f" · `{item.subject}`" if item.subject else "")
        for item in items
    ]


def _error_lines(repositories: Sequence[RepositoryResult], malformed: int) -> list[str]:
    errors = [error for result in repositories for error in result.errors]
    lines = [
        f"- `{error.source}` · `{error.subject}` · codice `{error.code}`"
        for error in errors
    ]
    if malformed:
        lines.append(f"- coda CTO · righe malformate ignorate: `{malformed}`")
    return lines


def atomic_write(path: Path, content: str) -> bool:
    data = content.encode("utf-8")
    try:
        if any(parent.is_symlink() for parent in (path.parent, *path.parent.parents)):
            raise InputError("refusing to write through a symlinked report parent")
        if path.is_symlink():
            raise InputError("refusing to replace a symlink report")
        if path.read_bytes() == data:
            return False
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o640)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(temporary)
        raise
    return True


def _sections(response: dict[str, object], method: str) -> list[str]:
    raw = response.get("sections")
    if not response.get("ok") or not isinstance(raw, list):
        raise CanvasError(f"{method} failed")
    result: list[str] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise CanvasError(f"{method} returned invalid sections")
        result.append(item["id"])
    return result


def load_canvas_section_id(path: Path) -> str:
    """Read the operator-pinned Slack section ID without following symlinks."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        raise CanvasError("canvas section pin is unavailable") from error
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 256:
            raise CanvasError("canvas section pin is invalid")
        value = os.read(descriptor, 257).decode("utf-8").strip()
    except (OSError, UnicodeError) as error:
        raise CanvasError("canvas section pin is unreadable") from error
    finally:
        os.close(descriptor)
    if not _CANVAS_SECTION_ID.fullmatch(value):
        raise CanvasError("canvas section pin is invalid")
    return value


def update_canvas_section(
    canvas_id: str,
    pinned_section_id: str,
    section_identity: str,
    markdown: str,
    api: CanvasApi,
) -> bool:
    if (
        not re.fullmatch(r"F[A-Z0-9]{8,}", canvas_id)
        or not _CANVAS_SECTION_ID.fullmatch(pinned_section_id)
        or section_identity != CANVAS_SECTION_IDENTITY
    ):
        raise CanvasError("invalid canvas target")
    digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    marker = f"lavori-aperti:{digest}"
    document = f"```text\n{section_identity}\n{markdown.rstrip()}\n{marker}\n```\n"
    if len(document.encode("utf-8")) > 1_048_576:
        raise CanvasError("canvas section exceeds Slack's content bound")
    _validate_canvas_target(api, canvas_id, pinned_section_id, section_identity)
    if _has_canvas_digest(api, canvas_id, marker, pinned_section_id):
        return False
    _replace_canvas(api, canvas_id, pinned_section_id, document)
    _verify_canvas_digest(api, canvas_id, marker, pinned_section_id)
    return True


def _validate_canvas_target(
    api: CanvasApi, canvas_id: str, pinned_section_id: str, identity: str
) -> None:
    target = _sections(
        api(
            "canvases.sections.lookup",
            {
                "canvas_id": canvas_id,
                "criteria": {
                    "section_types": ["code_block"],
                    "contains_text": identity,
                },
            },
        ),
        "canvases.sections.lookup",
    )
    if target != [pinned_section_id]:
        raise CanvasError("dedicated canvas section does not match the operator pin")


def _has_canvas_digest(
    api: CanvasApi, canvas_id: str, marker: str, pinned_section_id: str
) -> bool:
    current = _sections(
        api(
            "canvases.sections.lookup",
            {"canvas_id": canvas_id, "criteria": {"contains_text": marker}},
        ),
        "canvases.sections.lookup",
    )
    if len(current) > 1:
        raise CanvasError("canvas digest readback is ambiguous")
    if current and current != [pinned_section_id]:
        raise CanvasError("canvas digest is outside the dedicated section")
    return bool(current)


def _replace_canvas(
    api: CanvasApi, canvas_id: str, pinned_section_id: str, document: str
) -> None:
    response = api(
        "canvases.edit",
        {
            "canvas_id": canvas_id,
            "changes": [
                {
                    "operation": "replace",
                    "section_id": pinned_section_id,
                    "document_content": {
                        "type": "markdown",
                        "markdown": document,
                    },
                }
            ],
        },
    )
    if not response.get("ok"):
        raise CanvasError("canvases.edit failed")


def _verify_canvas_digest(
    api: CanvasApi, canvas_id: str, marker: str, pinned_section_id: str
) -> None:
    readback = _sections(
        api(
            "canvases.sections.lookup",
            {"canvas_id": canvas_id, "criteria": {"contains_text": marker}},
        ),
        "canvases.sections.lookup",
    )
    if readback != [pinned_section_id]:
        raise CanvasError("canvas section readback did not confirm the digest")


def append_audit(path: Path, event: dict[str, int | str | bool]) -> None:
    """Append a bounded event whose caller supplies metadata, never report content."""
    allowed = {
        "at",
        "status",
        "report_sha256",
        "report_changed",
        "canvas_changed",
        "repositories",
        "worktrees",
        "branches",
        "pull_requests",
        "lanes",
        "pending_go",
        "stale_holds",
        "errors",
        "malformed_queue_rows",
    }
    if not _valid_audit_event(event, allowed):
        raise InputError("audit event must contain metadata fields only")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(event, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW,
        0o640,
    )
    try:
        if os.write(descriptor, data) != len(data):
            raise OSError("incomplete audit append")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _valid_audit_event(event: dict[str, int | str | bool], allowed: set[str]) -> bool:
    return (
        set(event) == allowed
        and _valid_audit_header(event)
        and _valid_audit_counts(event, allowed)
    )


def _valid_audit_header(event: dict[str, int | str | bool]) -> bool:
    at = event.get("at")
    digest = event.get("report_sha256")
    return (
        isinstance(at, str)
        and re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?\+00:00", at
        )
        is not None
        and event["status"] in {"ok", "canvas_error"}
        and isinstance(digest, str)
        and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
        and type(event["report_changed"]) is bool
        and type(event["canvas_changed"]) is bool
    )


def _valid_audit_counts(event: dict[str, int | str | bool], allowed: set[str]) -> bool:
    fields = allowed - {
        "at",
        "status",
        "report_sha256",
        "report_changed",
        "canvas_changed",
    }
    return all(_nonnegative_int(event[key]) for key in fields)


def _nonnegative_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
