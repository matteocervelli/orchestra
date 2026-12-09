"""Opt-in callback wiring for the existing Orchestra Slack service."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import tomllib
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from .slack_bridge import (
    PROJECT,
    TIMESTAMP,
    Binding,
    BridgeError,
    Delivery,
    Reply,
    Row,
    SlackBridge,
    TickReport,
)

if TYPE_CHECKING:
    from .nexus_port import ServiceClient


CONFIG_FIELDS = frozenset(
    {
        "enabled",
        "project",
        "channel",
        "thread_ts",
        "user",
        "command_revision",
        "config_sha256",
        "executable",
        "collector_config",
    }
)
ApiCall = Callable[[str, str, dict[str, object]], Row]
MessageCallback = Callable[[Row, ApiCall], bool]
SweepCallback = Callable[[Row, str, str], Row | None]
PublicationPreflight = Callable[[Reply], Delivery | None]
MAX_LEDGER_BYTES = 16 * 1024 * 1024
RECOVERY_MARGIN_SECONDS = 120
MAX_CHANNELS_BYTES = 64 * 1024


class SharedLock(Protocol):
    def __call__(_self, _path: Path, *, shared: bool) -> AbstractContextManager[object]:
        del _path, shared
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    binding: Binding
    executable: Path
    collector_config: Path


class Listener(Protocol):
    process_message: MessageCallback
    poll_dm: Callable[[], None]


class SlackQueue(Protocol):
    sweep_row: SweepCallback


def _string(config: Mapping[str, object], key: str) -> str:
    value = config.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError("invalid project control binding")
    return value


def _absolute_path(config: Mapping[str, object], key: str) -> Path:
    value = _string(config, key)
    path = Path(value)
    if not path.is_absolute() or re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError("invalid project control binding path")
    return path


def load_config(path: Path) -> RuntimeConfig | None:
    """Read explicitly supplied, non-secret TOML. Absence and off are inert."""
    try:
        with path.open("rb") as handle:
            contents = handle.read(16_385)
        if len(contents) > 16_384:
            raise ValueError("invalid project control binding size")
        config = tomllib.loads(contents.decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise ValueError("invalid project control binding") from None

    enabled = config.get("enabled", False)
    if enabled is False:
        return None
    if (
        enabled is not True
        or set(config) != CONFIG_FIELDS
        or config.get("project") != PROJECT
    ):
        raise ValueError("invalid project control binding")
    binding = Binding(
        channel=_string(config, "channel"),
        thread_ts=_string(config, "thread_ts"),
        user=_string(config, "user"),
        command_revision=_string(config, "command_revision"),
        config_sha256=_string(config, "config_sha256"),
        enabled=True,
    )
    return RuntimeConfig(
        binding,
        _absolute_path(config, "executable"),
        _absolute_path(config, "collector_config"),
    )


def _read_receipt(
    path: Path, lock: SharedLock, key: str
) -> tuple[object, float | None]:
    with lock(path.with_suffix(".lock"), shared=True):
        try:
            with path.open("rb") as handle:
                contents = handle.read(MAX_LEDGER_BYTES + 1)
            legacy_time = path.stat().st_mtime
        except FileNotFoundError:
            return None, None
        if len(contents) > MAX_LEDGER_BYTES:
            raise ValueError("invalid reply ledger size")
        state: object = json.loads(contents)
        if not isinstance(state, dict):
            raise ValueError("invalid reply ledger")
        if key in state and not isinstance(state[key], dict):
            raise ValueError("invalid reply receipt")
        return state.get(key), legacy_time


def _reply_digest(reply: Reply) -> str:
    # Existing ReplyLedger ignores role signature fields and the explicit source.
    payload = {
        "channel": reply.channel,
        "thread_ts": reply.thread_ts,
        "text": reply.text,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _number(value: object) -> float | None:
    if (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    ):
        return float(value)
    return None


def _delivered_timestamp(value: object, reply: Reply) -> bool:
    return (
        isinstance(value, str)
        and value not in (reply.reply_to_ts, reply.thread_ts)
        and TIMESTAMP.fullmatch(value) is not None
    )


def _receipt_status(
    receipt: object,
    legacy_time: float | None,
    reply: Reply,
    now: float,
    receipt_seconds: int,
) -> Delivery | None:
    if receipt is None or receipt == {}:
        return None
    if not isinstance(receipt, dict):
        return Delivery.UNCONFIRMED
    if not _receipt_fresh(receipt, legacy_time, now, receipt_seconds):
        return Delivery.UNCONFIRMED
    digest = _reply_digest(reply)
    if receipt.get("pending") is True:
        return _pending_receipt_status(receipt, digest, now)
    return _delivered_receipt_status(receipt, digest, reply)


def _receipt_fresh(
    receipt: dict[str, object], legacy_time: float | None, now: float, retention: int
) -> bool:
    updated = _number(receipt.get("updated_at", receipt.get("started_at", legacy_time)))
    return updated is not None and 0 <= now - updated < retention


def _pending_receipt_status(
    receipt: dict[str, object], digest: str, now: float
) -> Delivery | None:
    expires = _number(receipt.get("expires_at"))
    if receipt.get("digest") == digest and expires is not None and expires <= now:
        return None
    return Delivery.UNCONFIRMED


def _delivered_receipt_status(
    receipt: dict[str, object], digest: str, reply: Reply
) -> Delivery:
    seen = receipt.get("seen", [receipt.get("digest")])
    timestamp = receipt.get("ts")
    if (
        isinstance(seen, list)
        and digest in seen
        and _delivered_timestamp(timestamp, reply)
    ):
        return Delivery.CONFIRMED
    return Delivery.UNCONFIRMED


def ledger_preflight(
    path: Path,
    lock: SharedLock,
    voice_allowed: Callable[[Reply], bool],
    *,
    receipt_seconds: int,
    clock: Callable[[], float] = time.time,
) -> PublicationPreflight:
    """Read existing receipts without saving and bound recovery to their retention."""
    if type(receipt_seconds) is not int or receipt_seconds <= RECOVERY_MARGIN_SECONDS:
        raise ValueError("invalid project control ledger retention")

    def check(reply: Reply) -> Delivery | None:
        try:
            now = clock()
            key = f"notify:{reply.channel}:{reply.reply_to_ts}"
            receipt, legacy_time = _read_receipt(path, lock, key)
            status = _receipt_status(receipt, legacy_time, reply, now, receipt_seconds)
            if status is not None:
                return status
            age = Decimal(str(now)) - Decimal(reply.reply_to_ts)
            if 0 <= age < receipt_seconds - RECOVERY_MARGIN_SECONDS and voice_allowed(
                reply
            ):
                return None
        except (OSError, ValueError, ArithmeticError):
            pass
        return Delivery.UNCONFIRMED

    return check


def ledger_publisher(
    api: ApiCall, *, preflight: PublicationPreflight | None = None
) -> Callable[[Reply], Delivery]:
    """Call the existing thread voice and explicit reply ledger entrypoint."""

    def publish(reply: Reply) -> Delivery:
        if preflight is not None:
            outcome = preflight(reply)
            if outcome is not None:
                return outcome
        response = api(
            "notify",
            "chat.postMessage",
            {
                "channel": reply.channel,
                "thread_ts": reply.thread_ts,
                "reply_to_ts": reply.reply_to_ts,
                "text": reply.text,
            },
        )
        timestamp = response.get("ts")
        if response.get("ok") is True and _delivered_timestamp(timestamp, reply):
            return Delivery.CONFIRMED
        return Delivery.UNCONFIRMED

    return publish


def install(
    listener: Listener,
    queue: SlackQueue,
    bridge: SlackBridge,
    report: Callable[[TickReport], None],
) -> None:
    """Compose callbacks before the existing socket and sweep workers start."""
    if not bridge.binding.enabled:
        return
    previous_message = listener.process_message
    previous_sweep_row = queue.sweep_row
    previous_poll = listener.poll_dm
    if not all(
        callable(callback)
        for callback in (previous_message, previous_sweep_row, previous_poll)
    ):
        raise ValueError("unsupported project control callback shape")

    def process_message(event: Row, api: ApiCall) -> bool:
        return bridge.process_event(event) or previous_message(event, api)

    def sweep_row(event: Row, channel: str, name: str) -> Row | None:
        if bridge.process_event({**event, "channel": channel}):
            return None
        return previous_sweep_row(event, channel, name)

    def poll_dm() -> None:
        try:
            previous_poll()
        finally:
            report(bridge.tick())

    listener.process_message = process_message
    queue.sweep_row = sweep_row
    listener.poll_dm = poll_dm


class ServiceSlackAPI(Protocol):
    call: ApiCall

    def _tmux_session(_self) -> str | None: ...


class VoiceRegistry(Protocol):
    def allowed(
        _self, _channel: str, _thread: str, _channels: Row
    ) -> list[str] | None: ...


class VoiceModule(Protocol):
    CHANNELS: Path
    DISABLED: Path
    REGISTRY: VoiceRegistry
    SESSION_ROLES: Mapping[str | None, str]
    locked: SharedLock


class Ledger(Protocol):
    path: Path

    def publish(
        _self,
        _app: str,
        _args: Row,
        _send: Callable[..., Row],
        *,
        actor_role: str | None = None,
    ) -> Row:
        del _app, _args, _send, actor_role
        raise NotImplementedError


class LedgerModule(Protocol):
    LEDGER: Ledger
    RECEIPT_SECONDS: int


def _voice_permits(voice: VoiceModule, api: ServiceSlackAPI, reply: Reply) -> bool:
    if voice.DISABLED.exists():
        return True
    with voice.CHANNELS.open("rb") as handle:
        contents = handle.read(MAX_CHANNELS_BYTES + 1)
    if len(contents) > MAX_CHANNELS_BYTES:
        return False
    channels: object = json.loads(contents)
    if not isinstance(channels, dict):
        return False
    allowed = voice.REGISTRY.allowed(reply.channel, reply.thread_ts, channels)
    role = voice.SESSION_ROLES.get(api._tmux_session(), "cto")
    return allowed is None or role in allowed


def _existing_client() -> ServiceClient:
    factory = import_module("nexus.project_status")._client
    return cast("ServiceClient", factory())


def _service_publisher() -> Callable[[Reply], Delivery]:
    api = cast(ServiceSlackAPI, import_module("slack_api"))
    voice = cast(VoiceModule, import_module("thread_voice"))
    receipts = cast(LedgerModule, import_module("slack_replies"))
    preflight = ledger_preflight(
        receipts.LEDGER.path,
        voice.locked,
        lambda reply: _voice_permits(voice, api, reply),
        receipt_seconds=receipts.RECEIPT_SECONDS,
        clock=time.time,
    )

    def publish_via_reply_ledger(app: str, method: str, args: Row) -> Row:
        if app != "notify" or method != "chat.postMessage":
            raise ValueError("unsupported project control Slack publication")
        role = voice.SESSION_ROLES.get(api._tmux_session(), "cto")
        return receipts.LEDGER.publish(app, args, api.call, actor_role=role)

    return ledger_publisher(publish_via_reply_ledger, preflight=preflight)


def configure_service(
    listener: Listener,
    queue: SlackQueue,
    root: Path,
    log: Callable[[str], None],
    *,
    client_factory: Callable[[], ServiceClient] | None = None,
) -> None:
    """Install only when the operator supplied an enabled, trusted binding."""
    config = load_config(root / "scratch" / "slack" / "project-control-binding.toml")
    if config is None:
        return
    from .nexus_port import connect

    try:
        client = (client_factory or _existing_client)()
        ports = connect(client, config)
        publish = _service_publisher()
    except Exception:
        raise BridgeError("project control runtime unavailable") from None

    def report(tick: TickReport) -> None:
        if tick.incomplete or tick.deferred:
            log(
                f"project control observation incomplete={tick.incomplete} "
                f"deferred={tick.deferred}"
            )

    install(
        listener,
        queue,
        SlackBridge(config.binding, ports.enqueue, ports.scan, ports.read, publish),
        report,
    )
