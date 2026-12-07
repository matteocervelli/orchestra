"""Bound interaction context and stable provenance helpers for Slack renaming."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from orchestra.slack_api import JsonObject

_SAFE_AUDIT_VALUE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")


@dataclass(frozen=True)
class BotIdentity:
    """Configured Slack authorship and the application that owns its token."""

    app: str
    user_id: str
    assistant: bool = False
    app_id: str | None = None
    bot_id: str | None = None


@dataclass
class ModalContext:
    correlation: str
    workspace: str
    actor: str
    channel: str
    timestamp: str
    identity: BotIdentity
    fingerprint: str
    opened_at: float
    view_id: str
    consumed: bool = False


@dataclass(frozen=True)
class Opening:
    correlation: str
    workspace: str
    actor: str
    channel: str
    timestamp: str
    identity: BotIdentity
    initial_value: str


def object_value(value: object) -> JsonObject | None:
    return value if isinstance(value, dict) else None


def string_value(values: object, key: str) -> str | None:
    mapping = object_value(values)
    value = mapping.get(key) if mapping is not None else None
    return value if isinstance(value, str) and value else None


def audit_value(value: str | None) -> str:
    return value if value is not None and _SAFE_AUDIT_VALUE.fullmatch(value) else "-"


def root_fingerprint(root: JsonObject) -> str:
    stable = {
        key: root.get(key)
        for key in (
            "ts",
            "thread_ts",
            "user",
            "app_id",
            "bot_id",
            "subtype",
            "text",
            "blocks",
            "attachments",
            "assistant_app_thread",
        )
        if key in root
    }
    encoded = json.dumps(
        stable, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()
