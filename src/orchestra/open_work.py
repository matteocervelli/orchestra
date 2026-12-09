"""Collect and publish metadata-only evidence about work that is still open."""

from __future__ import annotations

import json
import os
import re
import selectors
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_REPOSITORY: Final = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*"
)
_REF: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_FORGEJO_PR_LIMIT: Final = 50
_GITHUB_PR_LIMIT: Final = 1000
_COMMAND_OUTPUT_LIMIT: Final = 1024 * 1024
_CONFIG_BYTES_LIMIT: Final = 1024 * 1024


class InputError(ValueError):
    """A configured local source is missing or unsafe to interpret."""


class CanvasError(RuntimeError):
    """Slack did not prove a unique section-scoped update and readback."""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str = ""


CommandRunner = Callable[[tuple[str, ...]], CommandResult]
Liveness = Callable[[Path, str], str]
CanvasApi = Callable[[str, dict[str, object]], dict[str, object]]


@dataclass(frozen=True)
class RepositorySpec:
    name: str
    path: Path
    base: str
    forgejo: str | None = None
    github: str | None = None


@dataclass(frozen=True)
class GitWork:
    repository: str
    branch: str
    head: str


@dataclass(frozen=True)
class PullRequest:
    repository: str
    forge: str
    number: int
    title: str
    url: str
    head: str
    base: str


@dataclass(frozen=True)
class LaneWork:
    role: str
    slug: str
    state: str


@dataclass(frozen=True)
class QueueWork:
    kind: str
    identifier: str
    source: str
    created_at: str
    subject: str | None = None


@dataclass(frozen=True)
class SourceError:
    source: str
    subject: str
    code: int


@dataclass
class RepositoryResult:
    repository: str
    worktrees: list[GitWork] = field(default_factory=list)
    branches: list[GitWork] = field(default_factory=list)
    pull_requests: list[PullRequest] = field(default_factory=list)
    errors: list[SourceError] = field(default_factory=list)


@dataclass(frozen=True)
class QueueResult:
    pending_go: list[QueueWork]
    stale_holds: list[QueueWork]
    malformed_rows: int


