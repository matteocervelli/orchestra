from __future__ import annotations

import json
from dataclasses import FrozenInstanceError, replace
from typing import Any, cast

import pytest

from orchestra import parent_restore as restore


def entry_wire(**changes: object) -> dict[str, object]:
    return {
        "parent_id": "parent-demo",
        "role": "parent",
        "provider": "codex",
        "session_id": "synthetic opaque; $(data)",
        "cwd": "/synthetic/project",
        "desired_state": "interactive",
        **changes,
    }


def decode(*entries: dict[str, object]) -> restore.Registry | restore.ValidationFailure:
    return restore.decode_registry(
        json.dumps({"version": 1, "entries": entries}).encode()
    )


def registry() -> restore.Registry:
    result = decode(entry_wire())
    assert isinstance(result, restore.Registry)
    return result


def test_minimal_registry_is_frozen_and_preserves_opaque_identity() -> None:
    result = registry()
    assert result.entries[0].provider is restore.Provider.CODEX
    assert result.entries[0].session_id == "synthetic opaque; $(data)"
    assert isinstance(result.entries, tuple)
    with pytest.raises(FrozenInstanceError):
        result.version = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    "raw",
    [
        b"not-json",
        b"\xff",
        b'{"version":1,"version":1,"entries":[]}',
        b'{"version":1,"entries":NaN}',
        b"[" * 5000,
        b" " * (65536 + 1),
    ],
)
def test_invalid_json_is_bounded_and_has_safe_structured_errors(raw: bytes) -> None:
    failure = restore.decode_registry(raw)
    assert isinstance(failure, restore.ValidationFailure)
    assert failure.errors[0].reason is restore.Reason.INVALID_JSON
    assert failure.errors[0].locator == "$"


@pytest.mark.parametrize(
    "field,value",
    [
        ("parent_id", "../escape"),
        ("role", "unknown"),
        ("provider", "codexdanger"),
        ("session_id", " leading"),
        ("session_id", "bad\x00id"),
        ("session_id", "\ud800"),
        ("cwd", "relative"),
        ("cwd", "/a/../b"),
        ("cwd", "/a//b"),
        ("cwd", "/a/"),
        ("desired_state", "resume"),
    ],
)
def test_invalid_registry_fields_never_echo_values(field: str, value: object) -> None:
    failure = decode(entry_wire(**{field: value}))
    assert isinstance(failure, restore.ValidationFailure)
    assert restore.Reason.INVALID_FIELD in {issue.reason for issue in failure.errors}
    assert all(issue.locator.startswith("entries[0]") for issue in failure.errors)
    assert repr(value) not in repr(failure)


def test_unknown_fields_are_refused_without_echoing_their_name_or_value() -> None:
    failure = decode(entry_wire(**{"never-echo-unknown-name": "never-echo-payload"}))
    assert isinstance(failure, restore.ValidationFailure)
    assert failure.errors[0].reason is restore.Reason.UNKNOWN_FIELD
    assert "never-echo" not in repr(failure)


@pytest.mark.parametrize("version", [True, 1.0, "1", 2])
def test_version_is_an_exact_supported_integer(version: object) -> None:
    result = restore.decode_registry(
        json.dumps({"version": version, "entries": []}).encode()
    )
    assert isinstance(result, restore.ValidationFailure)
    expected = (
        restore.Reason.UNSUPPORTED_VERSION
        if type(version) is int
        else restore.Reason.INVALID_FIELD
    )
    assert result.errors[0].reason is expected


def test_duplicate_sessions_reject_batch_even_with_different_labels() -> None:
    failure = decode(entry_wire(), entry_wire(parent_id="different-parent"))
    assert isinstance(failure, restore.ValidationFailure)
    assert restore.Reason.DUPLICATE_SESSION in {
        issue.reason for issue in failure.errors
    }


def test_provider_namespaces_and_registry_entry_limit() -> None:
    assert isinstance(
        decode(entry_wire(), entry_wire(parent_id="other", provider="pi")),
        restore.Registry,
    )
    result = decode(
        *(entry_wire(parent_id=f"p{i}", session_id=f"s{i}") for i in range(129))
    )
    assert isinstance(result, restore.ValidationFailure)


