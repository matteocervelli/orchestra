"""Provenance and export checks using only synthetic inputs."""

from __future__ import annotations

import hashlib
import json
import runpy
import subprocess
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXPORTER = ROOT / "scripts" / "export_slack_receipt.py"


def test_external_inputs_require_both_expected_digests(tmp_path, monkeypatch):
    namespace = runpy.run_path(str(EXPORTER))
    read = namespace["verified_inputs"]
    originals = (b"example_ledger = True\n", b"example_ingress = True\n")
    ledger, ingress = tmp_path / "ledger", tmp_path / "ingress"
    ledger.write_bytes(originals[0])
    ingress.write_bytes(originals[1])
    monkeypatch.setitem(
        read.__globals__,
        "INPUT_HASHES",
        {
            name: hashlib.sha256(content).hexdigest()
            for name, content in zip(
                ("receipt_ledger", "channel_ingress"), originals, strict=True
            )
        },
    )
    runtime = tmp_path / "runtime"
    assert read(ledger, ingress, runtime_root=runtime) == originals

    for source, original in zip((ledger, ingress), originals, strict=True):
        source.write_bytes(original + b"\n")
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            read(ledger, ingress, runtime_root=runtime)
        source.write_bytes(original)


def test_input_copy_must_be_external_and_regular(tmp_path):
    read = runpy.run_path(str(EXPORTER))["verified_inputs"]
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    live_source = runtime / "ledger"
    live_source.write_bytes(b"synthetic ledger")
    linked_source = tmp_path / "linked"
    linked_source.symlink_to(live_source)
    for invalid in (live_source, linked_source, ROOT / "AGENTS.md", tmp_path):
        with pytest.raises(ValueError, match="external regular file"):
            read(invalid, tmp_path / "ingress", runtime_root=runtime)


SOURCE = "1800000001.000002"
DELIVERED = "1800000003.000004"
CHANNEL = "CFIXTURE001"
ORIGINAL_ROLE = "pm-fixture-original"
REPLAY_ROLE = "pm-fixture-replay"
ARGS = {"source": SOURCE, "channel": CHANNEL, "text": "synthetic reply"}


@pytest.fixture
def exporter(tmp_path, monkeypatch):
    export = runpy.run_path(str(EXPORTER))["export_bundle"]
    ledger = tmp_path / "ledger.py"
    ingress = tmp_path / "ingress.py"
    ledger.write_bytes((ROOT / "tests/fixtures/slack_receipt/ledger.py").read_bytes())
    ingress.write_text("synthetic_ingress = True\n")
    monkeypatch.setitem(
        export.__globals__,
        "INPUT_HASHES",
        {
            "receipt_ledger": hashlib.sha256(ledger.read_bytes()).hexdigest(),
            "channel_ingress": hashlib.sha256(ingress.read_bytes()).hexdigest(),
        },
    )
    return export, ledger, ingress


@pytest.fixture
def proposed_ledger(exporter, tmp_path):
    export, ledger, ingress = exporter
    bundle = tmp_path / "bundle"
    export(ledger, ingress, bundle, runtime_root=tmp_path / "runtime")
    return runpy.run_path(str(bundle / "proposed/receipt-ledger.py"))["ReplyLedger"]


@pytest.mark.parametrize(
    ("index", "label"), [(1, "receipt_ledger"), (2, "channel_ingress")]
)
def test_hash_mismatch_leaves_no_bundle(exporter, tmp_path, index, label):
    export, ledger, ingress = exporter
    exporter[index].write_text("wrong synthetic preimage\n")
    output = tmp_path / "out"
    with pytest.raises(ValueError, match=f"{label} SHA-256 mismatch"):
        export(ledger, ingress, output, runtime_root=tmp_path / "runtime")
    assert not output.exists()


@pytest.mark.parametrize(
    "location", ["repository", "runtime", "symlink", "via-symlink"]
)
def test_export_rejects_ineligible_output(exporter, tmp_path, location):
    export, ledger, ingress = exporter
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    external_target = tmp_path / "external"
    link = tmp_path / "link"
    link.symlink_to(external_target)
    runtime_link = tmp_path / "runtime-link"
    runtime_link.symlink_to(runtime, target_is_directory=True)
    output = {
        "repository": ROOT / "AGENTS.md",
        "runtime": runtime / "bundle",
        "symlink": link,
        "via-symlink": runtime_link / "bundle",
    }[location]
    with pytest.raises(ValueError, match="use an external"):
        export(ledger, ingress, output, runtime_root=runtime)
    assert not external_target.exists()
    assert not (runtime / "bundle").exists()


