"""Explicit observation acquisition using injected owner/host and Codex authority.

No state discovery, process, environment, filesystem or provider bootstrap.
Frozen records describe trusted caller capabilities, not user-submitted proofs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from orchestra.codex_observation import CodexProtocolSession, ObservationError
from orchestra.parent_restore_contracts import (
    CwdProof,
    DeclaredRole,
    GoalState,
    ObservationBundle,
    PlanningContext,
    Provider,
    Registry,
    RoleProof,
    RuntimeBinding,
    ServerIdentity,
    SessionFacts,
    SessionState,
    validate_inputs,
)


@dataclass(frozen=True)
class Enrollment:
    parent_id: str
    provider: Provider
    session_id: str
    cwd: str
    role: RoleProof


@dataclass(frozen=True)
class HostFact:
    enrollment: Enrollment
    cwd: CwdProof | None
    expected: RuntimeBinding | None
    current: tuple[RuntimeBinding, ...]


@dataclass(frozen=True)
class HostSnapshot:
    context: PlanningContext
    observed_ns: int
    covered_keys: tuple[tuple[Provider, str], ...]
    server_scope: tuple[ServerIdentity, ...]
    complete: bool
    facts: tuple[HostFact, ...]


class SnapshotSource(Protocol):
    def capture(self, registry: Registry, deadline_ns: int) -> HostSnapshot: ...


@dataclass(frozen=True)
class AcquisitionResult:
    bundle: ObservationBundle | None
    context: PlanningContext
    diagnostics: tuple[str, ...]


def _unknown(fact: HostFact) -> SessionFacts:
    e = fact.enrollment
    return SessionFacts(
        e.parent_id,
        e.provider,
        e.session_id,
        e.role,
        SessionState.UNKNOWN,
        GoalState.UNKNOWN,
        fact.cwd,
        fact.expected,
        fact.current,
    )


def _server_numbers_valid(server: ServerIdentity) -> bool:
    return not any(
        type(number) is not int or number < lower
        for number, lower in ((server.device, 0), (server.inode, 1), (server.pid, 1))
    )


def _server_path_valid(path: str) -> bool:
    return (
        0 < len(path) <= 4096
        and path.startswith("/")
        and not any(ord(char) < 32 or ord(char) == 127 for char in path)
        and (path == "/" or all(p not in {"", ".", ".."} for p in path[1:].split("/")))
    )


def _server_valid(server: ServerIdentity) -> bool:
    """The snapshot's extra scope entries also obey the existing server contract."""
    if type(server) is not ServerIdentity:
        return False
    if not _server_numbers_valid(server):
        return False
    path, ticks = server.socket, server.start_ticks
    if type(path) is not str or type(ticks) is not str:
        return False
    path.encode("utf-8")
    return (
        _server_path_valid(path)
        and 0 < len(ticks) <= 4096
        and ticks.isascii()
        and ticks.isdecimal()
    )


def _validate_snapshot_shape(snapshot: HostSnapshot) -> None:
    if type(snapshot) is not HostSnapshot or not _snapshot_fields_valid(snapshot):
        raise ObservationError("snapshot_invalid")
    for fact in snapshot.facts:
        if type(fact) is not HostFact or type(fact.enrollment) is not Enrollment:
            raise ObservationError("snapshot_invalid")


def _snapshot_fields_valid(snapshot: HostSnapshot) -> bool:
    collections = (
        (snapshot.covered_keys, 128),
        (snapshot.server_scope, 128),
        (snapshot.facts, 128),
    )
    return type(snapshot.complete) is bool and all(
        type(items) is tuple and len(items) <= limit for items, limit in collections
    )