@pytest.mark.parametrize("mutation", ["surrogate", "mutable", "enum", "version"])
def test_direct_registry_records_cannot_bypass_validation(mutation: str) -> None:
    record = registry()
    if mutation == "surrogate":
        record = replace(
            record, entries=(replace(record.entries[0], session_id="\ud800"),)
        )
    elif mutation == "mutable":
        record = replace(record, entries=list(record.entries))  # type: ignore[arg-type]
    elif mutation == "enum":
        record = replace(
            record,
            entries=(replace(record.entries[0], provider="codex"),),  # type: ignore[arg-type]
        )
    else:
        record = replace(record, version=True)
    result = restore.plan_restore(
        record, (), None, restore.PlanningContext("host-demo", "boot-demo", 10)
    )
    assert isinstance(result, restore.ValidationFailure)
    assert restore.Reason.INVALID_FIELD in {issue.reason for issue in result.errors}


def test_valid_json_depth_and_exact_wire_entry_bounds() -> None:
    body = b'{"version":1,"entries":[]}'
    assert isinstance(
        restore.decode_registry(body + b" " * (65536 - len(body))), restore.Registry
    )
    assert isinstance(
        restore.decode_registry(body + b" " * (65537 - len(body))),
        restore.ValidationFailure,
    )
    deep = json.dumps({"version": 1, "entries": [], "extra": [[[[[]]]]]}).encode()
    result = restore.decode_registry(deep)
    assert isinstance(result, restore.ValidationFailure)
    assert result.errors[0].reason is restore.Reason.INVALID_JSON
    assert isinstance(
        decode(
            *(entry_wire(parent_id=f"p{i}", session_id=f"s{i}") for i in range(128))
        ),
        restore.Registry,
    )


def binding() -> restore.RuntimeBinding:
    return restore.RuntimeBinding(
        "host-demo",
        "boot-demo",
        restore.ServerIdentity("/synthetic/tmux.sock", 1, 2, 30, "40"),
        "@1",
        "%2",
        50,
        "60",
        "parent-demo",
        restore.Provider.CODEX,
        "synthetic opaque; $(data)",
        "/synthetic/project",
    )


def bundle(
    *, live: bool = False, goal: restore.GoalState = restore.GoalState.NONE
) -> restore.ObservationBundle:
    target = binding()
    fact = restore.SessionFacts(
        target.parent_id,
        target.provider,
        target.session_id,
        restore.RoleProof.PARENT,
        restore.SessionState.PRESENT,
        goal,
        restore.CwdProof(target.cwd, target.cwd, True, 1, 2),
        target,
        (target,) if live else (),
    )
    return restore.ObservationBundle(
        "host-demo", "boot-demo", 20_000_000_000, True, (fact,)
    )


CONTEXT = restore.PlanningContext("host-demo", "boot-demo", 20_000_000_000)


def item(
    observations: restore.ObservationBundle | None,
    *,
    records: restore.Registry | None = None,
    selected: tuple[str, ...] = ("parent-demo",),
    context: restore.PlanningContext = CONTEXT,
) -> restore.PlanItem:
    result = restore.plan_restore(
        records or registry(), selected, observations, context
    )
    assert isinstance(result, restore.DryRunPlan)
    assert result.execution_authorized is False
    return result.items[0]


@pytest.mark.parametrize("goal", list(restore.GoalState))
def test_exact_live_parent_only_attaches_without_goal_or_input_actions(
    goal: restore.GoalState,
) -> None:
    result = item(bundle(live=True, goal=goal))
    assert result.decision is restore.Decision.ATTACH_INTERACTIVE
    assert result.reasons == (restore.Reason.EXACT_LIVE_MATCH,)
    assert isinstance(result.intent, restore.AttachIntent)
    assert result.intent.binding == binding()
    assert result.goal_state is goal
    assert result.goal_action == result.input_action == "none"


