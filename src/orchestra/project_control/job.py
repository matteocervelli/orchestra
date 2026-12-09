"""Opt-in adapter for an existing scheduled routine; no timer is installed."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

from orchestra.project_control.cli import ControlParser
from orchestra.project_control.collect import collect
from orchestra.project_control.config import ConfigError, load_config
from orchestra.project_control.models import Config, Report
from orchestra.project_control.projection import project_lock, project_unlocked


def execute(
    config: Config,
    root: Path,
    *,
    enqueue: bool = False,
    collector: Callable[[Config], Report] = collect,
) -> dict[str, object]:
    if root.resolve().is_relative_to(Path(config.repository_path).resolve()):
        raise ValueError("Runtime output must stay outside the observed repository.")
    with project_lock(root, config.project):
        report = collector(config)
        if report.project != config.project:
            raise ValueError("Collected project differs from the configuration.")
        result = project_unlocked(report, root, enqueue=enqueue)
        return {**result, "partial": report.partial}


def main(argv: list[str] | None = None) -> int:
    parser = ControlParser(description="Project an explicitly requested run.")
    parser.add_argument("project")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--enqueue", action="store_true")
    args = parser.parse_args(argv)
    if not args.write:
        print("Explicit --write is required; no files were changed.", file=sys.stderr)
        return 1
    try:
        config = load_config(args.config, args.project)
        result = execute(config, args.runtime_root, enqueue=args.enqueue)
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result["partial"] else 0
    except (ConfigError, OSError, ValueError, TypeError):
        print("Run or projection failed; delivery is not confirmed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
