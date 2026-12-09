"""Synthetic control journeys; no runtime sources or network access."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from orchestra.project_control.collect import collect
from orchestra.project_control.config import ConfigError, load_config
from orchestra.project_control.models import CommandResult
from orchestra.project_control.render import detail, summary

SHA = "a" * 40
OTHER = "b" * 40


def config(tmp_path: Path, extra: str = ""):
    p = tmp_path / "pilot.toml"
    p.write_text(f'''version = 1
project = "pilot"
repository_path = "{tmp_path}"
github_repo = "example/pilot"
forgejo_repo = "example/pilot"
forgejo_remote = "fj"
health_url = "https://example.test/health"
owner = "PM"
timeout_seconds = 2
{extra}
''')
    return load_config(p, "pilot")


class Runner:
    def __init__(
        self, fail: str = "", divergent: bool = False, truncated: bool = False
    ):
        self.calls = []
        self.fail = fail
        self.divergent = divergent
        self.truncated = truncated

    def run(self, command: list[str], timeout: float) -> CommandResult:
        self.calls.append(command)
        if command[0] == self.fail:
            return CommandResult(1, "password=never-print-this")
        if command[0] == "fj":
            text = (
                "Forgejo CI: success (30 checks)"
                if "status" in command
                else "  (no open PRs)"
            )
        elif command[0] == "gh":
            text = (
                json.dumps([{"number": i + 1, "state": "OPEN"} for i in range(1000)])
                if self.truncated
                else "[]"
            )
        elif "ls-remote" in command:
            sha = OTHER if self.divergent and "fj" in command else SHA
            text = sha + "\trefs/heads/main\n"
        elif "worktree" in command:
            text = f"worktree /synthetic\nHEAD {SHA}\nbranch refs/heads/main\n\n"
        elif "for-each-ref" in command:
            text = "refs/heads/main\n"
        else:
            text = ""
        return CommandResult(0, text)


def healthy(url: str, timeout: float) -> dict[str, object]:
    return {
        "status": "healthy",
        "version": "v1.0.0",
        "git_commit": SHA,
        "checks": {"database": "healthy", "redis": "healthy"},
        "password": "never-print-this",
    }


def run(tmp_path: Path, **kwargs):
    return collect(
        config(tmp_path),
        runner=Runner(**kwargs),
        http=healthy,
        clock=lambda: "2026-01-01T00:00:00+00:00",
    )


def test_real_sources_contract_and_all_dimensions(tmp_path):
    r = run(tmp_path)
    assert len(r.observations) == 11
    assert r.observations[0].status == "ok"
    missing = {o.dimension for o in r.observations if o.status == "not_configured"}
    assert {"previews", "cleanup", "security", "deps", "performance"} <= missing
    assert "never-print-this" not in json.dumps(r.to_dict())
    assert r.observed_at == "2026-01-01T00:00:00+00:00"


def test_ci_uses_current_remote_sha(tmp_path):
    runner = Runner()
    collect(config(tmp_path), runner=runner, http=healthy)
    ci = next(c for c in runner.calls if c[:3] == ["fj", "ci", "status"])
    assert ci[-1] == SHA
    assert all("fetch" not in c and "checkout" not in c for c in runner.calls)


def test_endpoint_failure_preserves_other_sources(tmp_path):
    def broken(url: str, timeout: float):
        raise OSError("password=never-print-this")

    r = collect(config(tmp_path), runner=Runner(), http=broken)
    assert r.partial
    assert r.observations[0].status == "not_verified"
    assert next(o for o in r.observations if o.dimension == "ci").status == "ok"
    assert "never-print-this" not in json.dumps(r.to_dict())


def test_forgejo_failure_is_not_success(tmp_path):
    r = run(tmp_path, fail="fj")
    assert r.partial
    assert (
        next(o for o in r.observations if o.dimension == "ci").status == "not_verified"
    )


def test_divergent_main_is_explicit(tmp_path):
    r = run(tmp_path, divergent=True)
    assert (
        next(o for o in r.observations if o.dimension == "ci").facts["remotes_aligned"]
        is False
    )


def test_listing_limit_never_claims_exact_count(tmp_path):
    r = run(tmp_path, truncated=True)
    facts = next(o for o in r.observations if o.dimension == "prs").facts
    assert facts["github_complete"] is False


def test_unknown_deployed_sha_is_not_inferred(tmp_path):
    def unknown(url: str, timeout: float):
        return {"status": "healthy", "version": "v1.0.0", "git_commit": "unknown"}

    r = collect(config(tmp_path), runner=Runner(), http=unknown)
    assert r.observations[0].facts["git_commit"] is None
    assert r.observations[0].status == "attention"


def test_summary_is_short_formatted_and_no_fake_asks(tmp_path):
    s = summary(run(tmp_path))
    assert len(s.splitlines()) <= 12
    assert s.startswith("*") and s.splitlines()[-1].startswith("*Da fare per te:*")
    assert "|" not in s and "unisci" not in s.lower()
    assert sum("Da fare per te" in line for line in s.splitlines()) == 1


def test_one_detail_or_unknown_id(tmp_path):
    r = run(tmp_path)
    assert "*Fonte:*" in detail(r, "health")
    with pytest.raises(ValueError):
        detail(r, "missing")


@pytest.mark.parametrize("extra", ['commands = ["delete"]', "version = 2"])
def test_invalid_config_rejected(tmp_path, extra):
    with pytest.raises(ConfigError):
        config(tmp_path, extra)


def test_config_identity_and_credentials_rejected(tmp_path):
    c = config(tmp_path)
    p = tmp_path / "pilot.toml"
    with pytest.raises(ConfigError):
        load_config(p, "different")
    p.write_text(
        p.read_text().replace(
            "https://example.test", "https://user:secret@example.test"
        )
    )
    with pytest.raises(ConfigError):
        load_config(p, c.project)


def test_default_collection_creates_no_files(tmp_path):
    c = config(tmp_path)
    before = set(tmp_path.iterdir())
    collect(c, runner=Runner(), http=healthy)
    assert set(tmp_path.iterdir()) == before


def test_points_have_current_metadata_and_no_remote_text(tmp_path):
    c = config(
        tmp_path,
        """