@pytest.mark.parametrize("goal", list(restore.GoalState))
def test_absent_parent_goal_guard_and_post_reboot_open(goal: restore.GoalState) -> None:
    observations = bundle(goal=goal)
    fact = observations.facts[0]
    assert fact.expected is not None
    historical = replace(fact.expected, boot_id="previous-boot")
    observations = replace(observations, facts=(replace(fact, expected=historical),))
    result = item(observations)
    if goal is restore.GoalState.NONE:
        assert result.decision is restore.Decision.OPEN_PARENT_CONVERSATION
        assert isinstance(result.intent, restore.OpenIntent)
    else:
        assert result.decision is restore.Decision.BLOCKED_GOAL_GUARD
        assert result.intent is None
    assert result.goal_state is goal
    assert result.goal_action == result.input_action == "none"


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("host_id", "other-host", restore.Reason.CLOCK_DOMAIN_MISMATCH),
        ("boot_id", "other-boot", restore.Reason.CLOCK_DOMAIN_MISMATCH),
        ("observed_ns", 20_000_000_001, restore.Reason.SNAPSHOT_FUTURE),
        ("observed_ns", 9_999_999_999, restore.Reason.SNAPSHOT_STALE),
        ("complete", False, restore.Reason.INVENTORY_PARTIAL),
        ("facts", (), restore.Reason.FACTS_MISSING),
    ],
)
def test_snapshot_clock_domain_completeness_and_freshness_fail_closed(
    field: str,
    value: object,
    reason: restore.Reason,
) -> None:
    result = item(replace(bundle(), **cast(Any, {field: value})))
    assert result.decision is restore.Decision.UNVERIFIED
    assert result.reasons == (reason,) and result.intent is None


def test_missing_snapshot_and_exact_freshness_boundary() -> None:
    assert item(None).reasons == (restore.Reason.SNAPSHOT_MISSING,)
    assert (
        item(replace(bundle(), observed_ns=10_000_000_000)).decision
        is restore.Decision.OPEN_PARENT_CONVERSATION
    )


@pytest.mark.parametrize(
    "field,value,decision,reason",
    [
        (
            "role",
            restore.RoleProof.UNKNOWN,
            restore.Decision.UNVERIFIED,
            restore.Reason.ROLE_UNVERIFIED,
        ),
        (
            "role",
            restore.RoleProof.CHILD,
            restore.Decision.REJECTED_CHILD,
            restore.Reason.ROLE_CHILD,
        ),
        ("cwd", None, restore.Decision.REJECTED_CWD, restore.Reason.CWD_UNVERIFIED),
        (
            "cwd",
            restore.CwdProof("/synthetic/project", "/elsewhere", True, 1, 2),
            restore.Decision.REJECTED_CWD,
            restore.Reason.CWD_UNVERIFIED,
        ),
        (
            "session_state",
            restore.SessionState.UNKNOWN,
            restore.Decision.UNVERIFIED,
            restore.Reason.SESSION_UNVERIFIED,
        ),
        (
            "session_state",
            restore.SessionState.ABSENT,
            restore.Decision.UNVERIFIED,
            restore.Reason.SESSION_ABSENT,
        ),
        (
            "parent_id",
            "different-parent",
            restore.Decision.CONFLICT,
            restore.Reason.IDENTITY_CONFLICT,
        ),
    ],
)
def test_parent_role_cwd_and_session_evidence_are_required(
    field: str,
    value: object,
    decision: restore.Decision,
    reason: restore.Reason,
) -> None:
    observations = bundle()
    result = item(
        replace(
            observations,
            facts=(replace(observations.facts[0], **cast(Any, {field: value})),),
        )
    )
    assert result.decision is decision and result.reasons == (reason,)
    assert result.intent is None


@pytest.mark.parametrize(
    "mutation",
    [
        "server-pid",
        "server-start",
        "socket",
        "socket-inode",
        "process-pid",
        "process-start",
        "window",
        "pane",
        "session",
        "provider",
        "cwd",
        "historical",
        "duplicate",
    ],
)
def test_live_identity_mismatch_or_duplication_never_becomes_open(
    mutation: str,
) -> None:
    observations = bundle(live=True)
    fact = observations.facts[0]
    current = fact.current[0]
    server_changes = {
        "server-pid": {"pid": 31},
        "server-start": {"start_ticks": "41"},
        "socket": {"socket": "/synthetic/other.sock"},
        "socket-inode": {"inode": 3},
    }
    changes = {
        "process-pid": {"pid": 51},
        "process-start": {"start_ticks": "61"},
        "window": {"window_id": "@3"},
        "pane": {"pane_id": "%4"},
        "session": {"session_id": "different-session"},
        "provider": {"provider": restore.Provider.PI},
        "cwd": {"cwd": "/other"},
    }
    if mutation in server_changes:
        fact = replace(
            fact,
            current=(
                replace(
                    current,
                    server=replace(
                        current.server, **cast(Any, server_changes[mutation])
                    ),
                ),
            ),
        )
    elif mutation in changes:
        fact = replace(
            fact, current=(replace(current, **cast(Any, changes[mutation])),)
        )
    elif mutation == "historical":
        fact = replace(fact, expected=replace(current, boot_id="previous-boot"))
    else:
        fact = replace(fact, current=(current, current))
    result = item(replace(observations, facts=(fact,)))
    assert result.decision is restore.Decision.CONFLICT
    assert result.reasons == (restore.Reason.IDENTITY_CONFLICT,)
    assert result.intent is None