@pytest.mark.parametrize("occurrences", [0, 2])
def test_export_rejects_missing_or_ambiguous_anchor(exporter, tmp_path, occurrences):
    export, ledger, ingress = exporter
    anchor = b"        found = None\n        while True:\n"
    ledger.write_bytes(ledger.read_bytes().replace(anchor, anchor * occurrences))
    export.__globals__["INPUT_HASHES"]["receipt_ledger"] = hashlib.sha256(
        ledger.read_bytes()
    ).hexdigest()
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="receipt ledger anchor"):
        export(ledger, ingress, output, runtime_root=tmp_path / "runtime")
    assert not output.exists()


def test_export_produces_deterministic_proposal_and_rollback(exporter, tmp_path):
    export, ledger, ingress = exporter
    runtime = tmp_path / "runtime"
    original = ledger.read_bytes()
    first, second = tmp_path / "first", tmp_path / "second"
    export(ledger, ingress, first, runtime_root=runtime)
    export(ledger, ingress, second, runtime_root=runtime)
    sums = (first / "SHA256SUMS").read_text()
    assert sums == (second / "SHA256SUMS").read_text()
    for row in sums.splitlines():
        digest, name = row.split("  ", 1)
        assert (first / name).read_bytes() == (second / name).read_bytes()
        assert digest == hashlib.sha256((first / name).read_bytes()).hexdigest()

    manifest = json.loads((first / "manifest.json").read_bytes())
    assert manifest["input_sha256"] == {
        "receipt_ledger": hashlib.sha256(original).hexdigest(),
        "channel_ingress": hashlib.sha256(ingress.read_bytes()).hexdigest(),
    }
    assert (
        manifest["sha256"]["rollback/receipt-ledger.py"]
        == hashlib.sha256(original).hexdigest()
    )
    proposed = (first / "proposed/receipt-ledger.py").read_bytes()
    assert proposed != original
    rollback = (first / "rollback/receipt-ledger.py").read_bytes()
    assert rollback == original
    result = tmp_path / "receipt-ledger.py"
    result.write_bytes(rollback)
    patch = first / "receipt-ledger.patch"
    subprocess.run(
        ["git", "apply", "--no-index", "--whitespace=error-all", str(patch)],
        check=True,
        cwd=tmp_path,
    )
    assert result.read_bytes() == proposed
    subprocess.run(
        ["git", "apply", "--no-index", "--reverse", str(patch)],
        check=True,
        cwd=tmp_path,
    )
    assert result.read_bytes() == original
    assert ledger.read_bytes() == original
    with pytest.raises(FileExistsError):
        export(ledger, ingress, first, runtime_root=runtime)
    assert (first / "SHA256SUMS").read_text() == sums


@pytest.mark.parametrize("app", ["notify", "cmo", "other"])
def test_proposed_ledger_keeps_original_role_on_recovery_and_edit(proposed_ledger, app):
    state = {}
    key = f"{app}:{CHANNEL}:{SOURCE}"
    posts = []
    updates = []

    def send(method, payload):
        if method == "chat.postMessage":
            posts.append(payload.copy())
            raise TimeoutError("lost synthetic acknowledgement")
        if method == "chat.update":
            updates.append(payload.copy())
            return {"ok": True, "ts": payload["ts"]}
        assert method == "conversations.history"
        return {
            "messages": [
                {"client_msg_id": "unrelated-fixture", "ts": DELIVERED},
                {**posts[0], "ts": DELIVERED, "actor_role": REPLAY_ROLE},
            ]
        }

    with pytest.raises(TimeoutError):
        proposed_ledger(state).publish(app, ARGS, send, actor_role=ORIGINAL_ROLE)
    assert state[key]["pending"]
    assert state[key]["actor_role"] == ORIGINAL_ROLE
    assert "actor_role" not in posts[0]

    for _ in range(2):
        receipt = proposed_ledger(state).publish(
            app, ARGS, send, actor_role=REPLAY_ROLE
        )
        assert receipt == {"ok": True, "ts": DELIVERED, "deduplicated": True}
    assert list(state) == [key]
    assert state[key]["actor_role"] == ORIGINAL_ROLE
    assert not state[key].get("pending")
    edit = {**ARGS, "text": "edited synthetic reply"}
    blocked = proposed_ledger(state).publish(app, edit, send, actor_role=REPLAY_ROLE)
    assert blocked["error"] == "second_reply_blocked"
    proposed_ledger(state).publish(
        app, {**edit, "replacement": DELIVERED}, send, actor_role=REPLAY_ROLE
    )
    assert state[key]["actor_role"] == ORIGINAL_ROLE
    assert len(posts) == len(updates) == 1


