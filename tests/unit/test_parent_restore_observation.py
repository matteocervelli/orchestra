"""Synthetic acquisition through real planner/renderer, without plan mocks."""

from __future__ import annotations

import copy
import json
import socket
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_codex_observation import Channel, ready

from orchestra import parent_restore as r
from orchestra.parent_restore_observation import (
    Enrollment,
    HostFact,
    HostSnapshot,
    acquire_observations,
)


def registry() -> r.Registry:
    return r.Registry(
        1,
        (
            r.RegistryEntry(
                "parent-r",
                r.DeclaredRole.PARENT,
                r.Provider.CODEX,
                "thread-r",
                "/synthetic/project",
                r.DesiredState.INTERACTIVE,
            ),
        ),
    )


def binding() -> r.RuntimeBinding:
    return r.RuntimeBinding(
        "host",
        "boot",
        r.ServerIdentity("/synthetic/tmux.sock", 1, 2, 30, "40"),
        "@1",
        "%2",
        50,
        "60",
        "parent-r",
        r.Provider.CODEX,
        "thread-r",
        "/synthetic/project",
    )


def snapshot() -> HostSnapshot:
    fact = HostFact(
        Enrollment(
            "parent-r",
            r.Provider.CODEX,
            "thread-r",
            "/synthetic/project",
            r.RoleProof.PARENT,
        ),
        r.CwdProof("/synthetic/project", "/synthetic/project", True, 1, 2),
        None,
        (),
    )
    return HostSnapshot(
        r.PlanningContext("host", "boot", 0),
        0,
        ((r.Provider.CODEX, "thread-r"),),
        (),
        True,
        (fact,),
    )


class Source:
    def __init__(
        self, before: HostSnapshot | None = None, after: HostSnapshot | None = None
    ) -> None:
        self.before = before or snapshot()
        self.after = after or self.before
        self.calls = 0

    def capture(self, records: r.Registry, deadline_ns: int) -> HostSnapshot:
        self.calls += 1
        return self.before if self.calls == 1 else self.after


def collect(
    source: Source | None = None, channel: Channel | None = None
) -> tuple[Any, r.DryRunPlan, Channel]:
    initial, session = ready()
    if channel is None:
        channel = initial
    else:
        # Each channel starts a fresh actual protocol session including handshake.
        from orchestra.codex_observation import CodexProtocolSession

        session = CodexProtocolSession(channel, lambda: 0)
        session.initialize({}, 10_000_000_000)
    result = acquire_observations(
        registry(),
        ("parent-r",),
        snapshot_source=source or Source(),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", 0),
    )
    plan = r.plan_restore(registry(), ("parent-r",), result.bundle, result.context)
    assert isinstance(plan, r.DryRunPlan)
    encoded = json.loads(r.plan_to_json(plan))
    assert not encoded["execution_authorized"]
    assert (
        encoded["items"][0]["goal_action"]
        == encoded["items"][0]["input_action"]
        == "none"
    )
    return result, plan, channel


def test_real_acquisitor_paused_goal_blocks_open() -> None:
    source = Source()
    original = copy.deepcopy(source.before)
    result, plan, channel = collect(source)
    assert plan.items[0].decision is r.Decision.BLOCKED_GOAL_GUARD
    assert result.bundle.facts[0].session_state is r.SessionState.PRESENT
    assert result.bundle.facts[0].goal_state is r.GoalState.PAUSED
    assert source.calls == 2 and source.before == original
    assert [m["method"] for m in channel.sent] == [
        "initialize",
        "initialized",
        "thread/read",
        "thread/goal/get",
        "thread/read",
    ]
    assert all(
        m["params"]["includeTurns"] is False
        for m in channel.sent
        if m["method"] == "thread/read"
    )
    assert "PRIVATE" not in repr(result) + repr(plan)


def test_read_error_is_unknown_not_goal_none() -> None:
    channel = Channel()
    original = channel.handler
    channel.handler = lambda m: (
        {"error": {"code": -32600, "message": "PRIVATE_ERROR"}}
        if m["method"] == "thread/read"
        else original(m)
    )
    result, plan, _ = collect(channel=channel)
    assert result.bundle.facts[0].session_state is r.SessionState.UNKNOWN
    assert result.bundle.facts[0].goal_state is r.GoalState.UNKNOWN
    assert plan.items[0].decision is r.Decision.UNVERIFIED
    assert plan.items[0].intent is None


def test_only_synthetic_positive_none_reaches_dry_run_open() -> None:
    channel = Channel()
    original = channel.handler
    channel.handler = lambda m: (
        {"result": {"goal": None}} if m["method"] == "thread/goal/get" else original(m)
    )
    result, plan, _ = collect(channel=channel)
    assert result.bundle.complete
    assert plan.items[0].decision is r.Decision.OPEN_PARENT_CONVERSATION
    assert not plan.execution_authorized


