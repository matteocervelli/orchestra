"""Admit one exact Slack command through Nexus and observe persisted results."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Final, cast
from uuid import UUID

Row = Mapping[str, object]
PROJECT: Final = "ratio"
ROLE: Final = "project-control"
ITEM_TYPE: Final = "project_control"
SOURCE_ID: Final = "nexus.project-control"
COMMAND: Final = "controllo ratio"
MAX_PAGE: Final = 100
MAX_LINES: Final = 12
MAX_BYTES: Final = 3500
EVENT_KEYS = ("channel", "thread_ts", "ts", "user", "text")
RECEIPT_KEYS = frozenset(
    ("schema_version", "item_id", "external_id", "revision", "status")
)
CONTEXT_KEYS = frozenset(EVENT_KEYS) | {
    "schema_version",
    "project",
    "command_revision",
    "config_sha256",
    "source_id",
    "external_id",
    "revision",
}
COMMAND_REVISION = re.compile(r"[A-Za-z0-9._-]{1,128}")
CONFIG_SHA256 = re.compile(r"[0-9a-f]{64}")
ADMISSION_STATUS = re.compile(r"[a-z][a-z_]{0,31}")
TIMESTAMP = re.compile(r"[0-9]{1,20}\.[0-9]{6}")
LINE_BREAK = re.compile(r"[\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")
HEADING = re.compile(r"\*ratio — [^*]+\*", re.IGNORECASE | re.ASCII)
BULLET = re.compile(r"• \*[^*:\n]+:\* [^*]+")
ACTION = re.compile(r"\*Da fare per te:\* [^*]+")
PARTIAL_MARKER = " · raccolta parziale"
FAILURE_SUMMARY = (
    "*Ratio — controllo non riuscito*\n\n"
    "• *Esito:* nessuna sintesi disponibile.\n\n"
    "*Da fare per te:* nulla ora."
)


class BridgeError(RuntimeError):
    """A safe, fixed diagnostic for a boundary with an uncertain outcome."""


@dataclass(frozen=True, slots=True)
class Binding:
    channel: str
    thread_ts: str
    user: str
    command_revision: str
    config_sha256: str
    enabled: bool = False

    def __post_init__(self) -> None:
        if (
            type(self.enabled) is not bool
            or not re.fullmatch(r"[CG][A-Z0-9]{2,39}", self.channel)
            or not TIMESTAMP.fullmatch(self.thread_ts)
            or not re.fullmatch(r"[UW][A-Z0-9]{2,39}", self.user)
            or not COMMAND_REVISION.fullmatch(self.command_revision)
            or not CONFIG_SHA256.fullmatch(self.config_sha256)
        ):
            raise ValueError("invalid project control binding")


@dataclass(frozen=True, slots=True)
class Reply:
    channel: str
    thread_ts: str
    reply_to_ts: str
    text: str


class Delivery(Enum):
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"


@dataclass(frozen=True, slots=True)
class WorkItemPage:
    items: tuple[Row, ...]
    incomplete: bool


@dataclass(frozen=True, slots=True)
class TickReport:
    seen: int = 0
    waiting: int = 0
    confirmed: int = 0
    deferred: int = 0
    incomplete: bool = False


def _event(raw: Row, binding: Binding) -> dict[str, str] | None:
    if raw.get("type") not in (None, "message") or raw.get("hidden"):
        return None
    if any(
        raw.get(key) is not None
        for key in ("bot_id", "bot_profile", "app_id", "subtype", "edited")
    ):
        return None
    envelope = {}
    for key in EVENT_KEYS:
        value = raw.get(key)
        if not isinstance(value, str):
            return None
        envelope[key] = value
    if not _matches_command_event(envelope, binding):
        return None
    return envelope


def _matches_command_event(envelope: Mapping[str, str], binding: Binding) -> bool:
    return (
        envelope["channel"] == binding.channel
        and envelope["thread_ts"] == binding.thread_ts
        and envelope["user"] == binding.user
        and envelope["ts"] != binding.thread_ts
        and TIMESTAMP.fullmatch(envelope["ts"]) is not None
        and envelope["text"].isascii()
        and envelope["text"] == COMMAND
    )


def _digest(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def _identities(
    event: Mapping[str, str], command_revision: str, config_sha256: str
) -> tuple[str, str]:
    anchor = [event[key] for key in ("channel", "thread_ts", "ts")]
    revision = {
        "schema_version": 1,
        "project": PROJECT,
        "user": event["user"],
        "channel": anchor[0],
        "thread_ts": anchor[1],
        "ts": anchor[2],
        "command_revision": command_revision,
        "config_sha256": config_sha256,
    }
    return _digest(anchor), _digest(revision)


def _canonical_uuid(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _schema_one(value: object) -> bool:
    return type(value) is int and value == 1


def _matches_receipt(receipt: Row, external_id: str, revision: str) -> bool:
    return (
        _schema_one(receipt.get("schema_version"))
        and _canonical_uuid(receipt.get("item_id"))
        and receipt.get("external_id") == external_id
        and receipt.get("revision") == revision
    )


def _valid_summary(text: str) -> bool:
    lines = text.split("\n")
    if (
        not _summary_size_ok(text)
        or not _summary_characters_ok(text)
        or not _summary_shape_ok(lines)
    ):
        return False
    bullets = [line for line in lines[1:-1] if line]
    return bool(bullets) and all(BULLET.fullmatch(line) for line in bullets)


def _summary_size_ok(text: str) -> bool:
    return len(text) <= MAX_BYTES and len(text.encode()) <= MAX_BYTES


def _summary_characters_ok(text: str) -> bool:
    return not (
        any(char in "<>|`" for char in text)
        or LINE_BREAK.search(text.replace("\n", ""))
        or any(
            unicodedata.category(char).startswith("C") for char in text if char != "\n"
        )
    )


def _summary_shape_ok(lines: list[str]) -> bool:
    return (
        3 <= len(lines) <= MAX_LINES
        and bool(HEADING.fullmatch(lines[0]))
        and bool(ACTION.fullmatch(lines[-1]))
    )


def _summary(payload: object) -> str:
    if not isinstance(payload, Mapping) or set(payload) != SUMMARY_KEYS:
        raise BridgeError("invalid project control summary")
    text, partial, exit_code = (
        payload[key] for key in ("output", "partial", "collector_exit_code")
    )
    if not _valid_summary_payload(payload, text, partial, exit_code):
        raise BridgeError("invalid project control summary")
    text = cast(str, text)
    if partial:
        first, sep, rest = text.partition("\n")
        if not first.endswith(PARTIAL_MARKER + "*") and first.endswith("*"):
            text = first[:-1] + PARTIAL_MARKER + "*" + sep + rest
    if not _valid_summary(text):
        raise BridgeError("invalid project control summary")
    return text


SUMMARY_KEYS = frozenset(
    {"schema_version", "project", "output", "partial", "collector_exit_code"}
)


def _valid_summary_payload(
    payload: Mapping[str, object], text: object, partial: object, exit_code: object
) -> bool:
    return (
        _schema_one(payload["schema_version"])
        and payload["project"] == PROJECT
        and isinstance(text, str)
        and type(partial) is bool
        and type(exit_code) is int
        and exit_code in (0, 2)
        and partial == (exit_code == 2)
    )


def _persisted_identity(
    row: Row, binding: Binding
) -> tuple[str, str, str, dict[str, str]] | None:
    context = row.get("context")
    item_id = row.get("id")
    if not isinstance(item_id, str) or not _valid_persisted_context(item_id, context):
        return None

    context_map = cast(Mapping[str, object], context)
    event = _event(context_map, binding)
    cmd_rev = context_map["command_revision"]
    cfg_hash = context_map["config_sha256"]
    if event is None or not _valid_revision_fields(cmd_rev, cfg_hash):
        return None
    external_id, revision = _identities(event, cast(str, cmd_rev), cast(str, cfg_hash))
    if any(
        observed.get("external_id") != external_id
        or observed.get("revision") != revision
        for observed in (row, context_map)
    ):
        return None
    return item_id, external_id, revision, event


def _valid_revision_fields(command_revision: object, config_sha256: object) -> bool:
    return (
        isinstance(command_revision, str)
        and COMMAND_REVISION.fullmatch(command_revision) is not None
        and isinstance(config_sha256, str)
        and CONFIG_SHA256.fullmatch(config_sha256) is not None
    )


def _valid_persisted_context(item_id: str, context: object) -> bool:
    return (
        _canonical_uuid(item_id)
        and isinstance(context, Mapping)
        and set(context) == CONTEXT_KEYS
        and _schema_one(context["schema_version"])
        and context["project"] == PROJECT
        and context["source_id"] == SOURCE_ID
        and context["text"] == COMMAND
    )


@dataclass(frozen=True, slots=True)
class SlackBridge:
    binding: Binding
    enqueue: Callable[[Row], Row]
    scan: Callable[[int], WorkItemPage]
    read: Callable[[str], Row]
    publish: Callable[[Reply], Delivery]

    def process_event(self, raw: Row) -> bool:
        """Return ownership only after Nexus returns the matching durable receipt."""
        if not self.binding.enabled:
            return False
        event = _event(raw, self.binding)
        if event is None:
            return False
        external_id, revision = _identities(
            event, self.binding.command_revision, self.binding.config_sha256
        )
        try:
            receipt = self.enqueue(event)
            status = receipt.get("status")
            if (
                set(receipt) == RECEIPT_KEYS
                and _matches_receipt(receipt, external_id, revision)
                and isinstance(status, str)
                and ADMISSION_STATUS.fullmatch(status)
            ):
                return True
        except Exception:
            # A post may have persisted even when its receipt was lost.
            pass
        raise BridgeError("project control admission unconfirmed")

    def tick(self, limit: int = MAX_PAGE) -> TickReport:
        """Observe one bounded page through the existing authenticated service."""
        if not self.binding.enabled:
            return TickReport()
        page = self._scan_page(limit)
        if page is None:
            return TickReport(incomplete=True)
        waiting, confirmed, deferred = self._count_outcomes(page)
        return TickReport(
            len(page.items), waiting, confirmed, deferred, page.incomplete
        )

    def _scan_page(self, limit: int) -> WorkItemPage | None:
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise ValueError("invalid project control scan limit")
        try:
            page = self.scan(limit)
            if len(page.items) > limit or type(page.incomplete) is not bool:
                raise BridgeError("invalid project control scan page")
            return page
        except Exception:
            return None

    def _count_outcomes(self, page: WorkItemPage) -> tuple[int, int, int]:
        waiting = confirmed = deferred = 0
        for row in page.items:
            try:
                outcome = self._observe(row)
            except Exception:
                deferred += 1
                continue
            if outcome is Delivery.CONFIRMED:
                confirmed += 1
            elif outcome is Delivery.UNCONFIRMED:
                deferred += 1
            elif outcome == "waiting":
                waiting += 1
        return waiting, confirmed, deferred

    def _observe(self, row: Row) -> Delivery | str | None:
        if not _is_control_item(row):
            return None
        identity = _persisted_identity(row, self.binding)
        if identity is None:
            return None
        item_id, external_id, revision, event = identity
        result = self.read(item_id)
        _validate_result(result, item_id, external_id, revision)
        status, payload, error = (
            result["status"],
            result["payload"],
            result["error_code"],
        )
        text = _result_text(status, payload, error)
        if text is None:
            return "waiting"
        return self.publish(
            Reply(event["channel"], event["thread_ts"], event["ts"], text)
        )


def _is_control_item(row: Row) -> bool:
    return (
        row.get("source_id") == SOURCE_ID
        and row.get("type") == ITEM_TYPE
        and row.get("agent_role") == ROLE
    )


def _validate_result(
    result: Row, item_id: str, external_id: str, revision: str
) -> None:
    if (
        set(result) != (RECEIPT_KEYS | {"payload", "error_code"})
        or not _matches_receipt(result, external_id, revision)
        or result["item_id"] != item_id
    ):
        raise BridgeError("invalid persisted project control result")


def _result_text(status: object, payload: object, error: object) -> str | None:
    if status in ("pending", "running") and payload is None and error is None:
        return None
    if status == "done" and error is None:
        return _summary(payload)
    if status in {"failed", "timeout"} and payload is None and isinstance(error, str):
        return FAILURE_SUMMARY
    raise BridgeError("invalid persisted project control result")
