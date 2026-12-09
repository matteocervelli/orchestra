from __future__ import annotations

import ast
import builtins
import io
import json
import os
import socket
import subprocess
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

from orchestra import parent_restore as restore
from orchestra import parent_restore_contracts as contracts


def inputs(
    *, live: bool = False
) -> tuple[restore.Registry, restore.ObservationBundle, restore.PlanningContext]:
    entry = restore.RegistryEntry(
        "parent-demo",
        restore.DeclaredRole.PARENT,
        restore.Provider.CODEX,
        "session-demo",
        "/synthetic/project",
        restore.DesiredState.INTERACTIVE,
    )
    binding = restore.RuntimeBinding(
        "host-demo",
        "boot-demo",
        restore.ServerIdentity("/synthetic/tmux.sock", 1, 2, 30, "40"),
        "@1",
        "%2",
        50,
        "60",
        entry.parent_id,
        entry.provider,
        entry.session_id,
        entry.cwd,
    )
    fact = restore.SessionFacts(
        entry.parent_id,
        entry.provider,
        entry.session_id,
        restore.RoleProof.PARENT,
        restore.SessionState.PRESENT,
        restore.GoalState.NONE,
        restore.CwdProof(entry.cwd, entry.cwd, True, 1, 2),
        binding,
        (binding,) if live else (),
    )
    return (
        restore.Registry(1, (entry,)),
        restore.ObservationBundle("host-demo", "boot-demo", 10, True, (fact,)),
        restore.PlanningContext("host-demo", "boot-demo", 10),
    )


def plan(*, live: bool = False) -> restore.DryRunPlan:
    registry, observations, context = inputs(live=live)
    result = restore.plan_restore(registry, ("parent-demo",), observations, context)
    assert isinstance(result, restore.DryRunPlan)
    return result


def test_canonical_renderer_and_digests_are_deterministic_without_commands() -> None:
    result = plan()
    encoded = restore.plan_to_json(result)
    assert encoded == restore.plan_to_json(plan())
    data = json.loads(encoded)
    canonical_registry = (
        '{"entries":[{"cwd":"/synthetic/project","desired_state":"interactive",'
        '"parent_id":"parent-demo","provider":"codex","role":"parent",'
        '"session_id":"session-demo"}],"version":1}'
    )
    assert data["registry_digest"] == sha256(canonical_registry.encode()).hexdigest()
    assert data["execution_authorized"] is False
    assert data["items"][0]["goal_action"] == data["items"][0]["input_action"] == "none"
    assert data["required_operational_gates"] == list(restore.OPERATIONAL_GATES)
    assert not any(
        '"' + field + '":' in encoded
        for field in ("command", "argv", "env", "prompt", "transcript")
    )
    missing = restore.plan_restore(inputs()[0], (), None, inputs()[2])
    assert (
        isinstance(missing, restore.DryRunPlan) and missing.observation_digest is None
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "execution",
        "mode",
        "goal-action",
        "mutable",
        "reasons",
        "reason-mismatch",
        "selected-not-selected",
        "goal-guard-none",
        "wrong-intent",
        "unselected-open",
        "paused-open",
        "gates",
        "surrogate",
    ],
)
def test_forged_outputs_are_rejected_without_echoing_payload(mutation: str) -> None:
    result = plan()
    item = result.items[0]
    if mutation == "execution":
        result = replace(result, execution_authorized=cast(Any, True))
    elif mutation == "mode":
        result = replace(result, mode=cast(Any, "private-synthetic-payload"))
    elif mutation == "goal-action":
        item = replace(item, goal_action=cast(Any, "resume"))
    elif mutation == "mutable":
        result = replace(result, items=cast(Any, [item]))
    elif mutation == "reasons":
        item = replace(item, reasons=())
    elif mutation == "reason-mismatch":
        item = replace(item, reasons=(restore.Reason.EXACT_LIVE_MATCH,))
    elif mutation == "selected-not-selected":
        item = replace(
            item,
            decision=restore.Decision.NO_ACTION,
            reasons=(restore.Reason.NOT_SELECTED,),
            intent=None,
        )
    elif mutation == "goal-guard-none":
        item = replace(
            item,
            decision=restore.Decision.BLOCKED_GOAL_GUARD,
            reasons=(restore.Reason.GOAL_GUARD,),
            intent=None,
        )
    elif mutation == "wrong-intent":
        item = replace(
            item,
            intent=restore.AttachIntent(
                restore.Provider.CODEX,
                "session-demo",
                inputs(live=True)[1].facts[0].current[0],
            ),
        )
    elif mutation == "unselected-open":
        item = replace(item, selected=False)
    elif mutation == "paused-open":
        item = replace(item, goal_state=restore.GoalState.PAUSED)
    elif mutation == "gates":
        result = replace(result, required_operational_gates=())
    else:
        result = replace(result, context=replace(result.context, host_id="\ud800"))
    if mutation not in {"execution", "mode", "mutable", "gates", "surrogate"}:
        result = replace(result, items=(item,))
    with pytest.raises(ValueError, match="invalid dry-run plan") as error:
        restore.plan_to_json(result)
    assert "private-synthetic-payload" not in str(error.value)


def block_effects(guard: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> Any:
        raise AssertionError("pure planner attempted an external side effect")

    surfaces = (
        (builtins, ("open", "input")),
        (io, ("open",)),
        (
            os,
            (
                "open",
                "stat",
                "lstat",
                "readlink",
                "listdir",
                "scandir",
                "getenv",
                "getpid",
                "system",
                "popen",
                "fork",
                "execve",
            ),
        ),
        (subprocess, ("run", "Popen")),
        (socket, ("socket", "create_connection")),
        (time, ("time", "monotonic", "perf_counter")),
        (Path, ("open", "read_text", "resolve", "exists", "stat")),
    )
    for target, names in surfaces:
        for name in names:
            guard.setattr(target, name, forbidden)
    guard.setattr(os, "environ", object())


@pytest.mark.parametrize("live", [False, True])
def test_all_apis_are_pure_with_runtime_interfaces_forbidden(
    monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    records, observations, context = inputs(live=live)
    wire = b'{"version":1,"entries":[]}'
    with monkeypatch.context() as guard:
        block_effects(guard)
        decoded = restore.decode_registry(wire)
        result = restore.plan_restore(records, ("parent-demo",), observations, context)
        assert isinstance(decoded, restore.Registry) and isinstance(
            result, restore.DryRunPlan
        )
        encoded = restore.plan_to_json(result)
    assert json.loads(encoded)["items"][0]["intent"] is not None


@pytest.mark.parametrize("module", [contracts, restore])
def test_import_execution_has_no_extra_io_and_only_allowlisted_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    module: ModuleType,
) -> None:
    assert module.__file__ is not None
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    allowed = {
        "__future__",
        "json",
        "re",
        "dataclasses",
        "enum",
        "types",
        "typing",
        "hashlib",
        "orchestra.parent_restore_contracts",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name in allowed for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module in allowed
    compiled = compile(tree, "<synthetic-import-probe>", "exec")
    with monkeypatch.context() as guard:
        block_effects(guard)
        exec(compiled, {"__name__": module.__name__})


def test_untrusted_registry_subclass_is_rejected_at_root() -> None:
    class UntrustedRegistry(restore.Registry):
        __annotations__ = {"field": "this_annotation_must_not_be_evaluated"}

    result = restore.plan_restore(UntrustedRegistry(1, ()), (), None, inputs()[2])
    assert isinstance(result, restore.ValidationFailure)
    assert result.errors == (
        restore.ValidationIssue(restore.Reason.INVALID_FIELD, "$"),
    )
