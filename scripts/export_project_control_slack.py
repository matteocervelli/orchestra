#!/usr/bin/env python3
"""Prepare a hash-bound source proposal and rollback without writing to runtime."""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "orchestra" / "project_control"
CALLER = Path("bin/orchestra_slack_service.py")
PACKAGE = Path("bin/orchestra_project_control")
MODULES = ("__init__.py", "slack_bridge.py", "nexus_port.py", "slack_runtime.py")
INSERTION = (
    b"    from orchestra_project_control.slack_runtime import configure_service",
    b"    configure_service(listener, slack_queue, ROOT, log)",
)
BOOT = (
    "listener = load_listener()",
    "configure_buttons(listener)",
    "client = listener.create_client()",
)
MAX_SOURCE_BYTES = 512 * 1024


def _sha(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    matches = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    if len(matches) != 1:
        raise ValueError("unsupported project control caller function")
    return matches[0]


def _exact_call(node: ast.AST, code: str) -> bool:
    expected = ast.dump(ast.parse(code, mode="eval").body)
    return (
        sum(
            isinstance(candidate, ast.Call) and ast.dump(candidate) == expected
            for candidate in ast.walk(node)
        )
        == 1
    )


def _anchor(tree: ast.Module) -> int:
    serve, sweep = _function(tree, "serve"), _function(tree, "sweep_loop")
    _function(tree, "configure_buttons")
    queue_imports = [
        name
        for node in tree.body
        if isinstance(node, ast.Import)
        for name in node.names
        if name.name == "slack_queue" and name.asname is None
    ]
    if (
        len(queue_imports) != 1
        or not _exact_call(serve, "listener.poll_dm()")
        or not _exact_call(sweep, "slack_queue.sweep()")
    ):
        raise ValueError("unsupported project control caller paths")

    expected = tuple(ast.dump(ast.parse(code).body[0]) for code in BOOT)
    startup = [
        group
        for group in zip(serve.body, serve.body[1:], serve.body[2:], strict=False)
        if tuple(ast.dump(node) for node in group) == expected
    ]
    if len(startup) != 1:
        raise ValueError("unsupported project control caller setup")
    before, hook, after = startup[0]
    if (
        hook.col_offset != 4
        or hook.end_lineno != hook.lineno
        or before.end_lineno == hook.lineno
        or after.lineno == hook.lineno
    ):
        raise ValueError("unsupported project control caller insertion")
    return hook.lineno


def adapt_service(original: bytes, expected_sha256: str) -> bytes:
    """Explain every edit with a single byte-preserving setup insertion."""
    if (
        not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)
        or _sha(original) != expected_sha256
    ):
        raise ValueError("project control caller hash mismatch")
    try:
        anchor = _anchor(ast.parse(original))
        lines = original.splitlines(keepends=True)
        line = lines[anchor - 1]
        separator = b"\r\n" if line.endswith(b"\r\n") else b"\n"
        if not line.endswith(separator) or not line.startswith(
            b"    configure_buttons"
        ):
            raise ValueError("unsupported project control caller source layout")
        proposed = b"".join(
            [*lines[:anchor], *(row + separator for row in INSERTION), *lines[anchor:]]
        )
        ast.parse(proposed)
    except (SyntaxError, UnicodeError) as error:
        raise ValueError("unsupported project control caller source") from error
    return proposed


def _bundle(original: bytes, proposed: bytes) -> dict[Path, bytes]:
    patch = b"".join(
        difflib.diff_bytes(
            difflib.unified_diff,
            original.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            ("a/" + CALLER.as_posix()).encode(),
            ("b/" + CALLER.as_posix()).encode(),
        )
    )
    return {
        Path("rollback") / CALLER: original,
        Path("proposed") / CALLER: proposed,
        Path("service.patch"): patch,
        **{
            Path("proposed") / PACKAGE / name: (SOURCE / name).read_bytes()
            for name in MODULES
        },
    }


def export_bundle(
    caller_copy: Path, expected_sha256: str, output: Path, *, runtime_root: Path
) -> None:
    """Create a new external review bundle from a copied static caller."""
    if caller_copy.is_symlink() or output.is_symlink():
        raise ValueError("project control caller copy and output must be direct paths")
    runtime_root = runtime_root.resolve()
    caller_copy, output = caller_copy.resolve(), output.resolve()
    if (
        caller_copy.is_relative_to(runtime_root)
        or output.is_relative_to(runtime_root)
        or output.is_relative_to(ROOT)
    ):
        raise ValueError(
            "project control export must be outside runtime and output outside repo"
        )
    if not caller_copy.is_file():
        raise ValueError("project control caller copy must be a regular file")
    with caller_copy.open("rb") as handle:
        contents = handle.read(MAX_SOURCE_BYTES + 1)
    if len(contents) > MAX_SOURCE_BYTES:
        raise ValueError("project control caller copy exceeds the source bound")
    proposed = adapt_service(contents, expected_sha256)
    files = _bundle(contents, proposed)
    hashes = {path.as_posix(): _sha(value) for path, value in sorted(files.items())}
    files[Path("manifest.json")] = (
        json.dumps({"schema_version": 1, "sha256": hashes}, indent=2) + "\n"
    ).encode()
    files[Path("SHA256SUMS")] = "".join(
        f"{digest}  {name}\n" for name, digest in hashes.items()
    ).encode()
    output.mkdir(mode=0o700)
    for path, value in files.items():
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caller-copy", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        export_bundle(
            args.caller_copy,
            args.expected_sha256,
            args.output,
            runtime_root=args.runtime_root,
        )
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
