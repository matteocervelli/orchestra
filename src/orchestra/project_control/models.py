"""Explicit observations, independent of any scheduler or state store."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Protocol

DIMENSIONS = (
    "health",
    "ci",
    "prs",
    "worktrees_branches",
    "previews",
    "cleanup",
    "security",
    "deps",
    "bugs",
    "performance",
    "roadmap",
)


@dataclass(frozen=True)
class CommandResult:
    code: int
    output: str


class Runner(Protocol):
    def run(self, command: list[str], timeout: float) -> CommandResult: ...


@dataclass(frozen=True)
class Point:
    id: str
    dimension: str
    title: str
    kind: str
    number: int | None
    original_source: str
    owner: str


@dataclass(frozen=True)
class Source:
    dimension: str
    path: str
    format: str
    max_age_seconds: int = 86400
    project_key: str | None = None


@dataclass(frozen=True)
class Config:
    project: str
    repository_path: str
    github_repo: str
    forgejo_repo: str
    forgejo_remote: str
    health_url: str
    owner: str
    timeout_seconds: int
    points: tuple[Point, ...] = ()
    sources: tuple[Source, ...] = ()


@dataclass
class Observation:
    id: str
    dimension: str
    status: str
    source: str
    observed_at: str
    facts: dict[str, object]
    owner: str
    next_step: str


@dataclass
class Report:
    project: str
    observed_at: str
    observations: list[Observation]
    points: list[Observation] = field(default_factory=list)
    partial: bool = False
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
