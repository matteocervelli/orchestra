from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from orchestra.role_events import (
    RoleEventError,
    parse_role_event,
    validate_role_event,
)


def envelope(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "schema_version": 1,
        "da": "pm-example",
        "a": "cto",
        "tipo": "escalation",
        "slug": "example-42",
        "testo": "Serve una decisione.\nLe opzioni sono nel payload.",
        "link": "https://example.test/decisions/42",
        "priorità": "P1",
        "scadenza": "2030-01-02T03:04:05+01:00",
    }
    return {**row, **overrides}


def test_read_valid_envelope_preserves_metadata() -> None:
    row = envelope(
        ts="2030-01-01T10:00:00Z",
        payload={"opzioni": ["A", "B"], "raccomandazione": "A"},
    )

    validate_role_event(row)
    line = json.dumps(row, ensure_ascii=False).encode("utf-8")
    event = parse_role_event(line)

    assert event.da == "pm-example"
    assert event.a == "cto"
    assert event.tipo == "escalation"
    assert event.slug == "example-42"
    assert event.testo == row["testo"]
    assert event.link == row["link"]
    assert event.priorita == "P1"
    assert event.scadenza == row["scadenza"]
    assert event.raw == row


def test_new_envelope_accepts_explicit_nulls_for_absent_values() -> None:
    row = envelope(slug=None, link=None, priorità=None, scadenza=None)
    validate_role_event(row)
    event = parse_role_event(json.dumps(row))

    assert event.slug is event.link is event.priorita is event.scadenza is None


@pytest.mark.parametrize(
    "field", ["da", "a", "tipo", "slug", "testo", "link", "priorità", "scadenza"]
)
def test_new_envelope_requires_every_common_field(field: str) -> None:
    row = envelope()
    del row[field]

    with pytest.raises(RoleEventError, match=field):
        parse_role_event(json.dumps(row))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", 2),
        ("schema_version", True),
        ("da", ""),
        ("a", " \t"),
        ("tipo", 7),
        ("slug", "../lane"),
        ("testo", None),
        ("link", "/relative/path"),
        ("link", "https://"),
        ("link", "https://example.test:bad"),
        ("link", "https://example.test/a b"),
        ("priorità", "soon"),
        ("scadenza", "2030-01-02"),
        ("scadenza", "2030-01-02T03:04:05"),
        ("scadenza", "2030-02-31T03:04:05Z"),
        ("scadenza", "2030-01-02T03:04:05+01:60"),
        ("ts", 42),
        ("payload", ["A", "B"]),
        ("payload", {"invalid": float("inf")}),
        ("unexpected", True),
    ],
)
def test_invalid_envelope_identifies_field(field: str, value: object) -> None:
    with pytest.raises(RoleEventError, match=field):
        validate_role_event(envelope(**{field: value}))


def test_validator_requires_a_version_for_new_records() -> None:
    row = envelope()
    del row["schema_version"]

    with pytest.raises(RoleEventError, match="schema_version"):
        validate_role_event(row)


def test_validator_requires_an_object() -> None:
    with pytest.raises(RoleEventError, match="JSON object"):
        validate_role_event([envelope()])


@pytest.mark.parametrize(
    "payload",
    [
        {1: "numeric"},
        {1: "numeric", "1": "string"},
        {"nested": [{"valid": True}, {2: "invalid"}]},
    ],
)
def test_payload_rejects_non_string_object_keys(payload: object) -> None:
    with pytest.raises(RoleEventError, match="string keys"):
        validate_role_event(envelope(payload=payload))


def test_payload_wraps_circular_reference_as_role_event_error() -> None:
    payload: dict[str, object] = {}
    payload["self"] = payload

    with pytest.raises(RoleEventError, match="payload"):
        validate_role_event(envelope(payload=payload))


def test_payload_validates_deep_nesting_without_raw_recursion_error() -> None:
    payload: dict[str, object] = {}
    current = payload
    for _ in range(sys.getrecursionlimit() + 100):
        nested: dict[str, object] = {}
        current["nested"] = nested
        current = nested

    validate_role_event(envelope(payload=payload))


def test_legacy_record_without_recipient_or_slug() -> None:
    row = {"da": "pm-example", "tipo": "update", "testo": "Sintesi.", "ts": 123.45}

    event = parse_role_event(json.dumps(row))

    assert (event.da, event.a, event.tipo, event.testo) == (
        "pm-example",
        "cto",
        "update",
        "Sintesi.",
    )
    assert event.slug is event.link is event.priorita is event.scadenza is None
    assert event.raw == row