@pytest.mark.parametrize("app", ["notify", "cmo", "other"])
@pytest.mark.parametrize("has_saved_id", [False, True])
def test_proposed_ledger_cannot_attribute_unproven_pending_role(
    proposed_ledger, app, has_saved_id
):
    key = f"{app}:{CHANNEL}:{SOURCE}"
    client_id = str(uuid5(NAMESPACE_URL, "orchestra-reply:" + key))
    pending = {"pending": True, "digest": ARGS["text"]}
    if has_saved_id:
        pending["client_msg_id"] = (
            client_id  # A pre-existing pending receipt has no role.
        )
    else:
        pending["actor_role"] = ORIGINAL_ROLE
    state = {key: pending}

    def send(method, _payload):
        assert method == "conversations.history"
        return {"messages": [{"client_msg_id": client_id, "ts": DELIVERED}]}

    result = proposed_ledger(state).publish(app, ARGS, send, actor_role=REPLAY_ROLE)
    assert result == {"ok": True, "ts": DELIVERED, "deduplicated": True}
    assert state[key].get("actor_role") is None


@pytest.mark.parametrize("app", ["notify", "cmo", "other"])
def test_proposed_ledger_keeps_legacy_confirmed_receipt_without_role(
    proposed_ledger, app
):
    key = f"{app}:{CHANNEL}:{SOURCE}"
    state = {key: {"ts": DELIVERED, "digest": "legacy synthetic text"}}

    def send(method, payload):
        assert method == "chat.update"
        return {"ok": True, "ts": payload["ts"]}

    proposed_ledger(state).publish(
        app, {**ARGS, "replacement": DELIVERED}, send, actor_role=REPLAY_ROLE
    )
    assert state[key]["ts"] == DELIVERED
    assert "actor_role" not in state[key]


@pytest.mark.parametrize("app", ["notify", "cmo", "other"])
@pytest.mark.parametrize("replacement", [None, "1800000002.000003"])
def test_proposed_ledger_only_attributes_a_new_post(proposed_ledger, app, replacement):
    state = {}
    key = f"{app}:{CHANNEL}:{SOURCE}"

    def send(method, _payload):
        assert method == ("chat.update" if replacement else "chat.postMessage")
        return {"ok": True, "ts": replacement or DELIVERED}

    args = {**ARGS, "replacement": replacement}
    proposed_ledger(state).publish(app, args, send, actor_role=ORIGINAL_ROLE)
    assert state[key]["actor_role"] == (None if replacement else ORIGINAL_ROLE)


@pytest.mark.parametrize(
    ("app", "change", "expected_error"),
    [
        ("notify", {"channel": "CFIXTURE002"}, "reply_reconciliation_failed"),
        ("notify", None, "reply_delivery_unknown"),
        ("cmo", {"bot_id": "BFIXTURE002"}, "reply_reconciliation_failed"),
        ("cmo", {"text": "forged synthetic text"}, "reply_reconciliation_failed"),
        ("cmo", {}, None),
        ("other", {"channel": "CFIXTURE002"}, None),
    ],
)
def test_proposed_ledger_uses_app_specific_matching(
    proposed_ledger, app, change, expected_error
):
    key = f"{app}:{CHANNEL}:{SOURCE}"
    pending = {
        "pending": True,
        "digest": ARGS["text"],
        "client_msg_id": "fixture-attempt",
        "actor_role": ORIGINAL_ROLE,
    }
    message = {"client_msg_id": "fixture-attempt", "ts": DELIVERED, **ARGS}
    if app == "cmo":
        pending["governed"] = message["bot_id"] = "BFIXTURE001"
        message["metadata"] = {"synthetic_attempt": message.pop("client_msg_id")}
    state = {key: pending}

    def send(method, _payload):
        assert method == "conversations.history"
        return {"messages": [] if change is None else [message | change]}

    outcome = proposed_ledger(state).publish(app, ARGS, send, actor_role=REPLAY_ROLE)
    assert outcome.get("error") == expected_error
    if expected_error:
        assert state == {key: pending}
    else:
        assert outcome["deduplicated"]
        assert state[key]["actor_role"] == ORIGINAL_ROLE
