"""Bounded read-only source collection; raw remote text is never a report field."""

from __future__ import annotations

import http.client
import json
import os
import queue
import re
import selectors
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import closing, suppress
from datetime import UTC, datetime
from typing import cast
from urllib.parse import urlsplit

from orchestra.project_control.config import safe_url
from orchestra.project_control.models import (
    DIMENSIONS,
    CommandResult,
    Config,
    Observation,
    Point,
    Report,
    Runner,
)
from orchestra.project_control.snapshots import read_snapshot

LIMIT = 1024 * 1024
SHA = re.compile(r"[0-9a-f]{40,64}")


def _health_version(value: object) -> str | None:
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"v?\d+[.\w+-]{0,60}", value)
        else None
    )


def _health_sha(value: object) -> str | None:
    return value if isinstance(value, str) and SHA.fullmatch(value) else None


def _health_checks(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    return {
        key: value[key]
        for key in ("database", "redis")
        if value.get(key) in {"healthy", "unhealthy", "ok", "error"}
    }


def _health_result(
    status: object, checks: dict[str, object], sha: str | None, version: str | None
) -> str:
    if status in {"unhealthy", "error"} or any(
        value in {"unhealthy", "error"} for value in checks.values()
    ):
        return "error"
    return "attention" if not sha or not version or status == "degraded" else "ok"


def _point_query_fields(points: tuple[Point, ...]) -> list[str]:
    fields = []
    for index, item in enumerate(points):
        if item.kind == "manual":
            continue
        kind = "issue" if item.kind == "github_issue" else "pullRequest"
        fields.append(f"p{index}: {kind}(number:{item.number}) {{ number state }}")
    return fields


def _manual_point(point: Point, observed_at: str) -> Observation:
    return Observation(
        point.id,
        point.dimension,
        "not_verified",
        point.original_source,
        observed_at,
        {
            "title": point.title,
            "original_source": point.original_source,
            "delivery": "not_verified",
            "reason": "manual_evidence_required",
        },
        point.owner,
        "Verificare il punto originale con una prova attuale.",
    )


def _remote_point(
    point: Point, raw: object, repository: str, observed_at: str
) -> tuple[Observation, bool]:
    state = raw.get("state") if isinstance(raw, dict) else None
    valid = (
        isinstance(raw, dict)
        and isinstance(state, str)
        and state in {"OPEN", "CLOSED", "MERGED"}
        and raw.get("number") == point.number
    )
    if not valid:
        state = "not_verified"
    resource = "issues" if point.kind == "github_issue" else "pull"
    facts: dict[str, object] = {
        "number": point.number,
        "tracker_state": state,
        "original_source": point.original_source,
        "title": point.title,
        "delivery": "not_verified",
    }
    observation = Observation(
        point.id,
        point.dimension,
        "not_verified" if state == "not_verified" else "attention",
        f"https://github.com/{repository}/{resource}/{point.number}",
        observed_at,
        facts,
        point.owner,
        "Confrontare i criteri originali con codice online e prova funzionale.",
    )
    return observation, not valid


class SourceError(ValueError):
    """Source not available or outside its expected contract."""


def kill_group(pid: int) -> None:
    with suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


class NativeRunner:
    def run(self, command: list[str], timeout: float) -> CommandResult:
        try:
            with subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                env={
                    **os.environ,
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_ASKPASS": "true",
                    "GH_PROMPT_DISABLED": "1",
                    "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=10",
                },
            ) as process:
                if process.stdout is None:
                    raise SourceError("stdout_unavailable")
                output = bytearray()
                end = time.monotonic() + timeout
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while selector.get_map():
                        if time.monotonic() >= end:
                            kill_group(process.pid)
                            return CommandResult(124, "")
                        for key, _ in selector.select(
                            min(0.1, max(0, end - time.monotonic()))
                        ):
                            part = os.read(key.fd, 65536)
                            if not part:
                                selector.unregister(process.stdout)
                            else:
                                output.extend(part)
                                if len(output) > LIMIT:
                                    kill_group(process.pid)
                                    return CommandResult(125, "")
                    try:
                        code = process.wait(timeout=max(0.01, end - time.monotonic()))
                    except subprocess.TimeoutExpired:
                        kill_group(process.pid)
                        return CommandResult(124, "")
                return CommandResult(code, output.decode("utf-8", errors="replace"))
        except (OSError, ValueError):
            return CommandResult(127, "")