def _covered_keys(
    snapshot: HostSnapshot, registry: Registry
) -> tuple[set[tuple[Provider, str]], set[tuple[Provider, str]]]:
    keys = {(entry.provider, entry.session_id) for entry in registry.entries}
    if any(
        type(key) is not tuple
        or len(key) != 2
        or type(key[0]) is not Provider
        or type(key[1]) is not str
        for key in snapshot.covered_keys
    ):
        raise ObservationError("snapshot_invalid")
    covered = set(snapshot.covered_keys)
    if len(covered) != len(snapshot.covered_keys) or not covered <= keys:
        raise ObservationError("snapshot_invalid")
    return keys, covered


def _validate_server_scope(snapshot: HostSnapshot) -> None:
    if any(not _server_valid(server) for server in snapshot.server_scope):
        raise ObservationError("snapshot_invalid")
    if len(set(snapshot.server_scope)) != len(snapshot.server_scope):
        raise ObservationError("snapshot_invalid")


def _validate_bundle_evidence(
    snapshot: HostSnapshot,
    registry: Registry,
    result: ObservationBundle,
    covered: set[tuple[Provider, str]],
) -> None:
    if validate_inputs(registry, (), result, snapshot.context) is not None:
        raise ObservationError("snapshot_invalid")
    if snapshot.observed_ns > snapshot.context.now_ns:
        raise ObservationError("snapshot_future")
    facts = {(fact.provider, fact.session_id) for fact in result.facts}
    if not facts <= covered:
        raise ObservationError("snapshot_invalid")
    servers = {binding.server for fact in result.facts for binding in fact.current}
    if not servers <= set(snapshot.server_scope):
        raise ObservationError("snapshot_invalid")


def _validate_enrollments(snapshot: HostSnapshot, registry: Registry) -> None:
    for fact in snapshot.facts:
        enrollment = fact.enrollment
        entry = next(
            item
            for item in registry.entries
            if (item.provider, item.session_id)
            == (enrollment.provider, enrollment.session_id)
        )
        if enrollment.cwd != entry.cwd:
            raise ObservationError("snapshot_invalid")


def _bundle(snapshot: HostSnapshot, registry: Registry) -> ObservationBundle:
    """Validate injected records as strictly as ordinary planner input."""
    _validate_snapshot_shape(snapshot)
    keys, covered = _covered_keys(snapshot, registry)
    _validate_server_scope(snapshot)
    result = ObservationBundle(
        snapshot.context.host_id,
        snapshot.context.boot_id,
        snapshot.observed_ns,
        snapshot.complete and covered == keys,
        tuple(_unknown(f) for f in snapshot.facts),
    )
    _validate_bundle_evidence(snapshot, registry, result, covered)
    _validate_enrollments(snapshot, registry)
    return result


def _stable(before: HostSnapshot, after: HostSnapshot) -> bool:
    return (
        (before.context.host_id, before.context.boot_id)
        == (after.context.host_id, after.context.boot_id)
        and before.facts == after.facts
        and before.covered_keys == after.covered_keys
        and before.server_scope == after.server_scope
        and before.complete == after.complete
    )


def _clock_context(clock: Callable[[], PlanningContext]) -> PlanningContext:
    """Validate clock authority independently of caller registry/selection."""
    try:
        context = clock()
        invalid = validate_inputs(Registry(1, ()), (), None, context)
    except Exception:
        raise ObservationError("clock_invalid") from None
    if invalid is not None:
        raise ObservationError("clock_invalid") from None
    return context


def _observe_selected(
    before: HostSnapshot,
    bundle: ObservationBundle,
    registry: Registry,
    selected: frozenset[str],
    codex_session: CodexProtocolSession,
    lease: object,
    deadline: int,
) -> tuple[SessionFacts, ...]:
    facts: list[SessionFacts] = []
    for host_fact, fact in zip(before.facts, bundle.facts, strict=True):
        enrollment = host_fact.enrollment
        entry = next(
            item
            for item in registry.entries
            if (item.provider, item.session_id)
            == (enrollment.provider, enrollment.session_id)
        )
        observable = (
            entry.role is DeclaredRole.PARENT
            and enrollment.parent_id == entry.parent_id
            and enrollment.parent_id in selected
            and enrollment.role is RoleProof.PARENT
            and enrollment.provider is Provider.CODEX
        )
        if observable:
            session_state, goal_state = codex_session.observe(
                lease, enrollment.session_id, enrollment.cwd, deadline
            )
            fact = replace(fact, session_state=session_state, goal_state=goal_state)
        facts.append(fact)
    return tuple(facts)