def test_exact_live_paused_only_attaches() -> None:
    snap = snapshot()
    live = binding()
    snap = replace(
        snap,
        facts=(replace(snap.facts[0], expected=live, current=(live,)),),
        server_scope=(live.server,),
    )
    _, plan, _ = collect(Source(snap))
    assert plan.items[0].decision is r.Decision.ATTACH_INTERACTIVE
    assert plan.items[0].goal_state is r.GoalState.PAUSED


def test_stable_mismatch_is_conflict_never_absence() -> None:
    snap = snapshot()
    live = binding()
    snap = replace(
        snap,
        facts=(
            replace(
                snap.facts[0], expected=live, current=(replace(live, start_ticks="61"),)
            ),
        ),
        server_scope=(live.server,),
    )
    _, plan, _ = collect(Source(snap))
    assert plan.items[0].decision is r.Decision.CONFLICT


@pytest.mark.parametrize("role", [r.RoleProof.UNKNOWN, r.RoleProof.CHILD])
def test_role_proof_required_before_rpc(role: r.RoleProof) -> None:
    snap = snapshot()
    snap = replace(
        snap,
        facts=(
            replace(
                snap.facts[0], enrollment=replace(snap.facts[0].enrollment, role=role)
            ),
        ),
    )
    _, plan, channel = collect(Source(snap))
    assert plan.items[0].intent is None
    assert len(channel.sent) == 2


def test_declared_child_never_receives_metadata_rpc() -> None:
    records = registry()
    records = replace(
        records,
        entries=(replace(records.entries[0], role=r.DeclaredRole.CHILD),),
    )
    channel, session = ready()
    result = acquire_observations(
        records,
        ("parent-r",),
        snapshot_source=Source(),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", 0),
    )
    assert result.bundle is not None
    assert result.bundle.facts[0].session_state is r.SessionState.UNKNOWN
    assert [message["method"] for message in channel.sent] == [
        "initialize",
        "initialized",
    ]


@pytest.mark.parametrize(
    "changed", ["boot", "inode", "role", "scope", "complete", "process"]
)
def test_revalidation_changes_invalidate_freshness(changed: str) -> None:
    snap = snapshot()
    after = snap
    if changed == "boot":
        after = replace(snap, context=replace(snap.context, boot_id="other"))
    elif changed == "inode":
        after = replace(
            snap,
            facts=(replace(snap.facts[0], cwd=replace(snap.facts[0].cwd, inode=3)),),
        )
    elif changed == "role":
        after = replace(
            snap,
            facts=(
                replace(
                    snap.facts[0],
                    enrollment=replace(
                        snap.facts[0].enrollment, role=r.RoleProof.UNKNOWN
                    ),
                ),
            ),
        )
    elif changed == "scope":
        after = replace(snap, covered_keys=())
    elif changed == "complete":
        after = replace(snap, complete=False)
    else:
        after = replace(
            snap,
            facts=(replace(snap.facts[0], current=(binding(),)),),
            server_scope=(binding().server,),
        )
    result, plan, _ = collect(Source(snap, after))
    assert result.bundle is None or not result.bundle.complete
    assert plan.items[0].intent is None
    assert "PRIVATE" not in repr(result.diagnostics)


@pytest.mark.parametrize(
    "broken", ["partial", "missing_keys", "missing_cwd", "wrong_domain"]
)
def test_snapshot_limitations_are_not_certified(broken: str) -> None:
    snap = snapshot()
    if broken == "partial":
        snap = replace(snap, complete=False)
    elif broken == "missing_keys":
        snap = replace(snap, covered_keys=())
    elif broken == "missing_cwd":
        snap = replace(snap, facts=(replace(snap.facts[0], cwd=None),))
    else:
        snap = replace(snap, context=replace(snap.context, host_id="other"))
    _, plan, _ = collect(Source(snap))
    assert plan.items[0].intent is None


def test_late_reply_on_second_acquisition_never_creates_none() -> None:
    channel, session = ready()
    kwargs = dict(
        snapshot_source=Source(),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", 0),
    )
    first = acquire_observations(registry(), ("parent-r",), **kwargs)
    assert first.bundle.facts[0].goal_state is r.GoalState.PAUSED
    channel.queue({"id": 3, "result": {"goal": None}})
    second = acquire_observations(registry(), ("parent-r",), **kwargs)
    plan = r.plan_restore(registry(), ("parent-r",), second.bundle, second.context)
    assert isinstance(plan, r.DryRunPlan)
    assert plan.items[0].intent is None
    assert not session.valid
    assert "PRIVATE" not in repr(second.diagnostics)


