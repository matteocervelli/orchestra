#!/usr/bin/env python3
"""Verify the copied Slack receipt boundary before preparing a local proposal."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = ROOT.parent.parent if ROOT.parent.name == ".worktrees" else ROOT
MANIFEST = ROOT / "docs" / "provenance" / "slack-receipt-reconciliation.json"
INPUT_HASHES = cast(dict[str, str], json.loads(MANIFEST.read_bytes())["sha256"])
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger-copy", type=Path, required=True)
    parser.add_argument("--ingress-copy", type=Path, required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        verified_inputs(
            args.ledger_copy, args.ingress_copy, runtime_root=args.runtime_root
        )
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