def _default_runner(argv: tuple[str, ...]) -> CommandResult:
    process: subprocess.Popen[bytes] | None = None
    selector = selectors.DefaultSelector()
    streams: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
    try:
        process = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert process.stdout is not None and process.stderr is not None
        deadline = time.monotonic() + 30
        _capture_command(selector, process, streams, argv, deadline)
        returncode = process.wait(timeout=max(0.0, deadline - time.monotonic()))
    except (OSError, OverflowError, subprocess.SubprocessError):
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        return CommandResult(124, "")
    finally:
        selector.close()
        if process is not None:
            for pipe in (process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()
    return CommandResult(
        returncode,
        streams["stdout"].decode("utf-8", errors="replace"),
        streams["stderr"].decode("utf-8", errors="replace"),
    )


def _capture_command(
    selector: selectors.BaseSelector,
    process: subprocess.Popen[bytes],
    streams: dict[str, bytearray],
    argv: tuple[str, ...],
    deadline: float,
) -> None:
    assert process.stdout is not None and process.stderr is not None
    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
    while selector.get_map():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(argv, 30)
        for key, _ in selector.select(remaining):
            chunk = os.read(key.fd, 64 * 1024)
            if not chunk:
                selector.unregister(key.fileobj)
                continue
            target = streams[key.data]
            target.extend(chunk)
            if len(target) > _COMMAND_OUTPUT_LIMIT:
                raise OverflowError("command output exceeds acquisition bound")


def _valid_ref(value: str) -> bool:
    return bool(
        _REF.fullmatch(value)
        and ".." not in value
        and "@{" not in value
        and not value.endswith(("/", ".", ".lock"))
    )


def load_repository_config(path: Path) -> list[RepositorySpec]:
    try:
        with path.open("rb") as handle:
            contents = handle.read(_CONFIG_BYTES_LIMIT + 1)
        if len(contents) > _CONFIG_BYTES_LIMIT:
            raise InputError("repository config exceeds the byte bound")
        raw: object = json.loads(contents)
    except InputError:
        raise
    except (OSError, ValueError) as error:
        raise InputError("repository config is unreadable") from error
    if not isinstance(raw, dict) or set(raw) != {"version", "repositories"}:
        raise InputError("repository config has an invalid envelope")
    entries = raw.get("repositories")
    if raw.get("version") != 1 or not isinstance(entries, list):
        raise InputError("repository config version is unsupported")
    if len(entries) > 256:
        raise InputError("repository config exceeds the acquisition bound")
    return _repository_specs(entries)


def _repository_specs(entries: list[object]) -> list[RepositorySpec]:
    result: list[RepositorySpec] = []
    seen_names: set[str] = set()
    seen_paths: set[Path] = set()
    for entry in entries:
        spec = _repository_spec(entry, seen_names, seen_paths)
        result.append(spec)
        seen_names.add(spec.name)
        seen_paths.add(spec.path)
    return result


def _repository_spec(
    entry: object, seen_names: set[str], seen_paths: set[Path]
) -> RepositorySpec:
    allowed = {"name", "path", "base", "forgejo", "github"}
    required = {"name", "path", "base"}
    _validate_repository_shape(entry, allowed, required)
    assert isinstance(entry, dict)
    _validate_forges(entry)
    name, raw_path, base = entry["name"], entry["path"], entry["base"]
    repository_path = Path(raw_path) if isinstance(raw_path, str) else Path()
    if not _valid_repository_identity(
        name, raw_path, base, repository_path, seen_names, seen_paths
    ):
        raise InputError("invalid or duplicate repository entry")
    return RepositorySpec(
        name, repository_path, base, entry.get("forgejo"), entry.get("github")
    )


def _valid_repository_identity(
    name: object,
    raw_path: object,
    base: object,
    repository_path: Path,
    seen_names: set[str],
    seen_paths: set[Path],
) -> bool:
    return (
        isinstance(name, str)
        and _NAME.fullmatch(name) is not None
        and name not in seen_names
        and isinstance(raw_path, str)
        and repository_path.is_absolute()
        and repository_path not in seen_paths
        and isinstance(base, str)
        and _valid_ref(base)
    )


def _validate_repository_shape(
    entry: object, allowed: set[str], required: set[str]
) -> None:
    if not isinstance(entry, dict) or not required <= set(entry):
        raise InputError("repository entry is incomplete")
    if set(entry) - allowed:
        raise InputError("repository entry contains unknown fields")


def _validate_forges(entry: dict[str, object]) -> None:
    for forge in ("forgejo", "github"):
        value = entry.get(forge)
        if value is not None and (
            not isinstance(value, str) or not _REPOSITORY.fullmatch(value)
        ):
            raise InputError(f"invalid {forge} repository")


def _git(
    spec: RepositorySpec, args: Sequence[str], runner: CommandRunner
) -> CommandResult:
    return runner(("git", "-C", str(spec.path), *args))


def _unmerged(head: str, spec: RepositorySpec, runner: CommandRunner) -> bool | None:
    result = _git(spec, ("merge-base", "--is-ancestor", head, spec.base), runner)
    if result.returncode == 0:
        return False
    if result.returncode == 1:
        return True
    return None


def _worktrees(
    spec: RepositorySpec, runner: CommandRunner
) -> tuple[list[GitWork], int]:
    result = _git(spec, ("worktree", "list", "--porcelain"), runner)
    if result.returncode:
        return [], result.returncode
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in [*result.stdout.splitlines(), ""]:
        if not line:
            if current:
                records.append(current)
                current = {}
            continue
        key, _, value = line.partition(" ")
        current[key] = value
    found: list[GitWork] = []
    for record in records:
        head = record.get("HEAD", "")
        if not re.fullmatch(r"[0-9a-fA-F]{40,64}", head):
            continue
        pending = _unmerged(head, spec, runner)
        if pending is None:
            return [], 2
        if pending:
            branch = record.get("branch", "").removeprefix("refs/heads/")
            found.append(GitWork(spec.name, branch or "(detached)", head.lower()))
    return sorted(found, key=lambda item: (item.branch, item.head)), 0


def _branches(spec: RepositorySpec, runner: CommandRunner) -> tuple[list[GitWork], int]:
    result = _git(
        spec,
        (
            "for-each-ref",
            f"--no-merged={spec.base}",
            "--format=%(refname:short)%09%(objectname)",
            "refs/heads",
        ),
        runner,
    )
    if result.returncode:
        return [], result.returncode
    found: list[GitWork] = []
    for line in result.stdout.splitlines():
        branch, separator, head = line.partition("\t")
        if (
            separator
            and _valid_ref(branch)
            and re.fullmatch(r"[0-9a-fA-F]{40,64}", head)
        ):
            found.append(GitWork(spec.name, branch, head.lower()))
    return sorted(found, key=lambda item: item.branch), 0


def _forgejo_prs(
    spec: RepositorySpec, runner: CommandRunner
) -> tuple[list[PullRequest], int]:
    if spec.forgejo is None:
        return [], 0
    result = runner(
        ("fj", "pr", "list", spec.forgejo, "--limit", str(_FORGEJO_PR_LIMIT))
    )
    if result.returncode:
        return [], result.returncode
    found: list[PullRequest] = []
    pattern = re.compile(r"^\s*#(\d+)\s+(.*?)\s{2,}(\S+)\s+->\s+(\S+)\s*$")
    for line in result.stdout.splitlines():
        match = pattern.match(line)
        if match:
            number, title, head, base = match.groups()
            found.append(
                PullRequest(
                    spec.name,
                    "forgejo",
                    int(number),
                    title.strip(),
                    f"https://git.adlimen.dev/{spec.forgejo}/pulls/{number}",
                    head,
                    base,
                )
            )
        elif line.strip() and "no open PRs" not in line:
            return [], 65
    return ([], 75) if len(found) >= _FORGEJO_PR_LIMIT else (found, 0)


def _github_prs(
    spec: RepositorySpec, runner: CommandRunner
) -> tuple[list[PullRequest], int]:
    if spec.github is None:
        return [], 0
    result = runner(
        (
            "gh",
            "pr",
            "list",
            "--repo",
            spec.github,
            "--state",
            "open",
            "--limit",
            str(_GITHUB_PR_LIMIT),
            "--json",
            "number,title,url,headRefName,baseRefName",
        )
    )
    if result.returncode:
        return [], result.returncode
    try:
        rows: object = json.loads(result.stdout)
    except ValueError:
        return [], 65
    if not isinstance(rows, list):
        return [], 65
    found: list[PullRequest] = []
    for row in rows:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), expected)
            for key, expected in (
                ("number", int),
                ("title", str),
                ("url", str),
                ("headRefName", str),
                ("baseRefName", str),
            )
        ):
            return [], 65
        found.append(
            PullRequest(
                spec.name,
                "github",
                row["number"],
                row["title"],
                f"https://github.com/{spec.github}/pull/{row['number']}",
                row["headRefName"],
                row["baseRefName"],
            )
        )
    return ([], 75) if len(found) >= _GITHUB_PR_LIMIT else (found, 0)


def collect_repository(
    spec: RepositorySpec,
    *,
    git_runner: CommandRunner = _default_runner,
    forge_runner: CommandRunner = _default_runner,
) -> RepositoryResult:
    result = RepositoryResult(spec.name)
    worktrees, code = _worktrees(spec, git_runner)
    if code:
        result.errors.append(SourceError("git-worktrees", spec.name, code))
    else:
        result.worktrees = worktrees
    branches, code = _branches(spec, git_runner)
    if code:
        result.errors.append(SourceError("git-branches", spec.name, code))
    else:
        result.branches = branches
    for source, collector in (("forgejo", _forgejo_prs), ("github", _github_prs)):
        pull_requests, code = collector(spec, forge_runner)
        if code:
            result.errors.append(SourceError(source, spec.name, code))
        else:
            result.pull_requests.extend(pull_requests)
    result.pull_requests.sort(key=lambda item: (item.forge, item.number))
    return result
