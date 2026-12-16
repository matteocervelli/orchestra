#!/usr/bin/env python3
"""Prepare a hash-bound shared ledger proposal from two static source copies."""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import inspect
import json
from pathlib import Path
from typing import cast

from orchestra.slack_receipt import (
    delivered_actor_role,
    notify_matched_timestamp,
    recovered_actor_role,
)

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = ROOT.parent.parent if ROOT.parent.name == ".worktrees" else ROOT
MANIFEST = ROOT / "docs" / "provenance" / "slack-receipt-reconciliation.json"
PROVENANCE = json.loads(MANIFEST.read_bytes())
INPUT_HASHES = cast(dict[str, str], PROVENANCE["sha256"])
MAX_SOURCE_BYTES = 512 * 1024


def sha256(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def external_path(path: Path, runtime_root: Path) -> Path:
    resolved = path.resolve()
    if (
        path.is_symlink()
        or resolved.is_relative_to(runtime_root.resolve())
        or resolved.is_relative_to(REPOSITORY)
    ):
        raise ValueError("use an external regular file or a new external bundle")
    return resolved


def _verified_copy(path: Path, label: str, runtime_root: Path) -> bytes:
    path = external_path(path, runtime_root)
    if not path.is_file():
        raise ValueError("use an external regular file for each source copy")
    with path.open("rb") as stream:
        contents = stream.read(MAX_SOURCE_BYTES + 1)
    if len(contents) > MAX_SOURCE_BYTES or sha256(contents) != INPUT_HASHES[label]:
        raise ValueError(f"{label} SHA-256 mismatch")
    return contents


def verified_inputs(
    ledger_copy: Path, ingress_copy: Path, *, runtime_root: Path
) -> tuple[bytes, bytes]:
    """Admit only the two static, independently pinned boundary inputs."""
    return (
        _verified_copy(ledger_copy, "receipt_ledger", runtime_root),
        _verified_copy(ingress_copy, "channel_ingress", runtime_root),
    )


def _propose_ledger(original: bytes) -> bytes:
    # Each edit requires one exact source context in the verified preimage.
    helper_source = "\n\n".join(
        inspect.getsource(helper)
        for helper in (
            notify_matched_timestamp,
            recovered_actor_role,
            delivered_actor_role,
        )
    )
    helper_anchor = "from uuid import NAMESPACE_URL, uuid5\n"
    recovery_anchor = """                receipt = (
                    {
                        "ts": recovered,
"""
    edits = (
        (
            "helper imports",
            helper_anchor,
            helper_anchor + "\n\n" + helper_source + "\n",
        ),
        (
            "reconciliation loop",
            "        found = None\n        while True:\n",
            "        found = None\n        notify_match = None\n        while True:\n",
        ),
        (
            "reconciliation page",
            "            for message in messages:\n",
            """            if app == "notify" and (
                not isinstance(result.get("messages"), list)
                or any(not isinstance(message, dict) for message in messages)
            ):
                raise RuntimeError("invalid Notify reconciliation page")
            for message in messages:
""",
        ),
        (
            "Notify match",
            "                if not bot:\n                    if ts:\n",
            """                if app == "notify" and not bot:
                    ts = notify_matched_timestamp(
                        message, payload["channel"], thread, key.rsplit(":", 1)[1],
                        found,
                    )
                    found, notify_match = ts, message
                    continue
                if not bot:
                    if ts:
""",
        ),
        (
            "governed match",
            '                if app != "cmo":\n                    return ts\n',
            """                if app not in {"cmo", "notify"}:
                    return ts
""",
        ),
        (
            "completed reconciliation",
            "                return found\n            if cursor in cursors:\n",
            """                if notify_match is not None and on_match is not None:
                    on_match(notify_match)
                return found
            if cursor in cursors:
""",
        ),
        (
            "recovered receipt",
            recovery_anchor,
            """                if app == "notify" and recovered is None:
                    return {
                        "ok": False,
                        "error": "reply_delivery_unknown",
                        "reply_to_ts": source,
                    }
"""
            + recovery_anchor
            + "                        **recovered_actor_role(receipt),\n",
        ),
        (
            "pending receipt",
            '                    "client_msg_id": payload["client_msg_id"],\n',
            """                    "client_msg_id": payload["client_msg_id"],
                    "actor_role": actor_role,
""",
        ),
        (
            "delivered receipt",
            """                    "ts": delivered_ts,
                    "actor_role": actor_role or receipt.get("actor_role"),
""",
            """                    "ts": delivered_ts,
                    **delivered_actor_role(receipt, previous, delivered_ts, actor_role),
""",
        ),
    )
    proposed = original
    for label, anchor, replacement in edits:
        expected = anchor.encode()
        if original.count(expected) != 1:
            raise ValueError(f"receipt ledger anchor missing or ambiguous: {label}")
        proposed = proposed.replace(expected, replacement.encode(), 1)
    ast.parse(proposed)
    return proposed


def _write_bundle(output: Path, original: bytes, proposed: bytes) -> None:
    patch = b"".join(
        difflib.diff_bytes(
            difflib.unified_diff,
            original.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            b"a/receipt-ledger.py",
            b"b/receipt-ledger.py",
        )
    )
    files = {
        "receipt-ledger.patch": patch,
        "proposed/receipt-ledger.py": proposed,
        "rollback/receipt-ledger.py": original,
    }
    manifest = {
        "schema_version": 1,
        "orchestra_base": PROVENANCE["orchestra_base"],
        "input_sha256": INPUT_HASHES,
        "sha256": {name: sha256(value) for name, value in sorted(files.items())},
    }
    files["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    files["SHA256SUMS"] = "".join(
        f"{sha256(value)}  {name}\n" for name, value in sorted(files.items())
    ).encode()

    output.mkdir(mode=0o700)
    for name, content in files.items():
        target = output / name
        target.parent.mkdir(exist_ok=True)
        with target.open("xb") as stream:
            stream.write(content)


def export_bundle(
    ledger_copy: Path, ingress_copy: Path, output: Path, *, runtime_root: Path
) -> None:
    output = external_path(output, runtime_root)
    original, _ = verified_inputs(ledger_copy, ingress_copy, runtime_root=runtime_root)
    _write_bundle(output, original, _propose_ledger(original))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger-copy", type=Path, required=True)
    parser.add_argument("--ingress-copy", type=Path, required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="Omit to run preflight only")
    args = parser.parse_args()
    try:
        if args.output is None:
            verified_inputs(
                args.ledger_copy, args.ingress_copy, runtime_root=args.runtime_root
            )
        else:
            export_bundle(
                args.ledger_copy,
                args.ingress_copy,
                args.output,
                runtime_root=args.runtime_root,
            )
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
