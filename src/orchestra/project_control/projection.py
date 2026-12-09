"""Explicit projections for an existing runtime; never starts a scheduler."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from orchestra.project_control.models import Report
from orchestra.project_control.render import detail, summary

_EVENT_ID_TOKEN = re.compile(rb'"event_id"\s*:\s*("(?:\\.|[^"\\])*")')

VOLATILE = {
    "observed_at",
    "age_seconds",
    "duration_seconds",
    "checked_at",
    "source_timestamp",
}


def semantic(value: object) -> object:
    """Ignore clock drift, while retaining actual evidence changes."""
    if isinstance(value, dict):
        return {k: semantic(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, list):
        return [semantic(v) for v in value]
    return value


def output_path(root: Path, relative: str) -> Path:
    path = root / relative
    if root.is_symlink():
        raise ValueError("Runtime root must not be a symbolic link.")
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise ValueError("Output path must not contain symbolic links.")
        if candidate == root:
            break
    return path


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


@contextmanager
def project_lock(root: Path, project: str) -> Iterator[None]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project):
        raise ValueError("Invalid project identifier.")
    path = output_path(root, f"scratch/controllo-progetti/locks/{project}.lock")
    with file_lock(path):
        yield


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def json_text(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def immutable_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def dashboard(report: Report) -> dict[str, object]:
    gates = [
        {
            "dimension": o.dimension,
            "status": "PASS"
            if o.status == "ok"
            else "FAIL"
            if o.status == "error"
            else "WARN",
            "verified": o.status not in {"not_verified", "not_configured"},
            "observation_status": o.status,
            "source": o.source,
        }
        for o in report.observations
    ]
    return {"health": {"last_run": report.observed_at, "gates": gates}}


def append_once(queue: Path, event: dict[str, object]) -> bool:
    """The queue itself recovers an append whose delivery receipt was lost."""
    max_queue_bytes = 4 * 1024 * 1024
    max_line_bytes = 64 * 1024
    with file_lock(queue.with_suffix(".lock")):
        fd = os.open(queue, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a+b") as handle:
            if os.fstat(handle.fileno()).st_size > max_queue_bytes:
                raise ValueError("Project control queue exceeds acquisition bound.")
            handle.seek(0)
            for line in handle:
                if len(line) > max_line_bytes:
                    raise ValueError(
                        "Project control queue row exceeds acquisition bound."
                    )
                match = _EVENT_ID_TOKEN.search(line)
                if match is None:
                    continue
                try:
                    existing_id = json.loads(match.group(1))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if existing_id == event["event_id"]:
                    return False
            if handle.tell():
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    handle.write(b"\n")
            encoded = json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n"
            if len(encoded.encode("utf-8")) > max_line_bytes:
                raise ValueError("Project control event exceeds acquisition bound.")
            handle.write(encoded.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
    return True


def notify(
    report: Report, root: Path, folder: Path, run_id: str, snapshot: Path
) -> dict[str, object]:
    fingerprint = hashlib.sha256(
        json_text(semantic(report.to_dict())).encode()
    ).hexdigest()
    receipt = folder / "delivery.json"
    previous = json.loads(receipt.read_text()) if receipt.exists() else {}
    if not isinstance(previous, dict):
        raise ValueError("Invalid delivery receipt.")
    if previous.get("fingerprint") == fingerprint:
        return {"enqueued": False, "event_id": previous.get("event_id")}
    generation = previous.get("generation", 0)
    if type(generation) is not int or generation < 0:
        raise ValueError("Invalid delivery generation.")
    generation += 1
    event_id = f"project-control:{report.project}:{generation}:{fingerprint[:16]}"
    event: dict[str, object] = {
        "ts": report.observed_at,
        "da": "controllo-progetti",
        "tipo": "controllo",
        "project": report.project,
        "event_id": event_id,
        "run_id": run_id,
        "snapshot": str(snapshot),
        "testo": summary(report),
    }
    queued = append_once(output_path(root, "scratch/ruoli/a-cto.jsonl"), event)
    atomic_write(
        receipt,
        json_text(
            {
                "fingerprint": fingerprint,
                "generation": generation,
                "event_id": event_id,
            }
        ),
    )
    return {"enqueued": queued, "event_id": event_id}


def project_unlocked(report: Report, root: Path, *, enqueue: bool) -> dict[str, object]:
    stamp = datetime.fromisoformat(report.observed_at).strftime("%Y%m%dT%H%M%S%f")
    run_id = f"{stamp}-{uuid4().hex[:12]}"
    relative = f"scratch/controllo-progetti/{report.project}"
    targets = {
        "snapshot": f"{relative}/runs/{run_id}.json",
        "latest": f"{relative}/latest.json",
        "details": f"{relative}/runs/{run_id}.md",
        "dashboard": f"{relative}/dashboard-state.json",
        "state": f"stato/controllo-{report.project}.md",
        "receipt": f"{relative}/delivery.json",
        "queue": "scratch/ruoli/a-cto.jsonl",
    }
    paths = {key: output_path(root, path) for key, path in targets.items()}
    text = json_text(report.to_dict())
    details = (
        "\n\n---\n\n".join(
            detail(report, o.id) for o in [*report.observations, *report.points]
        )
        + "\n"
    )
    immutable_write(paths["snapshot"], text)
    atomic_write(paths["details"], details)
    atomic_write(paths["latest"], text)
    atomic_write(paths["dashboard"], json_text(dashboard(report)))
    atomic_write(paths["state"], summary(report) + "\n")
    result: dict[str, object] = {
        "run_id": run_id,
        "enqueued": False,
        **{k: str(v) for k, v in paths.items() if k not in {"queue", "receipt"}},
    }
    if enqueue:
        result.update(
            notify(report, root, paths["latest"].parent, run_id, paths["snapshot"])
        )
    return result


def project_report(
    report: Report, root: Path, *, enqueue: bool = False
) -> dict[str, object]:
    with project_lock(root, report.project):
        return project_unlocked(report, root, enqueue=enqueue)
