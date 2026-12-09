"""Read-only project control entrypoint; all output goes to stdout."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import NoReturn

from orchestra.project_control.collect import collect
from orchestra.project_control.config import ConfigError, load_config
from orchestra.project_control.models import DIMENSIONS, Point, Report
from orchestra.project_control.render import detail, summary


class ControlParser(argparse.ArgumentParser):
    def error(self, _message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(1, "Argomenti non validi.\n")


def main(argv: list[str] | None = None) -> int:
    parser = ControlParser(description="Controllo progetto in sola lettura.")
    parser.add_argument("project")
    parser.add_argument("--config", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true")
    mode.add_argument("--detail")
    args = parser.parse_args(argv)
    try:
        path = _config_path(args.project, args.config)
        config = load_config(path, args.project)
        _validate_detail(args.detail, config.points)
        report = collect(config)
        print(_render_report(report, args.json, args.detail))
        return 2 if report.partial else 0
    except (ConfigError, ValueError):
        print("Configurazione o identificatore punto non valido.", file=sys.stderr)
        return 1


def _config_path(project: str, configured: Path | None) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project):
        raise ConfigError("Nome progetto non valido.")
    if configured is not None:
        return configured
    folder = os.environ.get("ORCHESTRA_CONTROL_CONFIG_DIR")
    if not folder:
        raise ConfigError("Specificare --config o ORCHESTRA_CONTROL_CONFIG_DIR.")
    return Path(folder) / (project + ".toml")


def _validate_detail(identifier: str | None, points: tuple[Point, ...]) -> None:
    if (
        identifier
        and identifier not in DIMENSIONS
        and identifier not in {point.id for point in points}
    ):
        raise ConfigError("Punto non presente nella configurazione.")


def _render_report(report: Report, as_json: bool, identifier: str | None) -> str:
    if as_json:
        return json.dumps(report.to_dict(), ensure_ascii=False)
    if identifier:
        return detail(report, identifier)
    return summary(report)


if __name__ == "__main__":
    raise SystemExit(main())
