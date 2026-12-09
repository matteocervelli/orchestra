"""Conservative adapters for explicit existing report files, never their prose."""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from orchestra.project_control.models import Config, Observation, Source

MAX_BYTES = 2 * 1024 * 1024
FORMATS = {"preview_registry", "health_markdown", "cleanup_json", "postgres_aggregate"}


class InvalidSnapshot(ValueError):
    """No usable machine evidence; never includes source contents."""


def instant(value: object) -> datetime:
    if not isinstance(value, str):
        raise InvalidSnapshot("missing_timestamp")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidSnapshot("invalid_timestamp") from None
    if stamp.tzinfo is None:
        raise InvalidSnapshot("missing_timezone")
    return stamp.astimezone(UTC)


def bounded_text(path: str) -> str:
    components = Path(path).parts
    if any(
        p.lower().startswith(".env")
        or Path(p).stem.lower()
        in {"credentials", "secrets", "sessions", "login", "token", "auth"}
        for p in components
    ):
        raise InvalidSnapshot("forbidden_path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise InvalidSnapshot("not_regular_or_oversize")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise InvalidSnapshot("oversize")
        return raw.decode("utf-8")
    finally:
        os.close(fd)


def document(text: str) -> dict[str, object]:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise InvalidSnapshot("unknown_schema")
    return cast(dict[str, object], value)


def freshness(value: object, checked_at: str, maximum: int) -> dict[str, object]:
    stamp, now = instant(value), instant(checked_at)
    delta = (now - stamp).total_seconds()
    return {
        "source_timestamp": stamp.isoformat(),
        "checked_at": checked_at,
        "age_seconds": max(0, int(delta)),
        "freshness": (
            "future" if delta < -300 else "stale" if delta > maximum else "fresh"
        ),
    }


def identity(config: Config, source: Source, value: object) -> bool:
    return isinstance(value, str) and value in {
        config.repository_path,
        config.github_repo,
        source.project_key or config.github_repo.split("/")[-1],
    }


def preview(
    data: dict[str, object], config: Config, source: Source
) -> tuple[str, dict[str, object]]:
    entries = data.get("previews")
    if not isinstance(entries, dict) or data.get("complete", True) is not True:
        raise InvalidSnapshot("incomplete_registry")
    key = source.project_key or config.github_repo.split("/")[-1]
    checked_at = instant(cast(str, data["_checked_at"]))
    counts = {"owner": 0, "expiry": 0, "limits": 0, "expired": 0, "selected": 0}
    states: dict[str, int] = {}
    for entry in entries.values():
        if _preview_entry(entry, key, checked_at, states, counts):
            continue
    attention = (
        counts["owner"] + counts["expiry"] + counts["limits"] + counts["expired"]
    )
    attention += states.get("error", 0) + states.get("failed", 0)
    return ("attention" if attention else "ok"), {
        "selected": counts["selected"],
        "states": states,
        "missing_owner": counts["owner"],
        "missing_expiry": counts["expiry"],
        "missing_limits": counts["limits"],
        "expired": counts["expired"],
        "coverage": "complete_registry_metadata",
    }


def _preview_entry(
    entry: object,
    project_key: str,
    checked_at: datetime,
    states: dict[str, int],
    counts: dict[str, int],
) -> bool:
    if not isinstance(entry, dict) or not isinstance(entry.get("repo"), str):
        raise InvalidSnapshot("invalid_registry_entry")
    if entry["repo"] != project_key:
        return True
    counts["selected"] += 1
    state = entry.get("state")
    known = {
        "starting",
        "live",
        "running",
        "stopping",
        "stopped",
        "expired",
        "error",
        "failed",
    }
    if not isinstance(state, str) or state not in known:
        raise InvalidSnapshot("unknown_preview_state")
    states[state] = states.get(state, 0) + 1
    counts["owner"] += (
        not isinstance(entry.get("owner"), str) or not entry["owner"].strip()
    )
    expiry = entry.get("expires_at")
    if expiry is None or expiry == "":
        counts["expiry"] += 1
    else:
        counts["expired"] += instant(expiry) < checked_at
    if not _has_limits(entry.get("limits")):
        counts["limits"] += 1
    return False


def _has_limits(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    for names in (("cpu", "cpus"), ("memory_mb", "memory_bytes")):
        if not any(
            type(value.get(name)) in {int, float} and value[name] > 0 for name in names
        ):
            return False
    return True


def cleanup(
    data: dict[str, object], config: Config, source: Source
) -> tuple[str, dict[str, object]]:
    if not _valid_cleanup_inventory(data, config, source):
        raise InvalidSnapshot("not_project_inventory")
    totals = _cleanup_totals(data)
    total = sum(totals.values())
    return ("attention" if total else "ok"), {
        "coverage": "complete",
        "candidate_total": total,
        "candidate_totals": totals,
        "mode": data["mode"],
        "removal_authorized": False,
    }


def _valid_cleanup_inventory(
    data: dict[str, object], config: Config, source: Source
) -> bool:
    return (
        type(data.get("schema_version")) is int
        and data["schema_version"] == 1
        and identity(config, source, data.get("repository"))
        and data.get("mode") in ("report-only", "audit", "dry-run")
        and data.get("coverage") == "complete"
    )


def _cleanup_totals(data: dict[str, object]) -> dict[str, int]:
    totals = data.get("candidate_totals")
    names = {"worktrees", "branches", "containers", "volumes", "images"}
    if not isinstance(totals, dict) or not totals or set(totals) - names:
        raise InvalidSnapshot("invalid_candidate_totals")
    if any(type(value) is not int or value < 0 for value in totals.values()):
        raise InvalidSnapshot("invalid_candidate_totals")
    return cast(dict[str, int], totals)


def health_header(text: str, config: Config, source: Source) -> str:
    matches = re.findall(
        r"^# Health full ([^\s()]+) \(([^)]+)\), (\d{4}-\d{2}-\d{2})\s*$", text, re.M
    )
    if len(matches) != 1:
        raise InvalidSnapshot("unknown_health_header")
    project, repository, day = matches[0]
    allowed = {
        name.casefold()
        for name in (
            config.project,
            config.github_repo.split("/")[-1],
            source.project_key,
        )
        if name is not None
    }
    if project.casefold() not in allowed or not identity(config, source, repository):
        raise InvalidSnapshot("project_mismatch")
    return str(day) + "T00:00:00+00:00"


def health_gate(text: str, dimension: str) -> tuple[str, dict[str, object]]:
    limits = (
        "not executed",
        "not run",
        "non verificat",
        "non integralmente",
        "parzial",
        "partial",
        "not fully",
        "non eseguit",
    )
    if any(phrase in text.casefold() for phrase in limits):
        return "not_verified", {"coverage": "partial", "reason": "document_limits"}
    names = {
        "security": r"(?:security|sicurezza)",
        "deps": r"(?:deps|dependencies|dipendenze)",
    }
    heading = re.compile(r"^##\s+" + names[dimension] + r"\b([^\n]*)$", re.I | re.M)
    selected = list(heading.finditer(text))
    if len(selected) != 1:
        raise InvalidSnapshot("dimension_section_missing")
    start = selected[0]
    next_heading = re.search(r"^##\s", text[start.end() :], re.M)
    end = start.end() + next_heading.start() if next_heading else len(text)
    section = text[start.end() : end]
    section = re.split(r"^#{3,}\s", section, maxsplit=1, flags=re.M)[0]
    gates = re.findall(r"\[(PASS|WARN|FAIL)\]", start.group(1), re.I)
    gates += re.findall(
        r"^\s*(?:[-*]\s*)?(?:Gate|Esito)\s*:\s*(PASS|WARN|FAIL)\b", section, re.I | re.M
    )
    if not gates or len({gate.upper() for gate in gates}) != 1:
        raise InvalidSnapshot("dimension_gate_missing")
    gate = gates[0].upper()
    return {"PASS": "ok", "WARN": "attention", "FAIL": "error"}[gate], {
        "gate": gate,
        "coverage": "declared_dimension_gate",
    }


def postgres(
    data: dict[str, object], config: Config, source: Source
) -> tuple[str, dict[str, object]]:
    rows = data.get("results")
    if not isinstance(rows, list):
        raise InvalidSnapshot("unknown_aggregate_schema")
    key = source.project_key or config.project
    selected = [r for r in rows if isinstance(r, dict) and r.get("database") == key]
    if not selected or any(type(r.get("exit")) is not int for r in selected):
        raise InvalidSnapshot("project_metrics_missing")
    return "not_verified", {
        "matched_databases": len(selected),
        "successful_captures": sum(r["exit"] == 0 for r in selected),
        "coverage": "unverified",
        "reason": "typed_metrics_unavailable",
    }


def read_snapshot(config: Config, source: Source, checked_at: str) -> Observation:
    facts: dict[str, object] = {
        "checked_at": checked_at,
        "freshness": "unknown",
        "coverage": "unverified",
    }
    status = "not_verified"
    try:
        if source.format not in FORMATS:
            raise InvalidSnapshot("unknown_format")
        text = bounded_text(source.path)
        if source.format == "health_markdown":
            stamp: object = health_header(text, config, source)
            data: dict[str, object] = {}
        else:
            data = document(text)
            stamp = data.get(
                "generated" if source.format == "preview_registry" else "captured_at"
            )
        facts.update(freshness(stamp, checked_at, source.max_age_seconds))
        if facts["freshness"] in {"stale", "future"}:
            facts["reason"] = (
                "evidence_expired"
                if facts["freshness"] == "stale"
                else "future_timestamp"
            )
        else:
            data["_checked_at"] = checked_at
            if source.format == "health_markdown":
                status, result = health_gate(text, source.dimension)
            else:
                readers = {
                    "preview_registry": preview,
                    "cleanup_json": cleanup,
                    "postgres_aggregate": postgres,
                }
                status, result = readers[source.format](data, config, source)
            facts.update(result)
    except (OSError, ValueError, TypeError, KeyError):
        facts["reason"] = "source_schema_or_access_unverified"
    next_step = (
        "Aggiornare la raccolta esistente e verificarne copertura e data."
        if status == "not_verified"
        else "Valutare i rilievi; nessuna modifica o pulizia autorizzata."
    )
    return Observation(
        source.dimension,
        source.dimension,
        status,
        source.path,
        checked_at,
        facts,
        config.owner,
        next_step,
    )
