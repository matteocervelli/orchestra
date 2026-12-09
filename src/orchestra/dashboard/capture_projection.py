"""Field-by-field projection for the fixed diagnostic capture records."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from .capture_schema import (
    DENIED,
    PROBE_ARGS,
    PROBE_RESULTS,
    PROVENANCE_ERRORS,
    SCHEMAS,
    TEXT_KEYS,
    UNSUPPORTED,
    Field,
)
from .common import repository_authority
from .provenance import qualified_pr

MAX_BYTES = 32 * 1024 * 1024
PATTERNS = {
    "ID": r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}",
    "owner": r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",
    "option": r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",
    "step": r"[A-Za-z0-9_-]{1,40}",
    "H": r"[a-f0-9]{64}",
    "SHA": r"[a-f0-9]{40}",
    "nonce": r"[a-f0-9]{32}",
}
VALUE_ENUMS = {
    "SourceKind": ("pr", "task", "decision", "queue", "triage"),
    "TextKey": tuple(TEXT_KEYS.split()),
    "ParserError": PROVENANCE_ERRORS,
}


class ProjectionError(ValueError):
    """Only schema paths and counts, never input values or arbitrary key names."""

    def __init__(self, code: str, fieldpath: str = "$unknown", count: int = 1) -> None:
        self.code, self.fieldpath, self.count = code, fieldpath, count
        super().__init__(f"{code}:{fieldpath}:{count}")


def gap(
    code: str, fieldpath: str, seam: str = "finish", count: int = 1
) -> dict[str, Any]:
    return {"code": code, "seam": seam, "fieldpath": fieldpath, "count": count}


def _url_ok(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return not (
            parsed.username
            or parsed.password
            or (not parsed.scheme and bool(parsed.netloc))
            or (parsed.scheme and parsed.scheme != "https")
            or (parsed.scheme == "https" and not parsed.netloc)
            or _sensitive_query(parsed.query)
        )
    except ValueError:
        return False


def _sensitive_query(query: str) -> bool:
    denied = DENIED | {"key", "api_key", "access_token", "session"}
    return any(key.lower() in denied for key, _ in parse_qsl(query))


def _safe_text(value: object, field: Field, path: str) -> str:
    if type(value) is not str:
        raise ProjectionError("type", path)
    if len(value.encode("utf-8")) > field.limit:
        raise ProjectionError("overflow", path)
    if any(
        private in value
        for private in (
            "/home/",
            "/root/",
            "/data/dev/",
            "Bearer ",
            "-----BEGIN PRIVATE KEY",
        )
    ):
        raise ProjectionError("nonexportable", path)
    return value


def _fieldpath(value: str) -> bool:
    words = set(SCHEMAS) | {key for fields in SCHEMAS.values() for key in fields}
    words |= {"unknown", "nonexportable", "storage", "request", "wire", "capture"}
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", value)
    return bool(re.fullmatch(r"\$[A-Za-z0-9_$.*\[\].]+", value)) and all(
        token in words for token in tokens
    )


def _string_kind(value: str, kind: str) -> bool:
    if kind in PATTERNS:
        return bool(re.fullmatch(PATTERNS[kind], value)) and (
            kind != "option" or value != "other"
        )
    if kind in VALUE_ENUMS:
        return value in VALUE_ENUMS[kind]
    checks: dict[str, Callable[[str], bool]] = {
        "Repo": lambda text: bool(repository_authority(text)),
        "fullname": lambda text: bool(repository_authority(text)) and "/" in text,
        "U": lambda text: bool(text) and _url_ok(text),
        "link": lambda text: not text or _url_ok(text),
        "fieldpath": _fieldpath,
    }
    return checks[kind](value) if kind in checks else True


def _timestamp(value: str, path: str) -> None:
    try:
        if not value.endswith("Z") or datetime.fromisoformat(value).tzinfo is None:
            raise ValueError
    except ValueError:
        raise ProjectionError("timestamp", path) from None


def _number(value: object, kind: str, path: str) -> int | float:
    if kind == "F":
        if not isinstance(value, (int, float)) or type(value) not in (int, float):
            raise ProjectionError("number", path)
        if not math.isfinite(value) or value < 0:
            raise ProjectionError("number", path)
        return value
    if type(value) is not int:
        raise ProjectionError("type", path)
    lower, upper = {
        "positive": (1, None),
        "order": (-9999, 9999),
        "bytes": (0, MAX_BYTES),
    }.get(kind, (0, None))
    if value < lower or (upper is not None and value > upper):
        raise ProjectionError("bound", path)
    return value


def _scalar(value: object, field: Field, path: str) -> Any:
    kind = field.kind
    if kind in {"B", "false"}:
        if type(value) is not bool or (kind == "false" and value is not False):
            raise ProjectionError("type", path)
        return value
    if kind in {"F", "I", "positive", "order", "bytes"}:
        return _number(value, kind, path)
    limit = {"S": 200, "U": 2048, "link": 2048, "TS": 40}.get(kind, field.limit)
    text = _safe_text(value, Field(kind, limit=limit), path)
    if (kind == "enum" and text not in field.choices) or not _string_kind(text, kind):
        raise ProjectionError("value", path)
    if kind == "TS":
        _timestamp(text, path)
    return text


def _probe_field(field: Field, context: dict[str, Any]) -> Field:
    method = context["method"]
    if field.kind == "probe_result":
        return PROBE_RESULTS[method]
    return Field("@" + method)


def _field(
    value: object,
    field: Field,
    path: str,
    gaps: list[dict[str, Any]],
    depth: int,
    context: dict[str, Any],
    budget: list[int],
) -> Any:
    if depth > 16:
        raise ProjectionError("overflow", path)
    if field.kind.startswith("probe_"):
        field = _probe_field(field, context)
    if value is None:
        if not field.nullable:
            raise ProjectionError("null", path)
        _charge(budget, 4, path)
        return None
    if field.kind == "array":
        return _array(value, field, path, gaps, depth, budget)
    if field.kind in SCHEMAS or field.kind.startswith("@"):
        return _record(field.kind, value, path, gaps, depth, budget)
    result = _scalar(value, field, path)
    _charge(budget, len(str(result).encode("utf-8")), path)
    return result


def _array(
    value: object,
    field: Field,
    path: str,
    gaps: list[dict[str, Any]],
    depth: int,
    budget: list[int],
) -> list[Any]:
    if not isinstance(value, list):
        raise ProjectionError("type", path)
    if len(value) > field.limit:
        raise ProjectionError("overflow", path)
    return [
        _field(row, Field(field.element), path + "[*]", gaps, depth + 1, {}, budget)
        for row in value
    ]


def _keys(
    raw: Mapping[Any, Any],
    fields: dict[str, Field],
    path: str,
    gaps: list[dict[str, Any]],
) -> None:
    for key in raw:
        if type(key) is not str:
            raise ProjectionError("unknown_field", path + ".$unknown")
        if key in fields:
            continue
        if type(key) is str and key.lower() in DENIED | UNSUPPORTED:
            if len(gaps) >= 20000:
                raise ProjectionError("overflow", "$coverage.gaps")
            gaps.append(gap("nonexportable", path + ".$nonexportable"))
        else:
            raise ProjectionError("unknown_field", path + ".$unknown")


def _record(
    name: str,
    raw: object,
    path: str,
    gaps: list[dict[str, Any]],
    depth: int,
    budget: list[int],
) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ProjectionError("type", path)
    fields = PROBE_ARGS[name[1:]] if name.startswith("@") else SCHEMAS[name]
    _keys(raw, fields, path, gaps)
    result: dict[str, Any] = {}
    for key, field in fields.items():
        childpath = path + "." + key
        if key not in raw:
            if field.required:
                raise ProjectionError("missing_input", childpath)
            continue
        _charge(budget, len(key) + 4, childpath)
        result[key] = _field(
            raw[key], field, childpath, gaps, depth + 1, result, budget
        )
    _relations(name, result, path)
    return result


def _qualified(row: dict[str, Any], path: str, *, issue: bool = False) -> None:
    parsed = urlsplit(row["url"])
    parts = parsed.path.strip("/").split("/")
    if len(parts) != 4:
        raise ProjectionError("reference", path)
    repo = "/".join(parts[:2])
    candidate = {**row, "url": row["url"]}
    if issue:
        if parts[2] != "issues":
            raise ProjectionError("reference", path)
        if "repository" in row and repository_authority(row["repository"]) != repo:
            raise ProjectionError("reference", path)
        route = "pull" if parsed.netloc == "github.com" else "pulls"
        candidate["url"] = f"https://{parsed.netloc}/{repo}/{route}/{parts[3]}"
    if qualified_pr(candidate, repo) is None:
        raise ProjectionError("reference", path)


def _question_relation(row: dict[str, Any], path: str) -> None:
    if not row:
        raise ProjectionError("missing_input", path)


def _subject_relation(row: dict[str, Any], path: str) -> None:
    if ("pr" in row) == ("artifact" in row):
        raise ProjectionError("conflict", path)
    if "pr" in row and repository_authority(row["repo"]) != row["pr"]["repo"]:
        raise ProjectionError("conflict", path)


def _declaration_relation(row: dict[str, Any], path: str) -> None:
    from .provenance import declaration

    if declaration(row, "task_contract") is None:
        raise ProjectionError("conflict", path)


def _detail_relation(row: dict[str, Any], path: str) -> None:
    if row["file"] != row["id"] + ".json":
        raise ProjectionError("conflict", path)


def _bindings_relation(row: dict[str, Any], path: str) -> None:
    _owners(row.get("historical_bindings", row.get("source_owners", [])), path)
    notes = [entry["owner_id"] for entry in row.get("notes", [])]
    if len(set(notes)) != len(notes):
        raise ProjectionError("conflict", path)


def _coverage_relation(row: dict[str, Any], path: str) -> None:
    from .capture_schema import SEAMS

    covered = {g["seam"] for g in row["gaps"] if g["code"] == "not_replayed"}
    if not set(SEAMS) <= covered:
        raise ProjectionError("missing_input", path)


def _relations(name: str, row: dict[str, Any], path: str) -> None:
    if name in {"PR", "QualifiedPR", "Issue", "ClosingIssue"}:
        _qualified(row, path, issue=name in {"Issue", "ClosingIssue"})
    checks = {
        "Question": _question_relation,
        "Subject": _subject_relation,
        "SourceOwner": _source_key,
        "DetailStamp": _detail_relation,
        "Input": _bindings_relation,
        "Expected": _bindings_relation,
        "Declaration": _declaration_relation,
        "Coverage": _coverage_relation,
    }
    if name in checks:
        checks[name](row, path)


def _source_key(row: dict[str, Any], path: str) -> None:
    key = row["key"]
    if row["kind"] == "task":
        valid = _string_kind(key, "ID")
    else:
        parsed = urlsplit(key)
        parts = parsed.path.strip("/").split("/")
        valid = (
            len(parts) == 4
            and parts[3].isdigit()
            and qualified_pr({"url": key, "number": int(parts[3])}, "/".join(parts[:2]))
            is not None
        )
    if not valid:
        raise ProjectionError("value", path)


def project_record(
    name: str, raw: object, *, gaps: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Project only known fields; denied/unsupported values are never accessed."""
    if name not in SCHEMAS:
        raise ProjectionError("schema")
    issues = gaps if gaps is not None else []
    try:
        projected = _record(name, raw, "$" + name, issues, 0, [0])
    except ProjectionError:
        raise
    except Exception:
        raise ProjectionError("source_access", "$unknown") from None
    if len(issues) > 20000:
        raise ProjectionError("overflow", "$coverage.gaps")
    if gaps is None and issues:
        raise ProjectionError("nonexportable", "$" + name)
    return projected