def test_legacy_aliases_and_structured_escalation() -> None:
    row = {
        "from": "pm-example",
        "to": "reviewer",
        "kind": "decision",
        "message": "Scegli una delle opzioni.",
        "at_utc": "2030-01-01T00:00:00Z",
        "lane_slug": "example-42",
        "url": "https://example.test/decisions/42",
        "priority": "high",
        "decisione_richiesta_entro": "2030-01-02T00:00:00Z",
        "opzioni": [{"id": "A"}, {"id": "B"}],
        "prove": ["https://example.test/evidence"],
        "raccomandazione": "A",
        "event_id": "example-event",
    }

    event = parse_role_event(json.dumps(row))

    assert (event.da, event.a, event.tipo, event.testo) == (
        "pm-example",
        "reviewer",
        "decision",
        "Scegli una delle opzioni.",
    )
    assert event.slug == "example-42"
    assert event.link == "https://example.test/decisions/42"
    assert event.priorita == "high"
    assert event.scadenza == "2030-01-02T00:00:00Z"
    assert event.raw == row


def test_legacy_record_prefers_canonical_fields_over_aliases() -> None:
    row = {
        "da": "pm-example",
        "a": "cto",
        "tipo": "update",
        "testo": "Sintesi.",
        "text": "Other representation",
        "destinatario": "reviewer",
    }

    event = parse_role_event(json.dumps(row))

    assert event.testo == "Sintesi."
    assert event.a == "cto"
    assert event.raw == row


def test_legacy_structured_report_without_text() -> None:
    row = {
        "da": "worktree-gc",
        "tipo": "worktree-gc-riepilogo",
        "at": "2030-01-01T00:00:00Z",
        "totale_per_classe": {"pulito": 2},
    }

    event = parse_role_event(json.dumps(row))

    assert event.a == "cto"
    assert event.testo is None
    assert event.raw == row


def test_mixed_jsonl_can_be_read_without_rewriting(tmp_path: Path) -> None:
    path = tmp_path / "role-inbox.jsonl"
    records = [
        {"from": "example", "message": "Aggiornamento", "at_utc": "2030-01-01"},
        envelope(ts="2030-01-01T10:00:00Z"),
        {"da": "pm-example", "tipo": "nota", "testo": "Verifica conclusa."},
    ]
    contents = "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in records
    ).encode("utf-8")
    path.write_bytes(contents)

    with path.open(encoding="utf-8") as stream:
        events = [parse_role_event(line) for line in stream]

    assert [event.raw for event in events] == records
    assert path.read_bytes() == contents


@pytest.mark.parametrize("line", ['{"da":', "[]", "null", b"\xff"])
def test_malformed_line_raises_without_including_raw_contents(
    line: str | bytes,
) -> None:
    with pytest.raises(RoleEventError, match="JSON"):
        parse_role_event(line)


def run_cli(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "orchestra.role_events", *args, str(path)],
        check=False,
        capture_output=True,
        text=True,
    )


def test_cli_accepts_mixed_inbox_and_requires_version_on_request(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example-events.jsonl"
    row = envelope(
        payload={
            "opzioni": ["A", "B"],
            "prove": ["https://example.test/evidence"],
            "raccomandazione": "A",
        }
    )
    new_line = json.dumps(row, ensure_ascii=False) + "\n"
    legacy_line = '{"from": "example", "message": "Aggiornamento", "ts": 123.45}\n'
    path.write_text(new_line + legacy_line, encoding="utf-8")

    mixed = run_cli(path)
    strict = run_cli(path, "--require-version")

    assert mixed.returncode == 0
    assert mixed.stdout == "1 versioned, 1 legacy, 0 invalid\n"
    assert mixed.stderr == ""
    assert strict.returncode == 1
    assert strict.stdout == "1 versioned, 0 legacy, 1 invalid\n"
    assert "line 2:" in strict.stderr
    assert "schema_version" in strict.stderr
    assert path.read_text(encoding="utf-8") == new_line + legacy_line

    path.write_text(new_line, encoding="utf-8")
    new_only = run_cli(path, "--require-version")
    assert new_only.returncode == 0
    assert new_only.stdout == "1 versioned, 0 legacy, 0 invalid\n"


def test_cli_reports_corrupt_lines_and_continues(tmp_path: Path) -> None:
    path = tmp_path / "corrupt-events.jsonl"
    valid_line = json.dumps(envelope()).encode("utf-8") + b"\n"
    contents = (
        valid_line
        + b'{"testo":"synthetic-body-marker"\n'
        + b"\xff\n"
        + b'{"ts":NaN}\n'
        + json.dumps(envelope(testo=None)).encode("utf-8")
        + b"\n"
        + valid_line
    )
    path.write_bytes(contents)

    result = run_cli(path)

    assert result.returncode == 1
    assert result.stdout == "2 versioned, 0 legacy, 4 invalid\n"
    assert result.stderr.splitlines() == [
        "line 2: invalid JSON in role event",
        "line 3: invalid JSON in role event",
        "line 4: invalid JSON in role event",
        "line 5: testo must be a non-blank string",
    ]
    assert path.read_bytes() == contents


def test_cli_reports_unreadable_input(tmp_path: Path) -> None:
    result = run_cli(tmp_path / "missing.jsonl")

    assert result.returncode == 2
    assert result.stdout == ""
    assert "cannot read input" in result.stderr
