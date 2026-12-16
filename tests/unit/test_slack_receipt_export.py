"""Provenance and export checks using only synthetic inputs."""

from __future__ import annotations

import hashlib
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