def _validate_capture_stability(
    before: HostSnapshot,
    after: HostSnapshot,
    initial: PlanningContext,
    final: PlanningContext,
    deadline: int,
) -> None:
    invalid = (
        not _stable(before, after)
        or (final.host_id, final.boot_id) != (initial.host_id, initial.boot_id)
        or final.now_ns < initial.now_ns
        or after.context.now_ns < before.context.now_ns
        or final.now_ns < after.context.now_ns
        or final.now_ns >= deadline
    )
    if invalid:
        raise ObservationError("snapshot_changed")


def _degraded_bundle(bundle: ObservationBundle | None) -> ObservationBundle | None:
    if bundle is None:
        return None
    return replace(
        bundle,
        complete=False,
        facts=tuple(
            replace(
                fact,
                session_state=SessionState.UNKNOWN,
                goal_state=GoalState.UNKNOWN,
            )
            for fact in bundle.facts
        ),
    )


def _final_context_or(
    clock: Callable[[], PlanningContext], fallback: PlanningContext
) -> PlanningContext:
    try:
        return _clock_context(clock)
    except ObservationError:
        return fallback


def _codex_allowlist(registry: Registry, selected: frozenset[str]) -> frozenset[str]:
    return frozenset(
        entry.session_id
        for entry in registry.entries
        if entry.role is DeclaredRole.PARENT
        and entry.provider is Provider.CODEX
        and entry.parent_id in selected
    )


def acquire_observations(
    registry: Registry,
    selected_parent_ids: tuple[str, ...],
    *,
    snapshot_source: SnapshotSource,
    codex_session: CodexProtocolSession,
    clock: Callable[[], PlanningContext],
) -> AcquisitionResult:
    """One bounded collection, followed by the caller's existing dry-run planner.

    Raw metadata is transient. No diagnostic contains a provider ID or payload.
    The actual truth and completeness of snapshots remain the owner's authority.
    """
    context = _clock_context(clock)
    try:
        inputs_valid = (
            validate_inputs(registry, selected_parent_ids, None, context) is None
        )
    except Exception:
        inputs_valid = False
    if not inputs_valid:
        return AcquisitionResult(None, context, ("invalid_inputs",))
    if not selected_parent_ids:
        return AcquisitionResult(None, context, ())
    deadline = context.now_ns + 10_000_000_000
    selected = frozenset(selected_parent_ids)
    allowed = _codex_allowlist(registry, selected)
    bundle: ObservationBundle | None = None
    try:
        with codex_session.acquire(allowed, deadline) as lease:
            before = snapshot_source.capture(registry, deadline)
            bundle = _bundle(before, registry)
            if (before.context.host_id, before.context.boot_id) != (
                context.host_id,
                context.boot_id,
            ):
                raise ObservationError("snapshot_domain")
            if not context.now_ns <= before.context.now_ns < deadline:
                raise ObservationError("snapshot_clock")
            facts = _observe_selected(
                before,
                bundle,
                registry,
                selected,
                codex_session,
                lease,
                deadline,
            )
            after = snapshot_source.capture(registry, deadline)
            _bundle(after, registry)
            final = _clock_context(clock)
            _validate_capture_stability(before, after, context, final, deadline)
            bundle = replace(
                bundle,
                observed_ns=min(context.now_ns, before.observed_ns),
                facts=facts,
            )
        return AcquisitionResult(bundle, final, ())
    except Exception:
        # No raw exceptions, host metadata, or provider messages cross this boundary.
        bundle = _degraded_bundle(bundle)
        final = _final_context_or(clock, context)
        return AcquisitionResult(bundle, final, ("acquisition_unavailable",))
