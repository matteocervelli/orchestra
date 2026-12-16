"""Provenance and export checks using only synthetic inputs."""

from __future__ import annotations

import hashlib
import json
import runpy
from pathlib import Path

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


def test_hash_mismatch_leaves_no_bundle(tmp_path):
    export = runpy.run_path(str(EXPORTER))["export_bundle"]
    ledger = tmp_path / "ledger"
    ledger.write_bytes(b"synthetic ledger")
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="receipt_ledger SHA-256 mismatch"):
        export(ledger, tmp_path / "ingress", output, runtime_root=tmp_path / "runtime")
    assert not output.exists()


def test_bundle_has_deterministic_proposal_and_rollback(tmp_path):
    write = runpy.run_path(str(EXPORTER))["_write_bundle"]
    original, proposed = b"status = 'pending'\n", b"status = 'delivered'\n"
    first, second = tmp_path / "first", tmp_path / "second"
    write(first, original, proposed)
    write(second, original, proposed)
    sums = (first / "SHA256SUMS").read_text()
    assert sums == (second / "SHA256SUMS").read_text()
    for row in sums.splitlines():
        digest, name = row.split("  ", 1)
        assert (first / name).read_bytes() == (second / name).read_bytes()
        assert digest == hashlib.sha256((first / name).read_bytes()).hexdigest()

    manifest = json.loads((first / "manifest.json").read_bytes())
    assert (
        manifest["sha256"]["rollback/receipt-ledger.py"]
        == hashlib.sha256(original).hexdigest()
    )
    assert (first / "proposed/receipt-ledger.py").read_bytes() == proposed
    assert (first / "rollback/receipt-ledger.py").read_bytes() == original
    with pytest.raises(FileExistsError):
        write(first, proposed, original)
    assert (first / "SHA256SUMS").read_text() == sums