def _health_response(url: str, timeout: float) -> dict[str, object]:
    target = urlsplit(safe_url(url))
    if target.hostname is None:
        raise SourceError("invalid_https_target")
    with closing(
        http.client.HTTPSConnection(target.hostname, target.port, timeout=timeout)
    ) as connection:
        connection.request(
            "GET",
            target.path or "/",
            headers={"User-Agent": "Orchestra-project-control/1"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise SourceError("http_status_or_redirect")
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise SourceError("response_limit")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise SourceError("response_shape")
    return cast(dict[str, object], parsed)


def http_health(url: str, timeout: float) -> dict[str, object]:
    """Bound DNS and slow streaming as well as individual socket operations."""
    safe_url(url)
    responses: queue.Queue[dict[str, object] | None] = queue.Queue(maxsize=1)

    def request() -> None:
        try:
            responses.put(_health_response(url, timeout))
        except (OSError, ValueError, http.client.HTTPException):
            responses.put(None)

    threading.Thread(target=request, daemon=True).start()
    try:
        response = responses.get(timeout=timeout)
    except queue.Empty:
        raise SourceError("http_timeout") from None
    if response is None:
        raise SourceError("http_unavailable")
    return response


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


class Collector:
    def __init__(
        self,
        config: Config,
        runner: Runner,
        http: Callable[[str, float], dict[str, object]],
        now: str,
    ):
        self.config, self.runner, self.http, self.now = config, runner, http, now
        self.deadline = time.monotonic() + 90
        self.report = Report(config.project, now, [])
        self.github_sha: str | None = None
        self.forgejo_sha: str | None = None

    def timeout(self) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise SourceError("budget_exhausted")
        return min(float(self.config.timeout_seconds), remaining)

    def command(self, args: list[str]) -> str:
        result = self.runner.run(args, self.timeout())
        if result.code or len(result.output.encode("utf-8")) > LIMIT:
            raise SourceError("command_unavailable")
        return result.output

    def git(self, *args: str) -> str:
        return self.command(
            [
                "git",
                "-C",
                self.config.repository_path,
                "-c",
                "protocol.ext.allow=never",
                "-c",
                "protocol.file.allow=never",
                *args,
            ]
        )

    def record(
        self,
        dimension: str,
        source: str,
        callback: Callable[[], tuple[str, dict[str, object]]],
    ) -> None:
        try:
            status, facts = callback()
        except (OSError, ValueError, TypeError, KeyError):
            status, facts = "not_verified", {"reason": "source_unavailable"}
            self.report.partial = True
        self.report.observations.append(
            Observation(
                dimension,
                dimension,
                status,
                source,
                self.now,
                facts,
                self.config.owner,
                "Verificare la fonte e ripetere il controllo."
                if status == "not_verified"
                else (
                    "Confrontare i risultati con il lavoro previsto; "
                    "collaudo funzionale separato."
                ),
            )
        )

    def health(self) -> tuple[str, dict[str, object]]:
        raw = self.http(self.config.health_url, self.timeout())
        status = raw.get("status")
        if status not in {"healthy", "unhealthy", "degraded", "ok", "error"}:
            raise SourceError("health_shape")
        version = _health_version(raw.get("version"))
        sha = _health_sha(raw.get("git_commit"))
        safe_checks = _health_checks(raw.get("checks"))
        result = _health_result(status, safe_checks, sha, version)
        return result, {
            "service_status": status,
            "version": version,
            "git_commit": sha,
            "checks": safe_checks,
        }

    def ci(self) -> tuple[str, dict[str, object]]:
        def remote(name: str) -> str:
            output = self.git("ls-remote", "--heads", name, "refs/heads/main")
            matches = re.findall(r"^([0-9a-f]{40,64})\s+refs/heads/main$", output, re.M)
            if len(matches) != 1:
                raise SourceError("remote_tip_missing")
            return str(matches[0])

        self.github_sha = remote(
            "https://github.com/" + self.config.github_repo + ".git"
        )
        self.forgejo_sha = remote(self.config.forgejo_remote)
        result = self.runner.run(
            ["fj", "ci", "status", self.config.forgejo_repo, self.forgejo_sha],
            self.timeout(),
        )
        if result.code not in {0, 1} or len(result.output.encode()) > LIMIT:
            raise SourceError("ci_unavailable")
        output = result.output
        match = re.search(
            r"^Forgejo CI: (success|failure|pending|error) \((\d+) checks\)",
            output,
            re.M,
        )
        if not match:
            raise SourceError("ci_shape")
        state, count = match.groups()
        aligned = self.github_sha == self.forgejo_sha
        return (
            "error"
            if state in {"failure", "error"}
            else "ok"
            if state == "success" and aligned and int(count) > 0
            else "attention"
        ), {
            "github_main": self.github_sha,
            "forgejo_main": self.forgejo_sha,
            "remotes_aligned": aligned,
            "state": state,
            "checks": int(count),
        }

    def github_list(self, resource: str, *, bugs_only: bool = False) -> list[object]:
        args = [
            "gh",
            resource,
            "list",
            "-R",
            self.config.github_repo,
            "--state",
            "open",
            "--limit",
            "1000",
            "--json",
            "number,state",
        ]
        if bugs_only:
            args.extend(["--label", "bug"])
        output = self.command(args)
        rows = json.loads(output)
        if not isinstance(rows, list) or any(
            not isinstance(r, dict) or type(r.get("number")) is not int for r in rows
        ):
            raise SourceError("listing_shape")
        return rows

    def prs(self) -> tuple[str, dict[str, object]]:
        rows = self.github_list("pr")
        output = self.command(
            ["fj", "pr", "list", self.config.forgejo_repo, "--limit", "100"]
        )
        numbers = re.findall(r"^\s+#(\d+)\s", output, re.M)
        if not numbers and "(no open PRs)" not in output:
            raise SourceError("listing_shape")
        complete = len(rows) < 1000 and len(numbers) < 100
        return ("attention" if rows or numbers or not complete else "ok"), {
            "github_open": len(rows),
            "github_complete": len(rows) < 1000,
            "forgejo_open_lower_bound": len(numbers),
            "forgejo_complete": len(numbers) < 100,
            "reconciliation": "not_verified",
        }

    def worktrees(self) -> tuple[str, dict[str, object]]:
        output = self.git("worktree", "list", "--porcelain")
        branches = self.git("for-each-ref", "--format=%(refname)", "refs/heads/")
        return "attention", {
            "registered": sum(
                line.startswith("worktree ") for line in output.splitlines()
            ),
            "locked": sum(line.startswith("locked") for line in output.splitlines()),
            "prunable": sum(
                line.startswith("prunable") for line in output.splitlines()
            ),
            "local_branches": len(branches.splitlines()),
            "removal_safety": "not_verified",
        }

    def issues(self, *, bugs_only: bool = False) -> tuple[str, dict[str, object]]:
        rows = self.github_list("issue", bugs_only=bugs_only)
        return "attention" if rows else "ok", {
            "github_open": len(rows),
            "github_complete": len(rows) < 1000,
            "app_bug_reports": "not_verified",
            "scope": "bug_label" if bugs_only else "all_open_issues",
        }

    def points(self) -> None:
        if not self.config.points:
            return
        nodes = self._point_nodes()
        for i, p in enumerate(self.config.points):
            if p.kind == "manual":
                self.report.points.append(_manual_point(p, self.now))
                continue
            observation, partial = _remote_point(
                p, nodes.get(f"p{i}"), self.config.github_repo, self.now
            )
            self.report.points.append(observation)
            self.report.partial |= partial

    def _point_nodes(self) -> dict[str, object]:
        fields = _point_query_fields(self.config.points)
        owner, name = self.config.github_repo.split("/")
        query = (
            f'query {{ repository(owner:"{owner}",name:"{name}") {{ '
            + " ".join(fields)
            + " } }"
        )
        try:
            raw = (
                json.loads(
                    self.command(["gh", "api", "graphql", "-f", "query=" + query])
                )
                if fields
                else {"data": {"repository": {}}}
            )
            nodes = raw["data"]["repository"]
            if not isinstance(nodes, dict):
                raise SourceError("points_shape")
            return nodes
        except (OSError, ValueError, TypeError, KeyError):
            self.report.partial = True
            return {}

    def run(self) -> Report:
        checks = {
            "health": (self.config.health_url, self.health),
            "ci": ("git ls-remote; fj ci status sul commit corrente", self.ci),
            "prs": ("gh pr list; fj pr list (metadati e conteggi)", self.prs),
            "worktrees_branches": (
                "git worktree list; git for-each-ref",
                self.worktrees,
            ),
            "bugs": (
                "gh issue list --label bug; segnalazioni applicative non lette",
                lambda: self.issues(bugs_only=True),
            ),
            "roadmap": (
                "gh issue list e punti configurati; criteri non collaudati",
                self.issues,
            ),
        }
        snapshots = {source.dimension: source for source in self.config.sources}
        for dimension in DIMENSIONS:
            if dimension in snapshots:
                observation = read_snapshot(self.config, snapshots[dimension], self.now)
                self.report.observations.append(observation)
                self.report.partial |= observation.status == "not_verified"
            elif dimension in checks:
                source, callback = checks[dimension]
                self.record(dimension, source, callback)
            else:
                self.report.observations.append(
                    Observation(
                        dimension,
                        dimension,
                        "not_configured",
                        "Adattatore non ancora collegato.",
                        self.now,
                        {},
                        self.config.owner,
                        "Collegare la fonte esistente /health e verificarne la data.",
                    )
                )
        self.points()
        return self.report


def collect(
    config: Config,
    *,
    runner: Runner | None = None,
    http: Callable[[str, float], dict[str, object]] = http_health,
    clock: Callable[[], str] = timestamp,
) -> Report:
    return Collector(config, runner or NativeRunner(), http, clock()).run()
