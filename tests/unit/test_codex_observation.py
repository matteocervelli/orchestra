"""Synthetic byte channels only; no provider or subprocess is launched."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest

from orchestra.codex_observation import (
    CodexProtocolSession,
    ObservationError,
    decode,
    load_schemas,
    validate,
)
from orchestra.parent_restore_contracts import GoalState, SessionState


def thread(
    identifier: str = "thread-r", cwd: str = "/synthetic/project", **changes: Any
) -> dict[str, Any]:
    value = dict(
        cliVersion="0.164.0",
        createdAt=1,
        cwd=cwd,
        ephemeral=False,
        id=identifier,
        modelProvider="synthetic",
        preview="PRIVATE_PREVIEW",
        projectId=None,
        sessionId="synthetic-tree",
        source="appServer",
        status={"type": "notLoaded"},
        turns=[],
        updatedAt=1,
    )
    value.update(changes)
    return {"thread": value}


def goal(identifier: str = "thread-r", status: str = "paused") -> dict[str, Any]:
    return {
        "goal": dict(
            createdAt=1,
            objective="PRIVATE_OBJECTIVE",
            status=status,
            threadId=identifier,
            timeUsedSeconds=0,
            tokensUsed=0,
            updatedAt=1,
        )
    }


class Channel:
    def __init__(self) -> None:
        self.generation = "synthetic-generation"
        self.sent: list[dict[str, Any]] = []
        self.events: list[tuple[str, bytes]] = []
        self.handler: Callable[[dict[str, Any]], dict[str, Any]] = self.respond
        self.on_read: Callable[[], None] = lambda: None

    def respond(self, message: dict[str, Any]) -> dict[str, Any]:
        method = message["method"]
        if method == "thread/read":
            return {"result": thread(message["params"]["threadId"])}
        if method == "thread/goal/get":
            return {"result": goal(message["params"]["threadId"])}
        return {"result": {}}

    def queue(self, message: dict[str, Any]) -> None:
        self.events.append(("stdout", json.dumps(message).encode() + b"\n"))

    def write(self, frame: bytes, deadline_ns: int) -> None:
        message = json.loads(frame)
        self.sent.append(message)
        if "id" in message:
            self.queue({"id": message["id"], **self.handler(message)})

    def read(self, deadline_ns: int) -> tuple[str, bytes]:
        self.on_read()
        return self.events.pop(0)


def ready() -> tuple[Channel, CodexProtocolSession]:
    channel = Channel()
    session = CodexProtocolSession(channel, lambda: 0)
    session.initialize({}, 10_000_000_000)
    return channel, session


def test_handshake_state_and_second_acquisition_preserve_ids() -> None:
    channel, session = ready()
    assert session.next_id == 2
    assert session.completed_ids == frozenset({1})
    for _ in range(2):
        with session.acquire(frozenset({"thread-r"}), 10_000) as lease:
            assert session.observe(lease, "thread-r", "/synthetic/project", 10_000) == (
                SessionState.PRESENT,
                GoalState.PAUSED,
            )
    assert [m["id"] for m in channel.sent if "id" in m] == list(range(1, 8))
    assert session.completed_ids == frozenset(range(1, 8))
    assert session.next_id == 8


@pytest.mark.parametrize("replayed", [1, 2, 3])
def test_late_reply_never_satisfies_new_request(replayed: int) -> None:
    channel, session = ready()
    with session.acquire(frozenset({"thread-r"}), 10_000) as lease:
        session.observe(lease, "thread-r", "/synthetic/project", 10_000)
    channel.queue(
        {"id": replayed, "result": {"goal": None} if replayed == 3 else thread()}
    )
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 10000) as lease,
    ):
        session.observe(lease, "thread-r", "/synthetic/project", 10_000)
    assert not session.valid
    assert session.next_id == 6


def test_exclusive_lease_rejects_concurrent_collector_and_writer() -> None:
    channel, session = ready()
    with session.acquire(frozenset({"thread-r"}), 10_000) as lease:
        with (
            pytest.raises(ObservationError, match="session_busy"),
            session.acquire(frozenset({"thread-r"}), 10000),
        ):
            pytest.fail("second lease acquired")
        with pytest.raises(ObservationError, match="lease_invalid"):
            session.rpc(object(), "thread/read", "thread-r", 10_000)
        session.rpc(lease, "thread/read", "thread-r", 10_000)
    assert session.valid
    assert len(channel.sent) == 3


def test_inflight_handshake_cannot_be_borrowed() -> None:
    channel = Channel()
    session = CodexProtocolSession(channel, lambda: 0)

    def while_inflight() -> None:
        with (
            pytest.raises(ObservationError, match="session_busy"),
            session.acquire(frozenset(), 100),
        ):
            pytest.fail("borrowed in-flight handshake")

    channel.on_read = while_inflight
    session.initialize({}, 100)
    assert session.valid and session.next_id == 2


@pytest.mark.parametrize("tail", [b"partial", b'{"id":2,"result":{}}\n'])
def test_buffered_tail_is_not_silently_discarded(tail: bytes) -> None:
    channel, session = ready()

    def extra() -> None:
        stream, chunk = channel.events[0]
        channel.events[0] = stream, chunk + tail

    channel.on_read = extra
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.rpc(lease, "thread/read", "thread-r", 100)
    assert not session.valid


@pytest.mark.parametrize("when", ["write", "read", "return"])
def test_generation_change_invalidates_session_and_lease(when: str) -> None:
    channel, session = ready()
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        if when == "write":
            channel.generation = "other"
        elif when == "read":
            channel.on_read = lambda: setattr(channel, "generation", "other")
        session.rpc(lease, "thread/read", "thread-r", 100)
        if when == "return":
            channel.generation = "other"
    assert not session.valid
    with pytest.raises(ObservationError), session.acquire(frozenset(), 100):
        pytest.fail("reconnected implicitly")


@pytest.mark.parametrize(
    "status,expected",
    [
        ("active", GoalState.RUNNING),
        ("paused", GoalState.PAUSED),
        ("complete", GoalState.UNKNOWN),
        ("blocked", GoalState.UNKNOWN),
        ("usageLimited", GoalState.UNKNOWN),
        ("budgetLimited", GoalState.UNKNOWN),
    ],
)
def test_goal_mapping_is_existing_conservative_mapping(
    status: str, expected: GoalState
) -> None:
    channel, session = ready()
    original = channel.handler
    channel.handler = lambda m: (
        {"result": goal(status=status)}
        if m["method"] == "thread/goal/get"
        else original(m)
    )
    with session.acquire(frozenset({"thread-r"}), 100) as lease:
        assert session.observe(lease, "thread-r", "/synthetic/project", 100) == (
            SessionState.PRESENT,
            expected,
        )


@pytest.mark.parametrize(
    "value,expected", [({}, GoalState.UNKNOWN), ({"goal": None}, GoalState.NONE)]
)
def test_missing_is_not_null(value: dict[str, Any], expected: GoalState) -> None:
    channel, session = ready()
    original = channel.handler
    channel.handler = lambda m: (
        {"result": value} if m["method"] == "thread/goal/get" else original(m)
    )
    with session.acquire(frozenset({"thread-r"}), 100) as lease:
        assert (
            session.observe(lease, "thread-r", "/synthetic/project", 100)[1] is expected
        )


@pytest.mark.parametrize("read_error", [True, False])
def test_rpc_errors_are_correlated_but_never_absent(read_error: bool) -> None:
    channel, session = ready()
    original = channel.handler
    method = "thread/read" if read_error else "thread/goal/get"
    channel.handler = lambda m: (
        {"error": {"code": -32600, "message": "PRIVATE_ERROR"}}
        if m["method"] == method
        else original(m)
    )
    with session.acquire(frozenset({"thread-r"}), 100) as lease:
        observed = session.observe(lease, "thread-r", "/synthetic/project", 100)
    assert observed == (
        SessionState.UNKNOWN if read_error else SessionState.PRESENT,
        GoalState.UNKNOWN,
    )
    assert session.valid
    assert "PRIVATE" not in repr(observed)


@pytest.mark.parametrize(
    "changed",
    [
        dict(id="other"),
        dict(cwd="/other"),
        dict(parentThreadId="parent"),
        dict(source={"subAgent": "review"}),
        dict(turns=[{}]),
    ],
)
def test_invalid_read_identity_cannot_bind(changed: dict[str, Any]) -> None:
    channel, session = ready()
    channel.handler = lambda m: {"result": thread(**changed)}
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.observe(lease, "thread-r", "/synthetic/project", 100)
    assert not session.valid


@pytest.mark.parametrize(
    "status,expected",
    [
        ("paused", GoalState.PAUSED),
        ("active", GoalState.RUNNING),
        (None, GoalState.UNKNOWN),
    ],
)
def test_active_thread_is_observed_without_starting_a_turn(
    status: str | None, expected: GoalState
) -> None:
    channel, session = ready()
    channel.handler = lambda m: (
        {"result": thread(status={"type": "active", "activeFlags": []})}
        if m["method"] == "thread/read"
        else {"result": goal(status=status) if status else {"goal": None}}
    )
    with session.acquire(frozenset({"thread-r"}), 100) as lease:
        assert (
            session.observe(lease, "thread-r", "/synthetic/project", 100)[1] is expected
        )
    assert not any(m["method"].startswith("turn/") for m in channel.sent)


def test_unsolicited_turn_invalidates_instead_of_inventing_a_resume() -> None:
    channel, session = ready()
    channel.queue({"method": "turn/started", "params": {"PRIVATE": "PAYLOAD"}})
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.observe(lease, "thread-r", "/synthetic/project", 100)
    assert not session.valid


def test_unknown_numeric_and_schema_rules_fail_closed() -> None:
    for schema in [{"minimum": 2, "type": "integer"}, {"maximum": 10}]:
        with pytest.raises(ObservationError):
            validate(1, schema)
    with pytest.raises(ObservationError):
        validate(True, {"enum": [1]})
    original = load_schemas()
    copied = copy.deepcopy(original)
    validate({}, copied["ThreadGoalGetResponse.json"])
    assert original == copied


def test_nonfinite_json_overflow_is_rejected() -> None:
    with pytest.raises(ObservationError):
        decode(b'{"private":1e999}')


@pytest.mark.parametrize("identifier", [True, 2.0, "2", 999])
def test_response_id_uses_exact_integer_correlation(identifier: Any) -> None:
    channel, session = ready()
    channel.handler = lambda m: {"id": identifier, "result": thread()}
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.rpc(lease, "thread/read", "thread-r", 100)
    assert not session.valid


@pytest.mark.parametrize(
    "method",
    ["turn/start", "thread/resume", "thread/start", "thread/list", "thread/goal/set"],
)
def test_lease_cannot_send_mutating_or_discovery_rpc(method: str) -> None:
    channel, session = ready()
    with (
        session.acquire(frozenset({"thread-r"}), 100) as lease,
        pytest.raises(ObservationError, match="request_forbidden"),
    ):
        session.rpc(lease, method, "thread-r", 100)
    assert len(channel.sent) == 2 and session.valid


def test_goal_identity_is_not_inferred_from_shared_tree() -> None:
    channel, session = ready()
    original = channel.handler
    channel.handler = lambda m: (
        {"result": goal("other-thread")}
        if m["method"] == "thread/goal/get"
        else original(m)
    )
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.observe(lease, "thread-r", "/synthetic/project", 100)
    assert not session.valid


def test_post_read_tree_identity_must_stay_stable() -> None:
    channel, session = ready()
    original = channel.handler
    channel.handler = lambda m: (
        {"result": thread(sessionId="other-tree")} if m["id"] == 4 else original(m)
    )
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.observe(lease, "thread-r", "/synthetic/project", 100)
    assert not session.valid


def test_lifetime_ledger_never_evicts_or_wraps() -> None:
    _, session = ready()
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        for _ in range(4095):
            session.rpc(lease, "thread/goal/get", "thread-r", 100)
        assert session.next_id == 4097
        assert session.completed_ids == frozenset(range(1, 4097))
        session.rpc(lease, "thread/read", "thread-r", 100)
    assert not session.valid
    assert session.next_id == 4097
    assert len(session.completed_ids) == 4096


def warning() -> dict[str, Any]:
    return {"method": "configWarning", "params": {"summary": "PRIVATE_WARNING"}}


def test_notification_cap_is_lifetime_not_per_acquisition() -> None:
    channel, session = ready()
    for count in [128, 128]:
        for _ in range(count):
            channel.queue(warning())
        with session.acquire(frozenset({"thread-r"}), 100) as lease:
            session.rpc(lease, "thread/read", "thread-r", 100)
    assert session.warnings == 256
    channel.queue(warning())
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.rpc(lease, "thread/read", "thread-r", 100)
    assert not session.valid


@pytest.mark.parametrize(
    "status,valid",
    [
        ("disabled", True),
        ("connecting", False),
        ("connected", False),
        ("errored", False),
    ],
)
def test_remote_control_is_schema_validated_and_only_disabled(
    status: str, valid: bool
) -> None:
    channel, session = ready()
    channel.queue(
        {
            "method": "remoteControl/status/changed",
            "params": {
                "installationId": "PRIVATE",
                "serverName": "PRIVATE",
                "status": status,
            },
        }
    )

    def run() -> None:
        with session.acquire(frozenset({"thread-r"}), 100) as lease:
            session.rpc(lease, "thread/read", "thread-r", 100)

    if valid:
        run()
    else:
        with pytest.raises(ObservationError) as raised:
            run()
        assert "PRIVATE" not in str(raised.value)
    assert session.valid is valid


@pytest.mark.parametrize("enrolled", [True, False])
def test_active_lifecycle_is_observation_for_only_enrolled_id(enrolled: bool) -> None:
    channel, session = ready()
    channel.queue(
        {
            "method": "thread/status/changed",
            "params": {
                "threadId": "thread-r" if enrolled else "other",
                "status": {"type": "active", "activeFlags": []},
            },
        }
    )

    def run() -> None:
        with session.acquire(frozenset({"thread-r"}), 100) as lease:
            session.rpc(lease, "thread/read", "thread-r", 100)

    if enrolled:
        run()
    else:
        with pytest.raises(ObservationError):
            run()
    assert session.valid is enrolled


def test_notification_flood_does_not_reset_deadline() -> None:
    channel = Channel()
    now = [0]
    session = CodexProtocolSession(channel, lambda: now[0])
    session.initialize({}, 100)
    for _ in range(20):
        channel.queue(warning())
    channel.on_read = lambda: now.__setitem__(0, now[0] + 1)
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 10) as lease,
    ):
        session.rpc(lease, "thread/read", "thread-r", 10)
    assert now[0] == 10 and session.warnings < 20 and not session.valid


@pytest.mark.parametrize(
    "case",
    [
        "stderr",
        "stdout",
        "frame",
        "partial_eof",
        "duplicate_key",
        "unknown_notification",
    ],
)
def test_transport_failures_are_bounded_and_redacted(case: str) -> None:
    channel, session = ready()
    if case == "stderr":
        channel.events.append(("stderr", b"x" * 65537))
    elif case == "stdout":
        channel.events.append(("stdout", b"x" * 4194305))
    elif case == "frame":
        channel.events.append(("stdout", b"x" * 1048577))
    elif case == "partial_eof":
        channel.events.extend([("stdout", b'{"id":'), ("EOF", b"")])
    elif case == "duplicate_key":
        channel.events.append(("stdout", b'{"id":2,"id":2,"result":{}}\n'))
    else:
        channel.queue({"method": "PRIVATE_UNKNOWN", "params": {"SECRET": "PRIVATE"}})
    with (
        pytest.raises(ObservationError) as raised,
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.rpc(lease, "thread/read", "thread-r", 100)
    assert "PRIVATE" not in str(raised.value) and not session.valid


def test_stderr_counter_is_inherited_from_handshake() -> None:
    channel = Channel()
    channel.events.append(("stderr", b"x" * 65536))
    session = CodexProtocolSession(channel, lambda: 0)
    session.initialize({}, 100)
    channel.events.append(("stderr", b"x"))
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.rpc(lease, "thread/read", "thread-r", 100)
    assert not session.valid


def test_handshake_partial_buffer_blocks_lease_without_drain() -> None:
    channel = Channel()

    def partial() -> None:
        stream, chunk = channel.events[0]
        channel.events[0] = stream, chunk + b"partial"

    channel.on_read = partial
    session = CodexProtocolSession(channel, lambda: 0)
    session.initialize({}, 100)
    before = copy.deepcopy(channel.sent)
    with (
        pytest.raises(ObservationError, match="session_not_quiescent"),
        session.acquire(frozenset(), 100),
    ):
        pytest.fail("nonquiescent session borrowed")
    assert channel.sent == before
    assert session.next_id == 2


@pytest.mark.parametrize(
    "message",
    [
        {"result": {}, "error": {"code": -1}},
        {"error": {"code": True}},
        {"result": False},
        {"result": {"goal": False}},
    ],
)
def test_malformed_response_never_becomes_none(message: dict[str, Any]) -> None:
    channel, session = ready()
    channel.handler = lambda m: message
    with (
        pytest.raises(ObservationError),
        session.acquire(frozenset({"thread-r"}), 100) as lease,
    ):
        session.rpc(lease, "thread/goal/get", "thread-r", 100)
    assert not session.valid


def test_schema_resource_hash_is_checked_before_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestra import codex_observation as c

    class Modified:
        def joinpath(self, *parts: str) -> Modified:
            return self

        def read_bytes(self) -> bytes:
            return b"PRIVATE_UNTRUSTED_SCHEMA"

    monkeypatch.setattr(c, "files", lambda package: Modified())
    with pytest.raises(ObservationError, match="schema_pin") as raised:
        c.load_schemas()
    assert "PRIVATE" not in str(raised.value)
    assert not hasattr(CodexProtocolSession, "from_dict")
