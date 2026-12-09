"""Pure opt-in restore planning. Typed intents are never executable jobs."""

from __future__ import annotations

import json
from dataclasses import asdict
from hashlib import sha256

from orchestra.parent_restore_contracts import (
    AttachIntent as AttachIntent,
)
from orchestra.parent_restore_contracts import (
    CwdProof as CwdProof,
)
from orchestra.parent_restore_contracts import (
    Decision as Decision,
)
from orchestra.parent_restore_contracts import (
    DeclaredRole as DeclaredRole,
)
from orchestra.parent_restore_contracts import (
    DesiredState as DesiredState,
)
from orchestra.parent_restore_contracts import (
    DryRunPlan as DryRunPlan,
)
from orchestra.parent_restore_contracts import (
    GoalState as GoalState,
)
from orchestra.parent_restore_contracts import (
    ObservationBundle as ObservationBundle,
)
from orchestra.parent_restore_contracts import (
    OpenIntent as OpenIntent,
)
from orchestra.parent_restore_contracts import (
    PlanItem as PlanItem,
)
from orchestra.parent_restore_contracts import (
    PlanningContext as PlanningContext,
)
from orchestra.parent_restore_contracts import (
    Provider as Provider,
)
from orchestra.parent_restore_contracts import (
    Reason as Reason,
)
from orchestra.parent_restore_contracts import (
    Registry as Registry,
)
from orchestra.parent_restore_contracts import (
    RegistryEntry as RegistryEntry,
)
from orchestra.parent_restore_contracts import (
    RoleProof as RoleProof,
)
from orchestra.parent_restore_contracts import (
    RuntimeBinding as RuntimeBinding,
)
from orchestra.parent_restore_contracts import (
    ServerIdentity as ServerIdentity,
)
from orchestra.parent_restore_contracts import (
    SessionFacts as SessionFacts,
)
from orchestra.parent_restore_contracts import (
    SessionState as SessionState,
)
from orchestra.parent_restore_contracts import (
    ValidationFailure as ValidationFailure,
)
from orchestra.parent_restore_contracts import (
    ValidationIssue as ValidationIssue,
)
from orchestra.parent_restore_contracts import (
    decode_registry as decode_registry,
)
from orchestra.parent_restore_contracts import (
    validate_inputs,
    validate_plan_shape,
)

OPERATIONAL_GATES = (
    "observational_adapter",
    "provider_mapping",
    "nexus_admission",
    "atrium_durability",
    "fresh_recheck",
    "operator_apply_consent",
)

_DECISION_REASONS = {
    Decision.NO_ACTION: frozenset((Reason.NOT_SELECTED, Reason.UNCHANGED)),
    Decision.REJECTED_CHILD: frozenset((Reason.CHILD_SELECTED, Reason.ROLE_CHILD)),
    Decision.UNVERIFIED: frozenset(
        (
            Reason.SNAPSHOT_MISSING,
            Reason.CLOCK_DOMAIN_MISMATCH,
            Reason.SNAPSHOT_FUTURE,
            Reason.SNAPSHOT_STALE,
            Reason.INVENTORY_PARTIAL,
            Reason.FACTS_MISSING,
            Reason.ROLE_UNVERIFIED,
            Reason.SESSION_UNVERIFIED,
            Reason.SESSION_ABSENT,
            Reason.EXPECTED_BINDING_MISSING,
        )
    ),
    Decision.REJECTED_CWD: frozenset((Reason.CWD_UNVERIFIED,)),
    Decision.CONFLICT: frozenset((Reason.IDENTITY_CONFLICT,)),
    Decision.BLOCKED_GOAL_GUARD: frozenset((Reason.GOAL_GUARD,)),
    Decision.ATTACH_INTERACTIVE: frozenset((Reason.EXACT_LIVE_MATCH,)),
    Decision.OPEN_PARENT_CONVERSATION: frozenset((Reason.VERIFIED_ABSENCE,)),
}
_INTENT_TYPES = {
    Decision.ATTACH_INTERACTIVE: AttachIntent,
    Decision.OPEN_PARENT_CONVERSATION: OpenIntent,
}