def _owners(rows: list[dict[str, Any]], path: str) -> None:
    owners: dict[tuple[str, str], str] = {}
    for row in rows:
        key = (row["kind"], row["key"])
        if key in owners and owners[key] != row["owner"]:
            raise ProjectionError("conflict", path)
        owners[key] = row["owner"]


def _charge(budget: list[int], amount: int, path: str) -> None:
    budget[0] += amount
    if budget[0] > MAX_BYTES:
        raise ProjectionError("overflow", path)


OUTPUT_FIELDS = frozenset(SCHEMAS["RawItem"]) | frozenset(
    {
        "repos",
        "raw_title",
        "ui",
        "gates",
        "links",
        "issue_no",
        "pr_no",
        "agent",
        "reviewer",
        "history",
        "auto",
        "cost",
        "order",
        "priority_src",
        "your_call",
        "call_kind",
        "serve_te",
        "blocked",
        "dropped",
        "hidden",
        "release_operation",
        "health",
        "release",
        "taken",
        "stage",
        "evidence",
        "child",
        "outcomes",
        "decisions",
    }
)


def project_items(raw: object, gaps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Assembly mapping ingress, projecting one record before retaining it."""
    if not isinstance(raw, Mapping):
        raise ProjectionError("type", "$input.raw_items")
    if len(raw) > 5000:
        raise ProjectionError("overflow", "$input.raw_items")
    result = []
    budget = [0]
    for key in raw:
        if type(key) is not str:
            raise ProjectionError("unknown_field", "$input.raw_items.$unknown")
        result.append(
            _record("RawItem", raw[key], "$input.raw_items[*]", gaps, 0, budget)
        )
    return result


def project_invariants(raw: object, gaps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select only invariant fields from the richer publisher's in-memory rows."""
    if not isinstance(raw, list):
        raise ProjectionError("type", "$expected.invariants")
    if len(raw) > 5000:
        raise ProjectionError("overflow", "$expected.invariants")
    result = []
    budget = [0]
    for row in raw:
        selected = _invariant_fields(row, gaps)
        result.append(
            _record(
                "InvariantRow", selected, "$expected.invariants[*]", gaps, 0, budget
            )
        )
    return result


def _invariant_fields(raw: object, gaps: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ProjectionError("type", "$expected.invariants")
    fields = SCHEMAS["InvariantRow"]
    for key in raw:
        if type(key) is not str:
            raise ProjectionError("unknown_field", "$expected.invariants.$unknown")
        if key in fields:
            continue
        if key not in OUTPUT_FIELDS | DENIED | UNSUPPORTED:
            raise ProjectionError("unknown_field", "$expected.invariants.$unknown")
        if len(gaps) >= 20000:
            raise ProjectionError("overflow", "$coverage.gaps")
        gaps.append(
            gap("outside_increment", "$expected.invariants.$nonexportable", "publish")
        )
    return {key: raw[key] for key in fields if key in raw}
