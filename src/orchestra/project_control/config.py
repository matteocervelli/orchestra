"""Strict trusted project configuration; never executes config-provided commands."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from orchestra.project_control.models import DIMENSIONS, Config, Point, Source


class ConfigError(ValueError):
    """Invalid configuration, reported without echoing potentially sensitive input."""


def text(data: dict[str, object], key: str, pattern: str | None = None) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise ConfigError("Campo configurazione non valido.")
    if any(ord(c) < 32 for c in value) or (
        pattern and not re.fullmatch(pattern, value)
    ):
        raise ConfigError("Campo configurazione non valido.")
    return value


def safe_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigError(
            "È richiesto un indirizzo HTTPS senza credenziali o parametri."
        )
    return value


def point(data: object) -> Point:
    if not isinstance(data, dict):
        raise ConfigError("Punto configurato non valido.")
    fields = {"id", "dimension", "title", "kind", "number", "original_source", "owner"}
    if (
        set(data) - fields
        or not (fields - {"number"}) <= set(data)
        or data.get("dimension") not in DIMENSIONS
    ):
        raise ConfigError("Punto configurato non valido.")
    number = data.get("number")
    kind = text(data, "kind")
    if kind == "manual":
        if number is not None:
            raise ConfigError("Un punto manuale non ha numero remoto.")
    elif type(number) is not int or number <= 0:
        raise ConfigError("Numero punto non valido.")
    if kind not in {"github_issue", "github_pr", "manual"}:
        raise ConfigError("Fonte punto non valida.")
    return Point(
        text(data, "id", r"[a-z0-9][a-z0-9-]{0,63}"),
        text(data, "dimension"),
        text(data, "title"),
        kind,
        number,
        safe_url(text(data, "original_source")),
        text(data, "owner"),
    )


def sources(raw: object) -> tuple[Source, ...]:
    formats = {
        "previews": "preview_registry",
        "cleanup": "cleanup_json",
        "security": "health_markdown",
        "deps": "health_markdown",
        "performance": "postgres_aggregate",
    }
    if not isinstance(raw, dict) or set(raw) - set(formats):
        raise ConfigError("Fonti configurate non valide.")
    return tuple(
        _source(dimension, data, formats[dimension]) for dimension, data in raw.items()
    )


def _source(dimension: str, raw: object, expected_format: str) -> Source:
    fields = {"path", "format", "max_age_seconds", "project_key"}
    if not isinstance(raw, dict) or set(raw) - fields:
        raise ConfigError("Fonte configurata non valida.")
    fmt = text(raw, "format")
    if fmt != expected_format:
        raise ConfigError("Formato non supportato per questa dimensione.")
    age = raw.get("max_age_seconds", 129600 if dimension == "performance" else 86400)
    if type(age) is not int or not 1 <= age <= 31536000:
        raise ConfigError("Scadenza fonte non valida.")
    key = text(raw, "project_key") if "project_key" in raw else None
    return Source(dimension, text(raw, "path"), fmt, age, key)


def load_config(path: Path, project: str) -> Config:
    try:
        if path.suffix != ".toml" or path.stat().st_size > 65536:
            raise ConfigError("File configurazione non valido.")
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return _config_from_data(data, project)
    except (OSError, ValueError, TypeError) as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError("Configurazione non leggibile o non valida.") from None


def _config_from_data(data: dict[str, object], project: str) -> Config:
    keys = {
        "version",
        "project",
        "repository_path",
        "github_repo",
        "forgejo_repo",
        "forgejo_remote",
        "health_url",
        "owner",
        "timeout_seconds",
        "points",
        "sources",
    }
    if set(data) - keys or type(data.get("version")) is not int or data["version"] != 1:
        raise ConfigError("Versione o campi configurazione non validi.")
    slug = text(data, "project", r"[a-z0-9][a-z0-9-]{0,63}")
    if project != slug:
        raise ConfigError("Il progetto richiesto non coincide con la configurazione.")
    timeout = _timeout(data)
    points = _points(data)
    return _build_config(data, slug, timeout, points)


def _timeout(data: dict[str, object]) -> int:
    timeout = data.get("timeout_seconds", 15)
    if type(timeout) is not int or not 1 <= timeout <= 15:
        raise ConfigError("Timeout non valido.")
    return timeout


def _points(data: dict[str, object]) -> tuple[Point, ...]:
    raw = data.get("points", [])
    if not isinstance(raw, list) or len(raw) > 100:
        raise ConfigError("Elenco punti non valido.")
    points = tuple(point(item) for item in raw)
    if len({item.id for item in points}) != len(points) or any(
        item.id in DIMENSIONS for item in points
    ):
        raise ConfigError("Identificatore punto duplicato.")
    return points


def _build_config(
    data: dict[str, object], slug: str, timeout: int, points: tuple[Point, ...]
) -> Config:
    repo_pattern = (
        r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?/"
        r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?"
    )
    return Config(
        slug,
        text(data, "repository_path"),
        text(data, "github_repo", repo_pattern),
        text(data, "forgejo_repo", repo_pattern),
        text(data, "forgejo_remote", r"[A-Za-z][A-Za-z0-9_.-]*"),
        safe_url(text(data, "health_url")),
        text(data, "owner"),
        timeout,
        points,
        sources(data.get("sources", {})),
    )