def test_selection_and_declared_child_take_precedence_without_implicit_opt_in() -> None:
    records = registry()
    records = replace(
        records,
        entries=(
            replace(
                records.entries[0],
                role=restore.DeclaredRole.CHILD,
                desired_state=restore.DesiredState.UNCHANGED,
            ),
        ),
    )
    assert item(None, records=records, selected=()).reasons == (
        restore.Reason.NOT_SELECTED,
    )
    assert item(None, records=records).reasons == (restore.Reason.CHILD_SELECTED,)
    parent = replace(
        registry().entries[0], desired_state=restore.DesiredState.UNCHANGED
    )
    assert item(None, records=replace(registry(), entries=(parent,))).reasons == (
        restore.Reason.UNCHANGED,
    )
    for selected in (("missing",), ("parent-demo", "parent-demo")):
        failure = restore.plan_restore(registry(), selected, None, CONTEXT)
        assert isinstance(failure, restore.ValidationFailure)
        assert failure.errors[0].reason is restore.Reason.INVALID_SELECTION


@pytest.mark.parametrize(
    "mutation",
    [
        "context-bool",
        "observed-bool",
        "surrogate",
        "cwd-incoherent",
        "mutable-current",
        "wrong-domain",
        "unrelated",
        "duplicate-facts",
    ],
)
def test_malformed_observational_records_are_safe_batch_failures(mutation: str) -> None:
    observations = bundle(live=True)
    fact = observations.facts[0]
    context = CONTEXT
    expected_reason = restore.Reason.INVALID_OBSERVATION
    if mutation == "context-bool":
        context = replace(context, now_ns=True)
        expected_reason = restore.Reason.INVALID_CONTEXT
    elif mutation == "observed-bool":
        observations = replace(observations, observed_ns=True)
    elif mutation == "surrogate":
        observations = replace(observations, host_id="\ud800")
        expected_reason = restore.Reason.INVALID_FIELD
    elif mutation == "cwd-incoherent":
        fact = replace(
            fact, cwd=restore.CwdProof("/synthetic/project", None, True, 1, 2)
        )
    elif mutation == "mutable-current":
        fact = replace(fact, current=list(fact.current))  # type: ignore[arg-type]
    elif mutation == "wrong-domain":
        fact = replace(fact, current=(replace(fact.current[0], boot_id="other-boot"),))
    elif mutation == "unrelated":
        fact = replace(
            fact,
            current=(replace(fact.current[0], parent_id="other", session_id="other"),),
        )
    if mutation not in {"observed-bool", "surrogate"}:
        observations = replace(
            observations,
            facts=(fact, fact) if mutation == "duplicate-facts" else (fact,),
        )
    result = restore.plan_restore(registry(), ("parent-demo",), observations, context)
    assert isinstance(result, restore.ValidationFailure)
    assert expected_reason in {issue.reason for issue in result.errors}


@pytest.mark.parametrize("selected", [(), ("parent-demo", "other-parent")])
def test_cross_fact_physical_pane_collision_rejects_even_unselected_entries(
    selected: tuple[str, ...],
) -> None:
    records = registry()
    second = replace(
        records.entries[0], parent_id="other-parent", session_id="other-session"
    )
    records = replace(records, entries=(*records.entries, second))
    observations = bundle(live=True)
    first = observations.facts[0]
    target = replace(
        first.current[0],
        parent_id=second.parent_id,
        session_id=second.session_id,
        window_id="@99",
        pid=999,
        start_ticks="999",
    )
    other = replace(
        first,
        parent_id=second.parent_id,
        session_id=second.session_id,
        expected=target,
        current=(target,),
    )
    observations = replace(observations, facts=(first, other))
    result = restore.plan_restore(records, selected, observations, CONTEXT)
    assert isinstance(result, restore.ValidationFailure)
    assert restore.Reason.INVALID_OBSERVATION in {
        issue.reason for issue in result.errors
    }
