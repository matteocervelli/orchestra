"""Bounded in-memory protocol session; no launcher, credentials or live bootstrap.

The trusted caller owns admission. A session begins before handshake and keeps
its allocator, ledger and framing for its entire connection generation.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib.resources import files
from threading import Lock
from typing import Any, Protocol

from orchestra.parent_restore_contracts import GoalState, SessionState

PINS = {
    "ThreadReadResponse.json": (
        "1bfe56f686a9810f9e28ff7e025b2d30662866f140f7430d606a03638e01c5a8"
    ),
    "ThreadGoalGetResponse.json": (
        "f610000963194731c96ce2b45e46722ca700f1b6ccc1fc55a2fd95e526018fd9"
    ),
    "ServerNotification.json": (
        "e21533d2f9bd7ad554f8aeb1f8ac3fac912668ff0a02ceed2c82bb32e55538a6"
    ),
}


class ObservationError(ValueError):
    """Fixed diagnostic code only; never attach provider payloads."""


class RpcError(ObservationError):
    """A correlated provider error, without its private message or data."""


class Channel(Protocol):
    @property
    def generation(self) -> str: ...

    def write(self, frame: bytes, deadline_ns: int) -> None: ...

    def read(self, deadline_ns: int) -> tuple[str, bytes]: ...


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ObservationError("invalid_json")
        result[key] = value
    return result


def _constant(value: str) -> None:
    raise ObservationError("invalid_json")


def _float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ObservationError("invalid_json")
    return result


def decode(raw: bytes) -> Any:
    try:
        return json.loads(
            raw, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_float
        )
    except (ValueError, UnicodeError, RecursionError):
        raise ObservationError("invalid_json") from None


def load_schemas() -> dict[str, Any]:
    result = {}
    for name, digest in PINS.items():
        try:
            raw = (
                files("orchestra").joinpath("_schemas", "codex_0164", name).read_bytes()
            )
        except OSError:
            raise ObservationError("schema_unavailable") from None
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ObservationError("schema_pin")
        result[name] = decode(raw)
    return result


_SCHEMA_KEYWORDS = {
    "$schema",
    "$ref",
    "definitions",
    "title",
    "description",
    "default",
    "format",
    "type",
    "enum",
    "properties",
    "required",
    "items",
    "additionalProperties",
    "oneOf",
    "anyOf",
    "allOf",
    "minimum",
}


def _validate_combinators(
    value: Any, schema: dict[str, Any], root: Any, depth: int
) -> None:
    for operator in ("oneOf", "anyOf", "allOf"):
        if operator not in schema:
            continue
        matches = 0
        for option in schema[operator]:
            try:
                validate(value, option, root, depth + 1)
                matches += 1
            except ObservationError:
                pass
        required = len(schema[operator]) if operator == "allOf" else 1
        valid = matches >= 1 if operator == "anyOf" else matches == required
        if not valid:
            raise ObservationError("schema_invalid")


def _validate_scalar(value: Any, schema: dict[str, Any]) -> None:
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    types = {
        "null": value is None,
        "object": type(value) is dict,
        "array": type(value) is list,
        "string": type(value) is str,
        "integer": type(value) is int,
        "number": type(value) in (int, float),
        "boolean": type(value) is bool,
    }
    if kinds and not any(types.get(kind, False) for kind in kinds):
        raise ObservationError("schema_invalid")
    _validate_scalar_limits(value, schema)


def _validate_scalar_limits(value: Any, schema: dict[str, Any]) -> None:
    if "enum" in schema and not any(
        type(value) is type(item) and value == item for item in schema["enum"]
    ):
        raise ObservationError("schema_invalid")
    if (
        "minimum" in schema
        and type(value) in (int, float)
        and value < schema["minimum"]
    ):
        raise ObservationError("schema_invalid")


def _validate_children(
    value: Any, schema: dict[str, Any], root: Any, depth: int
) -> None:
    if isinstance(value, dict):
        if any(key not in value for key in schema.get("required", [])):
            raise ObservationError("schema_invalid")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            validate(item, properties.get(key, additional), root, depth + 1)
    if isinstance(value, list) and "items" in schema:
        for item in value:
            validate(item, schema["items"], root, depth + 1)


def validate(value: Any, schema: Any, root: Any = None, depth: int = 0) -> None:
    """Pinned structural subset promoted from the offline consumer, fail closed."""
    if depth > 64 or schema is False:
        raise ObservationError("schema_invalid")
    if schema is True:
        return
    if not isinstance(schema, dict) or schema.keys() - _SCHEMA_KEYWORDS:
        raise ObservationError("schema_keyword")
    root = schema if root is None else root
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/definitions/"):
            raise ObservationError("schema_ref")
        validate(value, root["definitions"][ref.split("/")[-1]], root, depth + 1)
    _validate_combinators(value, schema, root, depth)
    _validate_scalar(value, schema)
    _validate_children(value, schema, root, depth)


class CodexProtocolSession:
    """Created fresh before handshake; cannot adopt serialized protocol state."""

    def __init__(self, channel: Channel, clock: Callable[[], int]) -> None:
        self._channel, self._clock = channel, clock
        self._generation = channel.generation
        self._next = 1
        self._pending: tuple[int, str, str | None] | None = None
        self._completed: set[int] = set()
        self._buffer = bytearray()
        self._messages: deque[Any] = deque()
        self._lock = Lock()
        self._lease: object | None = None
        self._allowed: frozenset[str] = frozenset()
        self._initialized = False
        self._valid = True
        self._schemas: dict[str, Any] = {}
        self._stdout = self._stderr = self._notifications = 0
        self.warnings = 0

    @property
    def next_id(self) -> int:
        return self._next

    @property
    def completed_ids(self) -> frozenset[int]:
        return frozenset(self._completed)

    @property
    def valid(self) -> bool:
        return self._valid and self._channel.generation == self._generation

    def invalidate(self) -> None:
        self._valid = False

    def _check(self, deadline_ns: int) -> None:
        if not self.valid:
            self.invalidate()
            raise ObservationError("session_invalid")
        if self._clock() >= deadline_ns:
            raise ObservationError("deadline")

    def initialize(self, params: dict[str, Any], deadline_ns: int) -> dict[str, Any]:
        """Protocol-only handshake on the fresh channel; admission is external."""
        if not self._lock.acquire(blocking=False):
            raise ObservationError("session_busy")
        try:
            if self._initialized or self._next != 1:
                raise ObservationError("handshake_state")
            self._schemas = load_schemas()
            result = self._exchange("initialize", params, deadline_ns)
            self._write({"method": "initialized"}, deadline_ns)
            self._initialized = True
            return result
        except Exception:
            self.invalidate()
            raise ObservationError("handshake_failed") from None
        finally:
            self._lock.release()

    @contextmanager
    def acquire(self, allowed: frozenset[str], deadline_ns: int) -> Iterator[object]:
        if not self._lock.acquire(blocking=False):
            raise ObservationError("session_busy")
        try:
            self._check(deadline_ns)
            if not self._initialized or self._pending or self._buffer or self._messages:
                raise ObservationError("session_not_quiescent")
            self._lease, self._allowed = object(), allowed
            try:
                yield self._lease
                self._check(deadline_ns)
                if self._pending or self._buffer or self._messages:
                    self.invalidate()
                    raise ObservationError("session_residue")
            except BaseException:
                self.invalidate()
                raise
        finally:
            self._lease, self._allowed = None, frozenset()
            self._lock.release()

    def _write(self, message: dict[str, Any], deadline_ns: int) -> None:
        self._check(deadline_ns)
        self._channel.write(
            json.dumps(message, allow_nan=False).encode() + b"\n", deadline_ns
        )
        self._check(deadline_ns)

    def _feed(self, stream: str, chunk: bytes) -> None:
        if type(chunk) is not bytes or stream not in {"stdout", "stderr"} or not chunk:
            raise ObservationError("channel_eof")
        if stream == "stderr":
            self._stderr += len(chunk)
            if self._stderr > 65536:
                raise ObservationError("stderr_cap")
            return
        self._stdout += len(chunk)
        if self._stdout > 4194304:
            raise ObservationError("stdout_cap")
        self._buffer.extend(chunk)
        while b"\n" in self._buffer:
            line, _, rest = self._buffer.partition(b"\n")
            if len(line) > 1048576:
                raise ObservationError("frame_cap")
            self._buffer = bytearray(rest)
            self._messages.append(decode(bytes(line)))
        if len(self._buffer) > 1048576:
            raise ObservationError("frame_cap")

    def _notification(self, message: dict[str, Any]) -> None:
        self._notifications += 1
        if self._notifications > 256:
            raise ObservationError("notification_cap")
        method = message.get("method")
        if type(method) is str and method.startswith(("turn/", "item/")):
            raise ObservationError("unsolicited_execution")
        if method not in {
            "configWarning",
            "remoteControl/status/changed",
            "thread/started",
            "thread/status/changed",
        }:
            raise ObservationError("notification_unknown")
        schema = self._schemas["ServerNotification.json"]
        branches = [
            b for b in schema["oneOf"] if b["properties"]["method"]["enum"] == [method]
        ]
        validate(message, branches[0], schema)
        self._validate_notification(method, message["params"])

    def _validate_notification(self, method: str, params: dict[str, Any]) -> None:
        if method == "configWarning":
            self.warnings += 1
            return
        if method == "remoteControl/status/changed":
            if params["status"] != "disabled":
                raise ObservationError("remote_control")
            return
        thread = params.get("thread")
        identifier = params["threadId"] if thread is None else thread["id"]
        if identifier not in self._allowed or (thread is not None and thread["turns"]):
            raise ObservationError("notification_unbound")

    def _next_message(self, deadline_ns: int) -> Any:
        while not self._messages:
            stream, chunk = self._channel.read(deadline_ns)
            self._check(deadline_ns)
            self._feed(stream, chunk)
        return self._messages.popleft()

    def _response_result(
        self, message: Any, identifier: int, method: str
    ) -> dict[str, Any]:
        if type(message) is not dict:
            raise ObservationError("invalid_envelope")
        self._correlate_response(message, identifier)
        result = self._extract_result(message)
        self._validate_method_result(result, method)
        return result

    def _correlate_response(self, message: dict[str, Any], identifier: int) -> None:
        if (
            type(message.get("id")) is not int
            or message["id"] != identifier
            or message["id"] in self._completed
            or ("result" in message) == ("error" in message)
        ):
            raise ObservationError("response_correlation")
        self._completed.add(identifier)
        self._pending = None

    def _extract_result(self, message: dict[str, Any]) -> dict[str, Any]:
        if "error" in message:
            error = message["error"]
            if type(error) is not dict or type(error.get("code")) is not int:
                raise ObservationError("invalid_error")
            raise RpcError("rpc_error")
        result = message["result"]
        if type(result) is not dict:
            raise ObservationError("invalid_result")
        return result

    def _validate_method_result(self, result: dict[str, Any], method: str) -> None:
        if method != "initialize":
            name = (
                "ThreadReadResponse.json"
                if method == "thread/read"
                else "ThreadGoalGetResponse.json"
            )
            validate(result, self._schemas[name])

    def _exchange(
        self, method: str, params: dict[str, Any], deadline_ns: int
    ) -> dict[str, Any]:
        self._check(deadline_ns)
        if self._pending or self._next > 4096:
            raise ObservationError("ledger_cap")
        identifier = self._next
        self._next += 1
        self._pending = identifier, method, params.get("threadId")
        self._write(dict(id=identifier, method=method, params=params), deadline_ns)
        while True:
            self._check(deadline_ns)
            message = self._next_message(deadline_ns)
            if type(message) is not dict:
                raise ObservationError("invalid_envelope")
            if "id" not in message:
                self._notification(message)
                continue
            return self._response_result(message, identifier, method)

    def rpc(
        self, lease: object, method: str, identifier: str, deadline_ns: int
    ) -> dict[str, Any]:
        if lease is not self._lease or lease is None or identifier not in self._allowed:
            raise ObservationError("lease_invalid")
        if method not in {"thread/read", "thread/goal/get"}:
            raise ObservationError("request_forbidden")
        params: dict[str, Any] = {"threadId": identifier}
        if method == "thread/read":
            params["includeTurns"] = False
        try:
            return self._exchange(method, params, deadline_ns)
        except RpcError:
            raise
        except Exception:
            self.invalidate()
            raise ObservationError("protocol_invalid") from None

    def _metadata(
        self, payload: dict[str, Any], identifier: str, cwd: str
    ) -> dict[str, Any]:
        thread = payload["thread"]
        if not isinstance(thread, dict):
            raise ObservationError("identity_invalid")
        if (
            thread["id"] != identifier
            or thread["cwd"] != cwd
            or thread["turns"]
            or thread.get("parentThreadId") is not None
            or (isinstance(thread["source"], dict) and "subAgent" in thread["source"])
        ):
            raise ObservationError("identity_invalid")
        return thread  # Active metadata is an observation, not a newly started turn.

    def observe(
        self, lease: object, identifier: str, cwd: str, deadline_ns: int
    ) -> tuple[SessionState, GoalState]:
        try:
            before = self._metadata(
                self.rpc(lease, "thread/read", identifier, deadline_ns), identifier, cwd
            )
        except RpcError:
            return SessionState.UNKNOWN, GoalState.UNKNOWN
        state = GoalState.UNKNOWN
        try:
            result = self.rpc(lease, "thread/goal/get", identifier, deadline_ns)
            if "goal" in result:
                goal = result["goal"]
                if goal is None:
                    state = GoalState.NONE
                elif goal["threadId"] != identifier:
                    raise ObservationError("identity_invalid")
                else:
                    state = {
                        "paused": GoalState.PAUSED,
                        "active": GoalState.RUNNING,
                    }.get(goal["status"], GoalState.UNKNOWN)
        except RpcError:
            pass
        try:
            after = self._metadata(
                self.rpc(lease, "thread/read", identifier, deadline_ns), identifier, cwd
            )
        except RpcError:
            return SessionState.UNKNOWN, GoalState.UNKNOWN
        if before["sessionId"] != after["sessionId"]:
            raise ObservationError("identity_invalid")
        if state is GoalState.NONE and "active" in {
            before["status"]["type"],
            after["status"]["type"],
        }:
            state = GoalState.UNKNOWN
        return SessionState.PRESENT, state
