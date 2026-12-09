"""Last-mile PR and bundle checks for automatic worktree cleanup."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

OID = re.compile(r"[0-9a-f]{40}")
Git = Callable[..., subprocess.CompletedProcess[str]]


class GateError(RuntimeError):
    """The cleanup precondition could not be verified."""


def pull_identity(row: Any) -> tuple[str, str, str]:
    try:
        values = row["head"]["ref"], row["head"]["sha"], row["base"]["ref"]
    except (KeyError, TypeError) as exc:
        raise GateError("Metadati PR incompleti") from exc
    head_ref, head_sha, base_ref = values
    valid_refs = all(isinstance(ref, str) and ref for ref in (head_ref, base_ref))
    if not valid_refs or not isinstance(head_sha, str) or not OID.fullmatch(head_sha):
        raise GateError("Metadati PR non validi")
    return head_ref, head_sha, base_ref


def open_pr_conflict(rows: list[Any], branch: str, head: str) -> bool:
    conflict = False
    for row in rows:
        head_ref, head_sha, base_ref = pull_identity(row)
        conflict |= head_sha == head or bool(branch and branch in {head_ref, base_ref})
    return conflict


def github_open_prs(repository: str) -> list[Any]:
    response = subprocess.run(  # nosec B603
        [
            "/usr/bin/env",
            "gh",
            "api",
            "--paginate",
            "--slurp",
            f"repos/{repository}/pulls?state=open&per_page=100",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if response.returncode:
        raise GateError("Lista PR aperte GitHub non leggibile")
    pages = json.loads(response.stdout)
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise GateError("Lista PR aperte GitHub non valida")
    return [row for page in pages for row in page]


def make_verified_bundle(worktree: Path, expected: str, root: Path, git: Git) -> Path:
    """Persist a self-contained, tested recovery bundle before removing a worktree."""
    if not OID.fullmatch(expected):
        raise GateError("SHA atteso non valido")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = root.stat()
    if root.is_symlink() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise GateError("Cartella bundle non privata")
    with tempfile.TemporaryDirectory(prefix="verify-", dir=root) as temporary:
        stage = Path(temporary)
        bundle = stage / "recovery.bundle"
        verify = stage / "restore.git"

        def run(repo: Path, *args: str) -> str:
            result = git(repo, *args)
            if result.returncode:
                raise GateError(f"Verifica bundle fallita ({args[0]})")
            return result.stdout.strip()

        run(worktree, "bundle", "create", str(bundle), "HEAD")
        refs = run(worktree, "bundle", "list-heads", str(bundle), "HEAD")
        if refs != f"{expected} HEAD":
            raise GateError("Il bundle non contiene l'HEAD atteso")
        run(stage, "init", "--bare", "--template=", str(verify))
        run(verify, "bundle", "verify", str(bundle))
        run(verify, "bundle", "unbundle", str(bundle))
        run(verify, "fsck", "--full", expected)
        with bundle.open("rb") as stream:
            os.fsync(stream.fileno())
        output = root / f"{stage.name}-{expected}.bundle"
        bundle.replace(output)
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return output