def test_empty_selection_never_acquires() -> None:
    class Forbidden:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError("unexpected acquisition")

    result = acquire_observations(
        registry(),
        (),
        snapshot_source=Forbidden(),
        codex_session=Forbidden(),
        clock=lambda: r.PlanningContext("host", "boot", 0),
    )
    plan = r.plan_restore(registry(), (), result.bundle, result.context)
    assert isinstance(plan, r.DryRunPlan)
    assert plan.items[0].decision is r.Decision.NO_ACTION


def test_acquisition_uses_only_injected_io(monkeypatch: pytest.MonkeyPatch) -> None:
    _, session = ready()  # Explicit package resource reads occur before the guard.

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("runtime forbidden")

    with monkeypatch.context() as guard:
        guard.setattr(subprocess, "Popen", forbidden)
        guard.setattr(socket, "socket", forbidden)
        guard.setattr(Path, "read_bytes", forbidden)
        guard.setattr(Path, "read_text", forbidden)
        result = acquire_observations(
            registry(),
            ("parent-r",),
            snapshot_source=Source(),
            codex_session=session,
            clock=lambda: r.PlanningContext("host", "boot", 0),
        )
        plan = r.plan_restore(registry(), ("parent-r",), result.bundle, result.context)
    assert isinstance(plan, r.DryRunPlan)
    assert plan.items[0].decision is r.Decision.BLOCKED_GOAL_GUARD


@pytest.mark.parametrize("broken", ["wire_enum", "invalid_unused_server"])
def test_scope_records_cannot_bypass_exact_types(broken: str) -> None:
    snap = snapshot()
    if broken == "wire_enum":
        snap = replace(snap, covered_keys=(("codex", "thread-r"),))
    else:
        snap = replace(
            snap, server_scope=(r.ServerIdentity("relative", 1, 2, True, "not-ticks"),)
        )
    result, plan, _ = collect(Source(snap))
    assert result.bundle is None
    assert plan.items[0].intent is None


def test_failed_acquisition_returns_final_context_not_initial_time() -> None:
    _, session = ready()
    times = iter([0, 5_000_000_000])

    class BrokenSource(Source):
        def capture(self, records: r.Registry, deadline_ns: int) -> HostSnapshot:
            raise ValueError("PRIVATE_HOST_ERROR")

    result = acquire_observations(
        registry(),
        ("parent-r",),
        snapshot_source=BrokenSource(),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", next(times)),
    )
    assert result.context.now_ns == 5_000_000_000
    assert "PRIVATE" not in repr(result)


@pytest.mark.parametrize("future", ["observed", "snapshot_clock"])
def test_snapshot_future_timestamp_is_not_freshened(future: str) -> None:
    snap = snapshot()
    if future == "observed":
        snap = replace(snap, observed_ns=1)
    else:
        snap = replace(snap, context=replace(snap.context, now_ns=1))
    channel = Channel()
    original = channel.handler
    channel.handler = lambda m: (
        {"result": {"goal": None}} if m["method"] == "thread/goal/get" else original(m)
    )
    result, plan, _ = collect(Source(snap), channel)
    assert result.bundle is None or not result.bundle.complete
    assert plan.items[0].intent is None


def test_module_import_bodies_are_inert(monkeypatch: pytest.MonkeyPatch) -> None:
    import ast
    import builtins
    import io

    from orchestra import codex_observation as c
    from orchestra import parent_restore_observation as a

    compiled = [
        (
            module.__name__,
            compile(
                ast.parse(Path(module.__file__).read_text()),
                "<synthetic-import>",
                "exec",
            ),
        )
        for module in (c, a)
    ]

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("import tried I/O")

    with monkeypatch.context() as guard:
        guard.setattr(builtins, "open", forbidden)
        guard.setattr(io, "open", forbidden)
        guard.setattr(subprocess, "Popen", forbidden)
        guard.setattr(socket, "socket", forbidden)
        for name, code in compiled:
            exec(code, {"__name__": name})


def test_cross_fact_physical_pane_collision_cannot_be_certified() -> None:
    snap = snapshot()
    first_binding = binding()
    first = replace(snap.facts[0], expected=first_binding, current=(first_binding,))
    second_binding = replace(
        first_binding, parent_id="parent-other", session_id="thread-other"
    )
    second = replace(
        first,
        enrollment=replace(
            first.enrollment, parent_id="parent-other", session_id="thread-other"
        ),
        expected=second_binding,
        current=(second_binding,),
    )
    snap = replace(
        snap,
        facts=(first, second),
        covered_keys=(*snap.covered_keys, (r.Provider.CODEX, "thread-other")),
        server_scope=(first_binding.server,),
    )
    records = registry()
    records = replace(
        records,
        entries=(
            *records.entries,
            replace(
                records.entries[0], parent_id="parent-other", session_id="thread-other"
            ),
        ),
    )
    _, session = ready()
    result = acquire_observations(
        records,
        ("parent-r",),
        snapshot_source=Source(snap),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", 0),
    )
    plan = r.plan_restore(records, ("parent-r",), result.bundle, result.context)
    assert isinstance(plan, r.DryRunPlan)
    assert all(item.intent is None for item in plan.items)


