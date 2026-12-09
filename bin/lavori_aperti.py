#!/usr/bin/env python3
"""Render open-work metadata and update one dedicated Slack canvas section."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
if SOURCE_ROOT.is_dir():
    sys.path.insert(0, str(SOURCE_ROOT))

from orchestra.open_work import (  # noqa: E402
    CanvasError,
    InputError,
    RepositoryResult,
    collect_repository,
    load_repository_config,
)
from orchestra.open_work_delivery import (  # noqa: E402
    CANVAS_SECTION_IDENTITY,
    append_audit,
    atomic_write,
    load_canvas_section_id,
    render_markdown,
    update_canvas_section,
)
from orchestra.open_work_runtime import collect_lanes, collect_queue  # noqa: E402

CANVAS_ID = "F0CQR3R8DG8"


def _liveness(root: Path) -> Callable[[Path, str], str]:
    sys.path.insert(0, str(root / "bin"))
    try:
        module = importlib.import_module("wi_liveness")
        probe = module.ChildLiveness()
    except (AttributeError, ImportError, OSError) as error:
        raise InputError("runtime lane liveness adapter is unavailable") from error
    return cast(Callable[[Path, str], str], probe.state)


def _canvas_api(method: str, payload: dict[str, object]) -> dict[str, object]:
    from orchestra import slack_api

    return slack_api.call("notify", method, payload)


def _counts(
    repositories: Sequence[RepositoryResult],
    repository_count: int,
    lanes: Sequence[object],
    pending_go: Sequence[object],
    stale_holds: Sequence[object],
    malformed: int,
) -> dict[str, int]:
    return {
        "repositories": repository_count,
        "worktrees": sum(len(result.worktrees) for result in repositories),
        "branches": sum(len(result.branches) for result in repositories),
        "pull_requests": sum(len(result.pull_requests) for result in repositories),
        "lanes": len(lanes),
        "pending_go": len(pending_go),
        "stale_holds": len(stale_holds),
        "errors": sum(len(result.errors) for result in repositories),
        "malformed_queue_rows": malformed,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument("--repository-config", type=Path)
    parser.add_argument("--publish-canvas", action="store_true")
    parser.add_argument("--canvas-id", default=CANVAS_ID)
    parser.add_argument("--canvas-section-id-file", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.runtime_root.resolve()
    config = args.repository_config or root / "scratch/lavori-aperti-repositories.json"
    if not root.is_dir():
        print("lavori-aperti: invalid runtime root", file=sys.stderr)
        return 2
    try:
        specs = load_repository_config(config)
        repositories = [collect_repository(spec) for spec in specs]
        if (root / "scratch/ruoli/lanes").is_dir():
            lanes, lane_errors = collect_lanes(root, _liveness(root))
        else:
            lanes, lane_errors = [], []
        if lane_errors:
            repositories.append(
                RepositoryResult(repository="runtime", errors=lane_errors)
            )
        queue = collect_queue(root)
        markdown = render_markdown(
            repositories,
            lanes,
            queue.pending_go,
            queue.stale_holds,
            malformed_queue_rows=queue.malformed_rows,
        )
        report_path = root / "scratch/lavori-aperti.md"
        report_changed = atomic_write(report_path, markdown)
    except (InputError, OSError, ValueError) as error:
        print(f"lavori-aperti: input failure ({type(error).__name__})", file=sys.stderr)
        return 2

    status = "ok"
    canvas_changed = False
    if args.publish_canvas:
        try:
            section_pin = args.canvas_section_id_file or (
                root / "scratch/lavori-aperti-canvas-section-id"
            )
            canvas_changed = update_canvas_section(
                args.canvas_id,
                load_canvas_section_id(section_pin),
                CANVAS_SECTION_IDENTITY,
                markdown,
                _canvas_api,
            )
        except (
            CanvasError,
            OSError,
            RuntimeError,
            ValueError,
            subprocess.SubprocessError,
        ) as error:
            status = "canvas_error"
            print(
                f"lavori-aperti: canvas failure ({type(error).__name__})",
                file=sys.stderr,
            )

    counts = _counts(
        repositories,
        len(specs),
        lanes,
        queue.pending_go,
        queue.stale_holds,
        queue.malformed_rows,
    )
    audit: dict[str, int | str | bool] = {
        "at": datetime.now(UTC).isoformat(),
        "status": status,
        "report_sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
        "report_changed": report_changed,
        "canvas_changed": canvas_changed,
        **counts,
    }
    try:
        append_audit(root / "scratch/lavori-aperti.audit.jsonl", audit)
    except (InputError, OSError) as error:
        print(f"lavori-aperti: audit failure ({type(error).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(audit, sort_keys=True))
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
