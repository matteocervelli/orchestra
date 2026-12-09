"""Opt-in AST hooks for capture; no runtime roots, activation or file writes."""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import Any


def _enable_argument(node: ast.FunctionDef) -> None:
    names = [arg.arg for arg in [*node.args.args, *node.args.kwonlyargs]]
    if "capture" in names:
        raise ValueError("capture argument already present")
    node.args.kwonlyargs.append(ast.arg(arg="capture"))
    node.args.kw_defaults.append(ast.Constant(value=None))


def _before_collapse(build: ast.FunctionDef) -> None:
    matches = [
        i
        for i, node in enumerate(build.body)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "collapse"
    ]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous capture boundary")
    build.body[matches[0] : matches[0]] = ast.parse(
        "if capture is not None:\n    capture.before_collapse(asm.items, now)"
    ).body


def _after_publish(publish: ast.FunctionDef) -> None:
    writes = [
        i
        for i, node in enumerate(publish.body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "_write_compact"
    ]
    if not writes:
        raise ValueError("missing capture publication boundary")
    publish.body[writes[-1] + 1 : writes[-1] + 1] = ast.parse(
        "if capture is not None:\n    capture.after_publish(public.get('items', []), "
        "public['generated'], snapshot_digest)"
    ).body


def _main_calls(main: ast.FunctionDef) -> None:
    counts = {"build": 0, "publish": 0}
    for node in ast.walk(main):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in counts
        ):
            node.keywords.append(
                ast.keyword(arg="capture", value=ast.Name(id="capture", ctx=ast.Load()))
            )
            counts[node.func.id] += 1
    if counts != {"build": 1, "publish": 1}:
        raise ValueError("ambiguous capture caller")


def capture_adapters(
    source: str, find: Callable[..., Any], replace: Callable[..., str]
) -> str:
    nodes = {name: find(source, name) for name in ("build", "main", "publish")}
    for node in nodes.values():
        _enable_argument(node)
    _before_collapse(nodes["build"])
    _after_publish(nodes["publish"])
    _main_calls(nodes["main"])
    replacements = {
        name: ast.unparse(ast.fix_missing_locations(node))
        for name, node in nodes.items()
    }
    return replace(source, replacements)