def test_same_generation_two_acquisitions_preserve_fresh_paused_fact() -> None:
    channel, session = ready()
    first = acquire_observations(
        registry(),
        ("parent-r",),
        snapshot_source=Source(),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", 0),
    )
    second = acquire_observations(
        registry(),
        ("parent-r",),
        snapshot_source=Source(
            replace(snapshot(), context=r.PlanningContext("host", "boot", 1))
        ),
        codex_session=session,
        clock=lambda: r.PlanningContext("host", "boot", 1),
    )
    assert (
        first.bundle.facts[0].goal_state
        is second.bundle.facts[0].goal_state
        is r.GoalState.PAUSED
    )
    assert second.bundle.observed_ns == 0  # Oldest evidence is never freshened.
    assert [m["id"] for m in channel.sent if "id" in m] == list(range(1, 8))


class BoundaryForbidden:
    """Any snapshot/channel access at the initial boundary is a test failure."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("initial clock boundary touched acquisition")


def test_b1_raw_clock_exception_is_fixed_and_redacted() -> None:
    import traceback

    from orchestra.codex_observation import ObservationError

    def broken_clock() -> r.PlanningContext:
        raise ValueError("SYNTHETIC_PRIVATE_CLOCK_SENTINEL")

    with pytest.raises(ObservationError) as raised:
        acquire_observations(
            r.Registry(1, ()),
            (),
            snapshot_source=BoundaryForbidden(),
            codex_session=BoundaryForbidden(),
            clock=broken_clock,
        )
    assert type(raised.value) is ObservationError
    assert raised.value.args == ("clock_invalid",)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    assert "SYNTHETIC_PRIVATE_CLOCK_SENTINEL" not in "".join(
        traceback.format_exception(raised.value)
    )


@pytest.mark.parametrize(
    "value",
    [
        {"synthetic_private_field": "SYNTHETIC_CLOCK_PAYLOAD"},
        r.PlanningContext("host", "boot", True),
        r.PlanningContext("host", "boot", -1),
        r.PlanningContext(" PRIVATE_HOST ", "boot", 0),
        object.__new__(r.PlanningContext),
        None,
    ],
)
def test_b1_invalid_initial_context_is_never_returned(value: Any) -> None:
    from orchestra.codex_observation import ObservationError

    with pytest.raises(ObservationError) as raised:
        acquire_observations(
            r.Registry(1, ()),
            (),
            snapshot_source=BoundaryForbidden(),
            codex_session=BoundaryForbidden(),
            clock=lambda: value,
        )
    assert type(raised.value) is ObservationError
    assert raised.value.args == ("clock_invalid",)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_b1_context_getter_exception_is_also_protected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import traceback

    from orchestra.codex_observation import ObservationError

    context = r.PlanningContext("host", "boot", 0)

    def broken_getter(self: object) -> int:
        raise RuntimeError("SYNTHETIC_PRIVATE_GETTER_SENTINEL")

    with monkeypatch.context() as guard:
        guard.setattr(
            r.PlanningContext, "now_ns", property(broken_getter), raising=False
        )
        with pytest.raises(ObservationError) as raised:
            acquire_observations(
                r.Registry(1, ()),
                (),
                snapshot_source=BoundaryForbidden(),
                codex_session=BoundaryForbidden(),
                clock=lambda: context,
            )
        assert raised.value.args == ("clock_invalid",)
        assert raised.value.__cause__ is None and raised.value.__suppress_context__
        assert "SYNTHETIC_PRIVATE_GETTER_SENTINEL" not in "".join(
            traceback.format_exception(raised.value)
        )


@pytest.mark.parametrize("bad_registry", [True, False])
def test_b1_valid_context_with_invalid_inputs_is_preserved(bad_registry: bool) -> None:
    context = r.PlanningContext("host", "boot", 42)
    records: Any = {"PRIVATE_REGISTRY": "PRIVATE"} if bad_registry else registry()
    selected = () if bad_registry else ("unregistered",)
    result = acquire_observations(
        records,
        selected,
        snapshot_source=BoundaryForbidden(),
        codex_session=BoundaryForbidden(),
        clock=lambda: context,
    )
    assert result.context is context
    assert result.bundle is None and result.diagnostics == ("invalid_inputs",)
    assert "PRIVATE" not in repr(result)
