"""The Slack bridge owns only the synthetic binding and persisted result."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from orchestra.project_control.slack_bridge import (
    Binding,
    BridgeError,
    Delivery,
    Reply,
    SlackBridge,
    WorkItemPage,
)

BINDING = Binding(
    channel="C012SYNTH01",
    thread_ts="1000000000.000001",
    user="U012SYNTH01",
    command_revision="collector-v1",
    config_sha256="a" * 64,
    enabled=True,
)
EVENT = {
    "channel": BINDING.channel,
    "thread_ts": BINDING.thread_ts,
    "ts": "1000000000.000002",
    "user": BINDING.user,
    "text": "controllo ratio",
}
ITEM_ID = "12345678-1234-4123-8123-123456789abc"
OUTPUT = (
    "*ratio — servizio sano*\n\n• *Copertura:* 11/11.\n\n*Da fare per te:* nulla ora."
)


def identities(
    event: dict[str, str] = EVENT, binding: Binding = BINDING
) -> dict[str, str]:
    anchor = [event[key] for key in ("channel", "thread_ts", "ts")]
    revision_values = {
        "schema_version": 1,
        "project": "ratio",
        "user": event["user"],
        "channel": anchor[0],
        "thread_ts": anchor[1],
        "ts": anchor[2],
        "command_revision": binding.command_revision,
        "config_sha256": binding.config_sha256,
    }
    return {
        "external_id": hashlib.sha256(
            json.dumps(anchor, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest(),
        "revision": hashlib.sha256(
            json.dumps(
                revision_values,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
    }


def receipt(event: dict[str, str] = EVENT) -> dict[str, object]:
    return {
        "schema_version": 1,
        "item_id": ITEM_ID,
        "status": "pending",
        **identities(event),
    }


def context(event=EVENT, binding=BINDING):
    return {
        **event,
        "text": "controllo ratio",
        "schema_version": 1,
        "project": "ratio",
        "source_id": "nexus.project-control",
        "command_revision": binding.command_revision,
        "config_sha256": binding.config_sha256,
        **identities(event, binding),
    }


class Ports:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.rows: list[dict[str, object]] = []
        self.replies: list[Reply] = []
        self.reads: list[str] = []
        self.delivery = Delivery.CONFIRMED
        self.enqueue_error = False
        self.receipt_changes: dict[str, object] = {}
        self.scan_incomplete = False
        self.observed: dict[str, object] = {}
        self.exists = True

    def enqueue(self, event):
        self.calls.append(dict(event))
        if self.enqueue_error:
            raise TimeoutError("private diagnostic")
        return {**receipt(dict(event)), **self.receipt_changes}

    def scan(self, limit):
        assert 1 <= limit <= 100
        return WorkItemPage(tuple(self.rows), self.scan_incomplete)

    def read(self, item_id):
        self.reads.append(item_id)
        if not self.exists:
            raise LookupError("private diagnostic")
        return self.observed

    def publish(self, reply):
        self.replies.append(reply)
        return self.delivery

    def bridge(self, binding=BINDING):
        return SlackBridge(binding, self.enqueue, self.scan, self.read, self.publish)

    def persisted(self, status="done", *, payload=None, row_changes=None, **observed):
        payload = (
            payload
            if payload is not None
            else {
                "schema_version": 1,
                "project": "ratio",
                "output": OUTPUT,
                "partial": False,
                "collector_exit_code": 0,
            }
        )
        self.observed = {
            **receipt(),
            "status": status,
            "payload": payload if status == "done" else None,
            "error_code": status if status in {"failed", "timeout"} else None,
            **observed,
        }
        self.rows = [
            {
                "id": ITEM_ID,
                "type": "project_control",
                "agent_role": "project-control",
                "source_id": "nexus.project-control",
                **identities(),
                "context": context(),
                "status": status,
                **(row_changes or {}),
            }
        ]


def test_matching_event_is_minimized_and_same_event_keeps_key() -> None:
    ports = Ports()
    bridge = ports.bridge()
    extra = {**EVENT, "extra": "untrusted"}
    assert bridge.process_event(extra)
    assert bridge.process_event(EVENT)
    assert ports.calls == [EVENT, EVENT]
    distinct = {**EVENT, "ts": "1000000000.000003"}
    assert bridge.process_event(distinct)
    assert identities(distinct)["external_id"] != identities()["external_id"]
    assert ports.replies == []


@pytest.mark.parametrize(
    "changes",
    [
        {"user": "U012SYNTH99"},
        {"channel": "C012SYNTH99"},
        {"thread_ts": "1000000000.000099"},
        {"text": "controllo alt"},
        {"text": "CONTROLLO RATIO"},
        {"text": "Controllo ratio"},
        {"text": " controllo ratio"},
        {"text": "controllo ratio "},
        {"text": "  controllo ratio  "},
        {"text": "/controllo ratio"},
        {"text": "per favore controllo ratio"},
        {"text": "controllo ratio grazie"},
        {"text": "controllo r\u0430tio"},
        {"text": "controllo\u200bratio"},
        {"text": ""},
        {"text": "controllo  ratio"},
        {"text": "controllo ratio\n"},
        {"text": "controllo ratio\n--write"},
        {"text": "controllo ratio; id"},
        {"text": "controllo ratio --enqueue"},
        {"text": '"controllo ratio"'},
        {"text": "`controllo ratio`"},
        {"text": "controllo\tratio"},
        {"text": "\tcontrollo ratio"},
        {"text": "\u00a0controllo ratio"},
        {"text": "controllo ratio\u2028"},
        {"ts": 1000000000.000002},
        {"ts": BINDING.thread_ts},
        {"bot_id": "B012SYNTH01"},
        {"bot_profile": {}},
        {"app_id": "A012SYNTH01"},
        {"subtype": "message_changed"},
        {"edited": {}},
        {"hidden": True},
        {"type": "app_mention"},
        {"thread_ts": None},
    ],
)
def test_unowned_or_unsafe_events_are_ignored(changes) -> None:
    ports = Ports()
    assert ports.bridge().process_event({**EVENT, **changes}) is False
    assert ports.calls == []


def test_disabled_binding_is_inert() -> None:
    ports = Ports()
    ports.persisted()
    bridge = ports.bridge(replace(BINDING, enabled=False))
    assert bridge.process_event(EVENT) is False
    assert bridge.tick().seen == 0
    assert not ports.calls and not ports.reads and not ports.replies


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": True},
        {"item_id": "non-durable"},
        {"external_id": "e" * 64},
        {"revision": "a" * 64},
        {"status": "queued-somewhere"},
    ],
)
def test_matching_malformed_receipt_is_owned_and_unconfirmed(changes) -> None:
    ports = Ports()
    ports.receipt_changes = changes
    with pytest.raises(BridgeError, match="admission"):
        ports.bridge().process_event(EVENT)


def test_uncertain_match_is_revisited_with_exact_identity() -> None:
    ports = Ports()
    ports.enqueue_error = True
    with pytest.raises(BridgeError, match="admission") as error:
        ports.bridge().process_event(EVENT)
    assert "private diagnostic" not in str(error.value)
    ports.enqueue_error = False
    assert ports.bridge().process_event(EVENT)
    assert ports.calls == [EVENT, EVENT]


@pytest.mark.parametrize("status", ["pending", "running"])
def test_pending_and_running_emit_no_reply(status) -> None:
    ports = Ports()
    ports.persisted(status)
    assert ports.bridge().tick().waiting == 1
    assert ports.reads == [ITEM_ID]
    assert not ports.replies


def test_restart_observes_persisted_done_and_routes_original_timestamp() -> None:
    ports = Ports()
    assert ports.bridge().process_event(EVENT)
    ports.persisted()
    assert ports.bridge().tick().confirmed == 1
    assert ports.replies == [
        Reply(BINDING.channel, BINDING.thread_ts, EVENT["ts"], OUTPUT)
    ]


def test_partial_is_visible_and_safe_failure_is_fixed() -> None:
    ports = Ports()
    ports.persisted(
        payload={
            "schema_version": 1,
            "project": "ratio",
            "output": OUTPUT,
            "partial": True,
            "collector_exit_code": 2,
        }
    )
    assert ports.bridge().tick().confirmed == 1
    assert "parziale" in ports.replies[0].text.splitlines()[0]
    for terminal in ("failed", "timeout"):
        ports.persisted(
            terminal, error_code="private diagnostic from an upstream response"
        )
        assert ports.bridge().tick().confirmed == 1
        failure = ports.replies[-1].text
        assert "*Da fare per te:*" in failure and "private diagnostic" not in failure


@pytest.mark.parametrize(
    "invalid",
    [
        {"output": OUTPUT.replace("11/11.", "à" * 1800)},
        {"output": OUTPUT.replace("11/11.", "<!here>")},
        {"output": OUTPUT.replace("11/11.", "a | b |")},
        {"output": OUTPUT.replace("11/11.", "`trace`")},
        {"output": OUTPUT.replace("11/11.", "test\r")},
        {"output": OUTPUT.replace("11/11.", "test\u2028")},
        {"output": OUTPUT.replace("11/11.", "test\ud800")},
        {"output": "\n".join([OUTPUT.splitlines()[0], *([""] * 12), OUTPUT])},
        {"output": OUTPUT.replace("Da fare per te", "Decisioni")},
        {"output": OUTPUT.replace("• *Copertura:*", "Copertura:")},
        {"partial": True},
        {"partial": 0},
        {"collector_exit_code": 2},
        {"collector_exit_code": False},
        {"collector_exit_code": 1},
        {"project": "other"},
        {"schema_version": True},
        {"extra": "raw"},
    ],
)
def test_unusable_results_never_published(invalid) -> None:
    ports = Ports()
    ports.persisted(
        payload={
            "schema_version": 1,
            "project": "ratio",
            "output": OUTPUT,
            "partial": False,
            "collector_exit_code": 0,
            **invalid,
        }
    )
    assert ports.bridge().tick().deferred == 1
    assert not ports.replies


@pytest.mark.parametrize(
    "change",
    [
        {"source_id": "other"},
        {"type": "coding"},
        {"agent_role": "cto"},
        {"revision": "e" * 64},
        {"context": {**context(), "project": "other"}},
        {"context": {**context(), "ts": "1000000000.000004"}},
        {"context": {**context(), "channel": "C012SYNTH99"}},
    ],
)
def test_recovery_refuses_unbound_rows_before_result_read(change) -> None:
    ports = Ports()
    ports.persisted(row_changes=change)
    assert ports.bridge().tick().confirmed == 0
    assert not ports.replies and not ports.reads


def test_missing_persistence_and_mismatched_authoritative_read_defer() -> None:
    ports = Ports()
    ports.persisted(item_id="22345678-1234-4123-8123-123456789abc")
    assert ports.bridge().tick().deferred == 1
    ports.persisted()
    ports.exists = False
    assert ports.bridge().tick().deferred == 1
    assert not ports.replies


def test_ambiguous_delivery_and_incomplete_scan_are_reported() -> None:
    ports = Ports()
    ports.persisted()
    ports.delivery = Delivery.UNCONFIRMED
    ports.scan_incomplete = True
    report = ports.bridge().tick()
    assert report.incomplete and report.deferred == 1 and report.confirmed == 0
    assert len(ports.replies) == 1


def test_persisted_original_revision_recovers_after_rotation() -> None:
    ports = Ports()
    ports.persisted()
    rotated = replace(BINDING, command_revision="collector-v2", config_sha256="b" * 64)
    assert ports.bridge(rotated).tick().confirmed == 1
    with pytest.raises(BridgeError, match="admission"):
        ports.bridge(rotated).process_event(EVENT)


@pytest.mark.parametrize("partial", [False, True])
def test_complete_formatted_payload_at_exact_utf8_limit(partial) -> None:
    ports = Ports()
    output = OUTPUT
    if partial:
        output = output.replace("sano*", "sano · raccolta parziale*")
    units = (3500 - len(output.encode())) // 2
    output = output.replace("11/11.", "à" * units + "11/11.")
    if len(output.encode()) == 3499:
        output = output.replace("11/11.", "11/11..")
    assert len(output.encode()) == 3500
    ports.persisted(
        payload={
            "schema_version": 1,
            "project": "ratio",
            "output": output,
            "partial": partial,
            "collector_exit_code": 2 if partial else 0,
        }
    )
    assert ports.bridge().tick().confirmed == 1
    assert ports.replies[0].text == output


def test_partial_legacy_marker_overflow_is_deferred_without_excerpt() -> None:
    ports = Ports()
    output = OUTPUT.replace("11/11.", "à" * 1710 + "11/11.")
    assert 3480 < len(output.encode()) <= 3500
    ports.persisted(
        payload={
            "schema_version": 1,
            "project": "ratio",
            "output": output,
            "partial": True,
            "collector_exit_code": 2,
        }
    )
    assert ports.bridge().tick().deferred == 1
    assert not ports.replies