[[points]]
id = "original-item"
dimension = "roadmap"
title = "Configured item"
kind = "github_issue"
number = 42
original_source = "https://example.test/original"
owner = "PM"
""",
    )

    class PointsRunner(Runner):
        def run(self, command: list[str], timeout: float) -> CommandResult:
            if command[:3] == ["gh", "api", "graphql"]:
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "data": {
                                "repository": {
                                    "p0": {
                                        "number": 42,
                                        "state": "CLOSED",
                                        "body": "password=do-not-render",
                                    }
                                }
                            }
                        }
                    ),
                )
            return super().run(command, timeout)

    r = collect(c, runner=PointsRunner(), http=healthy)
    assert r.points[0].facts["tracker_state"] == "CLOSED"
    assert r.points[0].facts["delivery"] == "not_verified"
    assert "do-not-render" not in json.dumps(r.to_dict())
    assert "Configured item" in detail(r, "original-item")


def test_failed_ci_is_evidence_not_unavailable(tmp_path):
    class FailedCI(Runner):
        def run(self, command: list[str], timeout: float) -> CommandResult:
            if command[:3] == ["fj", "ci", "status"]:
                return CommandResult(1, "Forgejo CI: failure (30 checks)")
            return super().run(command, timeout)

    r = collect(config(tmp_path), runner=FailedCI(), http=healthy)
    assert next(o for o in r.observations if o.dimension == "ci").status == "error"
    assert not r.partial


def test_cli_json_detail_and_unknown_id_without_collection(
    tmp_path, monkeypatch, capsys
):
    from orchestra.project_control import cli

    config(tmp_path)
    r = run(tmp_path)
    monkeypatch.setattr(cli, "collect", lambda c: r)
    args = ["pilot", "--config", str(tmp_path / "pilot.toml")]
    assert cli.main([*args, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["schema_version"] == 1
    assert cli.main([*args, "--detail", "health"]) == 0
    assert "*Fonte:*" in capsys.readouterr().out
    monkeypatch.setattr(
        cli, "collect", lambda c: pytest.fail("must not collect unknown detail")
    )
    assert cli.main([*args, "--detail", "unknown"]) == 1


def test_cli_partial_exit_and_environment_config(tmp_path, monkeypatch, capsys):
    from orchestra.project_control import cli

    config(tmp_path)
    monkeypatch.setenv("ORCHESTRA_CONTROL_CONFIG_DIR", str(tmp_path))
    r = run(tmp_path, fail="fj")
    monkeypatch.setattr(cli, "collect", lambda c: r)
    assert cli.main(["pilot"]) == 2
    assert "*Da fare per te:*" in capsys.readouterr().out


def test_native_runner_bounds_output_and_timeout(monkeypatch):
    import sys

    from orchestra.project_control import collect as module

    monkeypatch.setattr(module, "LIMIT", 100)
    runner = module.NativeRunner()
    assert runner.run([sys.executable, "-c", 'print("x"*1000)'], 1).code == 125
    assert (
        runner.run([sys.executable, "-c", "import time;time.sleep(2)"], 0.03).code
        == 124
    )
    assert runner.run(["nonexistent-synthetic-executable"], 0.03).code == 127


def test_http_wall_timeout_bounds_slow_transport(monkeypatch):
    import time

    from orchestra.project_control import collect as module

    def slow(url, timeout):
        time.sleep(0.3)
        return {}

    monkeypatch.setattr(module, "_health_response", slow)
    start = time.monotonic()
    with pytest.raises(module.SourceError):
        module.http_health("https://example.test", 0.01)
    assert time.monotonic() - start < 0.15


def test_global_budget_stops_starting_commands(tmp_path, monkeypatch):
    from orchestra.project_control import collect as module

    elapsed = [0.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: elapsed[0])

    class SlowRunner(Runner):
        def run(self, command: list[str], timeout: float) -> CommandResult:
            elapsed[0] += timeout
            return CommandResult(124, "")

    collect(config(tmp_path), runner=SlowRunner(), http=healthy)
    assert elapsed[0] <= 90


@pytest.mark.parametrize("check", ["database", "redis"])
@pytest.mark.parametrize("state", ["unhealthy", "error"])
def test_unhealthy_dependency_overrides_top_level_health(tmp_path, check, state):
    def inconsistent(url, timeout):
        return {**healthy(url, timeout), "checks": {check: state}}

    r = collect(config(tmp_path), runner=Runner(), http=inconsistent)
    assert r.observations[0].status == "error"
    assert "servizio sano" not in summary(r)


def test_summary_exposes_divergence(tmp_path):
    assert "non allineati" in summary(run(tmp_path, divergent=True))


def test_security_failure_visible_even_when_service_is_healthy(tmp_path):
    r = run(tmp_path)
    security = next(o for o in r.observations if o.dimension == "security")
    security.status = "error"
    security.facts = {"gate": "FAIL", "freshness": "fresh"}
    text = summary(r)
    assert "servizio sano" in text
    assert "• *Problemi:* Sicurezza" in text
    assert len(text.splitlines()) <= 12


def test_http_transport_rejects_non_https_before_starting_worker(monkeypatch):
    import orchestra.project_control.collect as module

    called = []
    monkeypatch.setattr(
        module, "_health_response", lambda *args: called.append(args) or {}
    )
    with pytest.raises(ValueError):
        module.http_health("http://example.test/health", 0.1)
    assert called == []


@pytest.mark.parametrize(
    "argv", [[], ["pilot", "--unknown"], ["pilot", "--json", "--detail", "health"]]
)
def test_usage_errors_are_not_partial_runs(argv):
    from orchestra.project_control.cli import main

    with pytest.raises(SystemExit) as error:
        main(argv)
    assert error.value.code == 1


def test_http_protocol_failure_is_reported_without_timeout_or_traceback(
    monkeypatch, capsys
):
    import http.client

    import orchestra.project_control.collect as module

    def failure(*args):
        raise http.client.BadStatusLine("sensitive-synthetic")

    monkeypatch.setattr(module, "_health_response", failure)
    with pytest.raises(module.SourceError, match="http_unavailable"):
        module.http_health("https://example.test/health", 0.1)
    assert "sensitive-synthetic" not in capsys.readouterr().err


def test_child_exit_race_keeps_timeout_code(monkeypatch):
    import sys

    import orchestra.project_control.collect as module

    original = module.os.killpg

    def raced(pid, sig):
        original(pid, sig)
        raise ProcessLookupError

    monkeypatch.setattr(module.os, "killpg", raced)
    result = module.NativeRunner().run(
        [sys.executable, "-c", "import time; time.sleep(1)"], 0.01
    )
    assert result.code == 124
