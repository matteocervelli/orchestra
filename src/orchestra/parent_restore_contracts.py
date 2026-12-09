"""Frozen dry-run contracts and bounded validation; no runtime authority or I/O."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, fields
from enum import StrEnum
from types import UnionType
from typing import Any, Literal, cast, get_args, get_origin, get_type_hints


class Provider(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"
    PI = "pi"


class DeclaredRole(StrEnum):
    PARENT = "parent"
    CHILD = "child"


class DesiredState(StrEnum):
    INTERACTIVE = "interactive"
    UNCHANGED = "unchanged"


class RoleProof(StrEnum):
    PARENT = "parent"
    CHILD = "child"
    UNKNOWN = "unknown"


class SessionState(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    UNKNOWN = "unknown"


class GoalState(StrEnum):
    NONE = "none"
    PAUSED = "paused"
    RUNNING = "running"
    UNKNOWN = "unknown"


class Decision(StrEnum):
    NO_ACTION = "NO_ACTION"
    REJECTED_CHILD = "REJECTED_CHILD"
    UNVERIFIED = "UNVERIFIED"
    REJECTED_CWD = "REJECTED_CWD"
    CONFLICT = "CONFLICT"
    BLOCKED_GOAL_GUARD = "BLOCKED_GOAL_GUARD"
    ATTACH_INTERACTIVE = "ATTACH_INTERACTIVE"
    OPEN_PARENT_CONVERSATION = "OPEN_PARENT_CONVERSATION"


class Reason(StrEnum):
    INVALID_JSON = "INVALID_JSON"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    UNKNOWN_FIELD = "UNKNOWN_FIELD"
    INVALID_FIELD = "INVALID_FIELD"
    DUPLICATE_PARENT = "DUPLICATE_PARENT"
    DUPLICATE_SESSION = "DUPLICATE_SESSION"
    INVALID_SELECTION = "INVALID_SELECTION"
    INVALID_CONTEXT = "INVALID_CONTEXT"
    INVALID_OBSERVATION = "INVALID_OBSERVATION"
    NOT_SELECTED = "NOT_SELECTED"
    UNCHANGED = "UNCHANGED"
    CHILD_SELECTED = "CHILD_SELECTED"
    SNAPSHOT_MISSING = "SNAPSHOT_MISSING"
    CLOCK_DOMAIN_MISMATCH = "CLOCK_DOMAIN_MISMATCH"
    SNAPSHOT_FUTURE = "SNAPSHOT_FUTURE"
    SNAPSHOT_STALE = "SNAPSHOT_STALE"
    INVENTORY_PARTIAL = "INVENTORY_PARTIAL"
    FACTS_MISSING = "FACTS_MISSING"
    ROLE_UNVERIFIED = "ROLE_UNVERIFIED"
    ROLE_CHILD = "ROLE_CHILD"
    CWD_UNVERIFIED = "CWD_UNVERIFIED"
    IDENTITY_CONFLICT = "IDENTITY_CONFLICT"
    SESSION_UNVERIFIED = "SESSION_UNVERIFIED"
    SESSION_ABSENT = "SESSION_ABSENT"
    EXPECTED_BINDING_MISSING = "EXPECTED_BINDING_MISSING"
    GOAL_GUARD = "GOAL_GUARD"
    EXACT_LIVE_MATCH = "EXACT_LIVE_MATCH"
    VERIFIED_ABSENCE = "VERIFIED_ABSENCE"


@dataclass(frozen=True)
class RegistryEntry:
    parent_id: str
    role: DeclaredRole
    provider: Provider
    session_id: str
    cwd: str
    desired_state: DesiredState


@dataclass(frozen=True)
class Registry:
    version: int
    entries: tuple[RegistryEntry, ...]


@dataclass(frozen=True)
class PlanningContext:
    host_id: str
    boot_id: str
    now_ns: int


@dataclass(frozen=True)
class ServerIdentity:
    socket: str
    device: int
    inode: int
    pid: int
    start_ticks: str


@dataclass(frozen=True)
class RuntimeBinding:
    host_id: str
    boot_id: str
    server: ServerIdentity
    window_id: str
    pane_id: str
    pid: int
    start_ticks: str
    parent_id: str
    provider: Provider
    session_id: str
    cwd: str


@dataclass(frozen=True)
class CwdProof:
    requested: str
    canonical: str | None
    is_directory: bool | None
    device: int | None
    inode: int | None


@dataclass(frozen=True)
class SessionFacts:
    parent_id: str
    provider: Provider
    session_id: str
    role: RoleProof
    session_state: SessionState
    goal_state: GoalState
    cwd: CwdProof | None
    expected: RuntimeBinding | None
    current: tuple[RuntimeBinding, ...]


@dataclass(frozen=True)
class ObservationBundle:
    host_id: str
    boot_id: str
    observed_ns: int
    complete: bool
    facts: tuple[SessionFacts, ...]


@dataclass(frozen=True)
class ValidationIssue:
    reason: Reason
    locator: str


@dataclass(frozen=True)
class ValidationFailure:
    errors: tuple[ValidationIssue, ...]


@dataclass(frozen=True)
class AttachIntent:
    provider: Provider
    session_id: str
    binding: RuntimeBinding


@dataclass(frozen=True)
class OpenIntent:
    provider: Provider
    session_id: str
    cwd: str


@dataclass(frozen=True)
class PlanItem:
    parent_id: str
    selected: bool
    decision: Decision
    reasons: tuple[Reason, ...]
    intent: AttachIntent | OpenIntent | None
    goal_state: GoalState
    goal_action: Literal["none"]
    input_action: Literal["none"]


@dataclass(frozen=True)
class DryRunPlan:
    version: Literal[1]
    mode: Literal["dry_run"]
    execution_authorized: Literal[False]
    context: PlanningContext
    registry_digest: str
    observation_digest: str | None
    items: tuple[PlanItem, ...]
    required_operational_gates: tuple[str, ...]


_RECORD_TYPES = (
    RegistryEntry,
    Registry,
    PlanningContext,
    ServerIdentity,
    RuntimeBinding,
    CwdProof,
    SessionFacts,
    ObservationBundle,
    ValidationIssue,
    ValidationFailure,
    AttachIntent,
    OpenIntent,
    PlanItem,
    DryRunPlan,
)
_MISSING = object()


def failure(errors: list[ValidationIssue]) -> ValidationFailure | None:
    ordered = sorted(set(errors), key=lambda issue: (issue.locator, issue.reason.value))
    return ValidationFailure(tuple(ordered[:128])) if ordered else None


def _absolute_path_valid(value: str) -> bool:
    return value == "/" or (
        value.startswith("/")
        and all(part not in {"", ".", ".."} for part in value[1:].split("/"))
    )


def _text_valid(value: str, name: str) -> bool:
    if not 1 <= len(value) <= 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return False
    patterns = {
        "parent_id": r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",
        "start_ticks": r"[0-9]+",
        "window_id": r"@[0-9]+",
        "pane_id": r"%[0-9]+",
    }
    if name in patterns:
        return re.fullmatch(patterns[name], value) is not None
    if name in {"cwd", "socket", "requested", "canonical"}:
        return _absolute_path_valid(value)
    if name in {"host_id", "boot_id", "session_id"}:
        return len(value) <= 256 and value.strip() == value
    return True


def _check_tuple(
    value: object,
    expected: object,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
) -> None:
    args = get_args(expected)
    if type(value) is not tuple or len(value) > 128:
        errors.append(ValidationIssue(reason, path or "$"))
        return
    for index, child in enumerate(value):
        _check(child, args[0], f"{path}[{index}]", reason, errors)


def _check_record(
    value: object,
    expected: type,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
) -> None:
    hints = get_type_hints(expected)
    for field in fields(expected):
        locator = f"{path}.{field.name}" if path else field.name
        _check(
            getattr(value, field.name, _MISSING),
            hints[field.name],
            locator,
            reason,
            errors,
            field.name,
        )


def _check_string(
    value: str,
    name: str,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
) -> None:
    issue = ValidationIssue(Reason.INVALID_FIELD, path or "$")
    if len(value) > 4096:
        errors.append(issue)
        return
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        errors.append(issue)
    else:
        if not _text_valid(value, name):
            errors.append(ValidationIssue(reason, path or "$"))


def _check_int(
    value: int, name: str, path: str, reason: Reason, errors: list[ValidationIssue]
) -> None:
    issue = ValidationIssue(reason, path or "$")
    if value < (1 if name in {"pid", "inode"} else 0):
        errors.append(issue)
    try:
        str(value)
    except ValueError:
        errors.append(issue)


def _check_origin(
    value: object,
    expected: object,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
    name: str,
) -> bool:
    origin = get_origin(expected)
    if origin is UnionType:
        _check_union(value, expected, path, reason, errors, name)
        return True
    if origin is Literal:
        _check_literal(value, expected, path, reason, errors)
        return True
    if origin is tuple:
        _check_tuple(value, expected, path, reason, errors)
        return True
    return False


def _check_union(
    value: object,
    expected: object,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
    name: str,
) -> None:
    match = next(
        (option for option in get_args(expected) if type(value) is option), None
    )
    if match is None:
        errors.append(ValidationIssue(reason, path or "$"))
    else:
        _check(value, match, path, reason, errors, name)


def _check_literal(
    value: object,
    expected: object,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
) -> None:
    if not any(
        type(value) is type(option) and value == option for option in get_args(expected)
    ):
        errors.append(ValidationIssue(reason, path or "$"))


def _check_enum(
    value: object,
    expected: type[StrEnum],
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
) -> None:
    if not any(value is member for member in expected):
        errors.append(ValidationIssue(reason, path or "$"))


def _check_concrete(
    value: object,
    expected: object,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
    name: str,
) -> None:
    if type(value) is not expected:
        errors.append(ValidationIssue(reason, path or "$"))
        return
    if expected in _RECORD_TYPES:
        _check_record(value, expected, path, reason, errors)
        return
    if isinstance(expected, type) and issubclass(expected, StrEnum):
        _check_enum(value, expected, path, reason, errors)
        return
    if type(value) is str:
        _check_string(value, name, path, reason, errors)
    elif type(value) is int:
        _check_int(value, name, path, reason, errors)


def _check(
    value: object,
    expected: object,
    path: str,
    reason: Reason,
    errors: list[ValidationIssue],
    name: str = "",
) -> None:
    if not _check_origin(value, expected, path, reason, errors, name):
        _check_concrete(value, expected, path, reason, errors, name)


def validate_plan_shape(plan: DryRunPlan) -> ValidationFailure | None:
    errors: list[ValidationIssue] = []
    _check(plan, DryRunPlan, "plan", Reason.INVALID_FIELD, errors)
    return failure(errors)


def validate_registry(registry: Registry) -> ValidationFailure | None:
    errors: list[ValidationIssue] = []
    _check(registry, Registry, "", Reason.INVALID_FIELD, errors)
    if errors:
        return failure(errors)
    if registry.version != 1:
        errors.append(ValidationIssue(Reason.UNSUPPORTED_VERSION, "version"))
    parents: set[str] = set()
    sessions: set[tuple[Provider, str]] = set()
    for index, entry in enumerate(registry.entries):
        path = f"entries[{index}]"
        key = (entry.provider, entry.session_id)
        if entry.parent_id in parents:
            errors.append(ValidationIssue(Reason.DUPLICATE_PARENT, path))
        if key in sessions:
            errors.append(ValidationIssue(Reason.DUPLICATE_SESSION, path))
        parents.add(entry.parent_id)
        sessions.add(key)
    return failure(errors)


def _observation_errors(
    bundle: ObservationBundle,
    registry: Registry,
    errors: list[ValidationIssue],
) -> None:
    keys = {(entry.provider, entry.session_id) for entry in registry.entries}
    seen: set[tuple[Provider, str]] = set()
    endpoints: dict[tuple[str, str, ServerIdentity, str], int] = {}
    if sum(len(fact.current) for fact in bundle.facts) > 128:
        errors.append(ValidationIssue(Reason.INVALID_OBSERVATION, "observations.facts"))
    for index, fact in enumerate(bundle.facts):
        path = f"observations.facts[{index}]"
        key = (fact.provider, fact.session_id)
        if key not in keys or key in seen:
            errors.append(ValidationIssue(Reason.INVALID_OBSERVATION, path))
        seen.add(key)
        _check_cwd_evidence(fact, path, errors)
        for binding in fact.current:
            _check_current_binding(
                binding, fact, key, bundle, endpoints, index, path, errors
            )


def _check_cwd_evidence(
    fact: SessionFacts, path: str, errors: list[ValidationIssue]
) -> None:
    if fact.cwd is None:
        return
    evidence = (fact.cwd.canonical, fact.cwd.device, fact.cwd.inode)
    coherent = (
        all(item is not None for item in evidence)
        if fact.cwd.is_directory is True
        else all(item is None for item in evidence)
    )
    if not coherent:
        errors.append(ValidationIssue(Reason.INVALID_OBSERVATION, path + ".cwd"))


def _check_current_binding(
    binding: RuntimeBinding,
    fact: SessionFacts,
    key: tuple[Provider, str],
    bundle: ObservationBundle,
    endpoints: dict[tuple[str, str, ServerIdentity, str], int],
    index: int,
    path: str,
    errors: list[ValidationIssue],
) -> None:
    endpoint = (binding.host_id, binding.boot_id, binding.server, binding.pane_id)
    if endpoints.setdefault(endpoint, index) != index:
        errors.append(ValidationIssue(Reason.INVALID_OBSERVATION, path + ".current"))
    claim = (
        binding.parent_id == fact.parent_id
        or (
            binding.provider,
            binding.session_id,
        )
        == key
    )
    if (binding.host_id, binding.boot_id) != (
        bundle.host_id,
        bundle.boot_id,
    ) or not claim:
        errors.append(ValidationIssue(Reason.INVALID_OBSERVATION, path + ".current"))


def validate_inputs(
    registry: Registry,
    selection: tuple[str, ...],
    bundle: ObservationBundle | None,
    context: PlanningContext,
) -> ValidationFailure | None:
    registry_error = validate_registry(registry)
    errors = list(registry_error.errors) if registry_error else []
    _check(context, PlanningContext, "context", Reason.INVALID_CONTEXT, errors)
    if bundle is not None:
        _check(
            bundle,
            ObservationBundle,
            "observations",
            Reason.INVALID_OBSERVATION,
            errors,
        )
    _check(selection, tuple[str, ...], "selection", Reason.INVALID_SELECTION, errors)
    if errors:
        return failure(errors)
    ids = {entry.parent_id for entry in registry.entries}
    if len(set(selection)) != len(selection) or any(
        item not in ids for item in selection
    ):
        errors.append(ValidationIssue(Reason.INVALID_SELECTION, "selection"))
    if bundle is not None:
        _observation_errors(bundle, registry, errors)
    return failure(errors)


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("non-finite JSON constant")


def _bounded_depth(value: object, depth: int = 1) -> bool:
    if depth > 4:
        return False
    children = (
        value.values()
        if isinstance(value, dict)
        else value
        if isinstance(value, list)
        else ()
    )
    return all(_bounded_depth(child, depth + 1) for child in children)


def _decode_registry_data(raw: bytes) -> object:
    if type(raw) is not bytes or len(raw) > 65536:
        raise ValueError("registry byte bound")
    data: object = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique_pairs,
        parse_constant=_reject_constant,
    )
    if not _bounded_depth(data):
        raise ValueError("registry depth bound")
    return data


def _decode_registry_entry(
    row: object, index: int, errors: list[ValidationIssue]
) -> RegistryEntry | None:
    path = f"entries[{index}]"
    names = {field.name for field in fields(RegistryEntry)}
    if not isinstance(row, dict) or set(row) != names:
        code = (
            Reason.UNKNOWN_FIELD
            if isinstance(row, dict) and set(row) - names
            else Reason.INVALID_FIELD
        )
        errors.append(ValidationIssue(code, path))
        return None
    converted = dict(row)
    for name, enum in (
        ("role", DeclaredRole),
        ("provider", Provider),
        ("desired_state", DesiredState),
    ):
        try:
            converted[name] = enum(row[name])
        except (ValueError, TypeError):
            errors.append(ValidationIssue(Reason.INVALID_FIELD, path + "." + name))
    if any(issue.locator.startswith(path) for issue in errors):
        return None
    return RegistryEntry(**cast(dict[str, Any], converted))


def decode_registry(raw: bytes) -> Registry | ValidationFailure:
    try:
        data = _decode_registry_data(raw)
    except (ValueError, RecursionError):
        return ValidationFailure((ValidationIssue(Reason.INVALID_JSON, "$"),))
    errors: list[ValidationIssue] = []
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return ValidationFailure((ValidationIssue(Reason.INVALID_FIELD, "$"),))
    if set(data) - {"version", "entries"}:
        errors.append(ValidationIssue(Reason.UNKNOWN_FIELD, "$"))
    entries: list[RegistryEntry] = []
    for index, row in enumerate(data["entries"][:129]):
        entry = _decode_registry_entry(row, index, errors)
        if entry is not None:
            entries.append(entry)
    if len(data["entries"]) > 128:
        errors.append(ValidationIssue(Reason.INVALID_FIELD, "entries"))
    registry = Registry(cast(int, data.get("version")), tuple(entries))
    invalid = validate_registry(registry)
    if invalid:
        errors.extend(invalid.errors)
    return failure(errors) or registry