def _canonical(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(value: Registry | ObservationBundle) -> str:
    return sha256(_canonical(asdict(value)).encode("utf-8")).hexdigest()


def _same_target(binding: RuntimeBinding, entry: RegistryEntry) -> bool:
    return (binding.parent_id, binding.provider, binding.session_id, binding.cwd) == (
        entry.parent_id,
        entry.provider,
        entry.session_id,
        entry.cwd,
    )


_DecisionResult = tuple[Decision, Reason, AttachIntent | OpenIntent | None]


def _entry_gate(entry: RegistryEntry, selected: bool) -> _DecisionResult | None:
    if not selected:
        return Decision.NO_ACTION, Reason.NOT_SELECTED, None
    if entry.role is DeclaredRole.CHILD:
        return Decision.REJECTED_CHILD, Reason.CHILD_SELECTED, None
    if entry.desired_state is DesiredState.UNCHANGED:
        return Decision.NO_ACTION, Reason.UNCHANGED, None
    return None


def _snapshot_gate(
    bundle: ObservationBundle | None, context: PlanningContext
) -> _DecisionResult | None:
    if bundle is None:
        return Decision.UNVERIFIED, Reason.SNAPSHOT_MISSING, None
    if (bundle.host_id, bundle.boot_id) != (context.host_id, context.boot_id):
        return Decision.UNVERIFIED, Reason.CLOCK_DOMAIN_MISMATCH, None
    if bundle.observed_ns > context.now_ns:
        return Decision.UNVERIFIED, Reason.SNAPSHOT_FUTURE, None
    if context.now_ns - bundle.observed_ns > 10_000_000_000:
        return Decision.UNVERIFIED, Reason.SNAPSHOT_STALE, None
    if not bundle.complete:
        return Decision.UNVERIFIED, Reason.INVENTORY_PARTIAL, None
    return None


def _fact_gate(fact: SessionFacts | None) -> _DecisionResult | None:
    if fact is None:
        return Decision.UNVERIFIED, Reason.FACTS_MISSING, None
    if fact.role is RoleProof.UNKNOWN:
        return Decision.UNVERIFIED, Reason.ROLE_UNVERIFIED, None
    if fact.role is RoleProof.CHILD:
        return Decision.REJECTED_CHILD, Reason.ROLE_CHILD, None
    return None


def _identity_gate(
    entry: RegistryEntry, fact: SessionFacts, context: PlanningContext
) -> _DecisionResult | None:
    cwd = fact.cwd
    if cwd is None or cwd.is_directory is not True:
        return Decision.REJECTED_CWD, Reason.CWD_UNVERIFIED, None
    if cwd.requested != entry.cwd or cwd.canonical != entry.cwd:
        return Decision.REJECTED_CWD, Reason.CWD_UNVERIFIED, None
    expected = fact.expected
    if fact.parent_id != entry.parent_id or len(fact.current) > 1:
        return Decision.CONFLICT, Reason.IDENTITY_CONFLICT, None
    if expected is not None and (
        expected.host_id != context.host_id or not _same_target(expected, entry)
    ):
        return Decision.CONFLICT, Reason.IDENTITY_CONFLICT, None
    return None


def _live_decision(entry: RegistryEntry, fact: SessionFacts) -> _DecisionResult:
    if fact.session_state is not SessionState.PRESENT:
        reason = (
            Reason.SESSION_ABSENT
            if fact.session_state is SessionState.ABSENT
            else Reason.SESSION_UNVERIFIED
        )
        return Decision.UNVERIFIED, reason, None
    if fact.current:
        expected = fact.expected
        if expected is None:
            return Decision.UNVERIFIED, Reason.EXPECTED_BINDING_MISSING, None
        current = fact.current[0]
        if current != expected or not _same_target(current, entry):
            return Decision.CONFLICT, Reason.IDENTITY_CONFLICT, None
        return (
            Decision.ATTACH_INTERACTIVE,
            Reason.EXACT_LIVE_MATCH,
            AttachIntent(entry.provider, entry.session_id, current),
        )
    if fact.goal_state is not GoalState.NONE:
        return Decision.BLOCKED_GOAL_GUARD, Reason.GOAL_GUARD, None
    return (
        Decision.OPEN_PARENT_CONVERSATION,
        Reason.VERIFIED_ABSENCE,
        OpenIntent(entry.provider, entry.session_id, entry.cwd),
    )


def _decision(
    entry: RegistryEntry,
    selected: bool,
    fact: SessionFacts | None,
    bundle: ObservationBundle | None,
    context: PlanningContext,
) -> tuple[Decision, Reason, AttachIntent | OpenIntent | None]:
    outcome = _entry_gate(entry, selected)
    if outcome is not None:
        return outcome
    outcome = _snapshot_gate(bundle, context)
    if outcome is not None:
        return outcome
    outcome = _fact_gate(fact)
    if outcome is not None:
        return outcome
    assert fact is not None
    identity_outcome = _identity_gate(entry, fact, context)
    return identity_outcome or _live_decision(entry, fact)


def plan_restore(
    registry: Registry,
    selected_parent_ids: tuple[str, ...],
    observations: ObservationBundle | None,
    context: PlanningContext,
) -> DryRunPlan | ValidationFailure:
    invalid = validate_inputs(registry, selected_parent_ids, observations, context)
    if invalid is not None:
        return invalid
    facts = (
        {(fact.provider, fact.session_id): fact for fact in observations.facts}
        if observations
        else {}
    )
    selected = set(selected_parent_ids)
    items: list[PlanItem] = []
    for entry in sorted(registry.entries, key=lambda item: item.parent_id):
        fact = facts.get((entry.provider, entry.session_id))
        decision, reason, intent = _decision(
            entry,
            entry.parent_id in selected,
            fact,
            observations,
            context,
        )
        items.append(
            PlanItem(
                entry.parent_id,
                entry.parent_id in selected,
                decision,
                (reason,),
                intent,
                fact.goal_state if fact else GoalState.UNKNOWN,
                "none",
                "none",
            )
        )
    return DryRunPlan(
        1,
        "dry_run",
        False,
        context,
        _digest(registry),
        _digest(observations) if observations else None,
        tuple(items),
        OPERATIONAL_GATES,
    )


def plan_to_json(plan: DryRunPlan) -> str:
    if validate_plan_shape(plan) is not None:
        raise ValueError("invalid dry-run plan")
    if plan.required_operational_gates != OPERATIONAL_GATES:
        raise ValueError("invalid dry-run plan gates")
    for item in plan.items:
        _validate_plan_item(item)
    return _canonical(asdict(plan))


def _validate_plan_item(item: PlanItem) -> None:
    expected = _INTENT_TYPES.get(item.decision, type(None))
    if len(item.reasons) != 1 or type(item.intent) is not expected:
        raise ValueError("invalid dry-run plan intent")
    if item.reasons[0] not in _DECISION_REASONS[item.decision]:
        raise ValueError("invalid dry-run plan reason")
    _validate_item_state(item)
    if item.intent is None:
        return
    open_with_goal = (
        item.decision is Decision.OPEN_PARENT_CONVERSATION
        and item.goal_state is not GoalState.NONE
    )
    if not item.selected or open_with_goal:
        raise ValueError("invalid dry-run plan authorization guard")


def _validate_item_state(item: PlanItem) -> None:
    should_be_selected = item.reasons[0] is not Reason.NOT_SELECTED
    if item.selected is not should_be_selected:
        raise ValueError("invalid dry-run plan selection")
    if (
        item.decision is Decision.BLOCKED_GOAL_GUARD
        and item.goal_state is GoalState.NONE
    ):
        raise ValueError("invalid dry-run plan goal guard")
