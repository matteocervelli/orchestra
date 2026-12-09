"""Existing evidence adapters, using synthetic files only."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from orchestra.project_control.config import ConfigError, load_config
from orchestra.project_control.models import Config, Source
from orchestra.project_control.snapshots import read_snapshot

NOW = "2026-01-10T12:00:00+00:00"
FRESH = "2026-01-10T11:00:00+00:00"
STALE = "2026-01-01T00:00:00+00:00"


def cfg(tmp_path):
    return Config(
        "pilot",
        str(tmp_path),
        "example/pilot",
        "example/pilot",
        "fj",
        "https://example.test/health",
        "PM",
        2,
    )


def source(tmp_path, dimension, fmt, data, *, max_age=86400):
    p = tmp_path / ("report.md" if fmt == "health_markdown" else "report.json")
    p.write_text(data if isinstance(data, str) else json.dumps(data))
    return Source(dimension, str(p), fmt, max_age, "pilot")


def preview(at=FRESH, **entry):
    return {
        "generated": at,
        "previews": {
            "one": {
                "repo": "pilot",
                "state": "live",
                "owner": "operator",
                "expires_at": "2026-01-11T00:00:00+00:00",
                "limits": {"cpu": 1, "memory_mb": 512},
                **entry,
            }
        },
    }


def cleanup(at=FRESH, **fields):
    return {
        "schema_version": 1,
        "repository": "example/pilot",
        "mode": "report-only",
        "captured_at": at,
        "coverage": "complete",
        "candidate_totals": {"worktrees": 1, "containers": 2},
        **fields,
    }


def health(day="2026-01-10", limit=""):
    return (
        f"# Health full pilot (example/pilot), {day}\n{limit}\n"
        "## Security [PASS]\n\n## Dependencies [WARN]\n"
    )


def test_fresh_preview_registry_and_ignored_sensitive_fields(tmp_path):
    raw = preview(
        password="sensitive-synthetic",
        login="sensitive-synthetic",
        error="sensitive-synthetic",
    )
    src = source(tmp_path, "previews", "preview_registry", raw)
    before = Path(src.path).read_bytes()
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "ok" and o.facts["selected"] == 1
    assert o.facts["freshness"] == "fresh"
    assert "sensitive-synthetic" not in json.dumps(o.facts)
    assert Path(src.path).read_bytes() == before


def test_missing_preview_owner_expiry_and_limits_require_attention(tmp_path):
    src = source(
        tmp_path,
        "previews",
        "preview_registry",
        preview(owner=None, expires_at=None, limits=None),
    )
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "attention"
    assert (
        o.facts["missing_owner"]
        == o.facts["missing_expiry"]
        == o.facts["missing_limits"]
        == 1
    )


def test_legacy_health_project_label_is_case_insensitive(tmp_path):
    text = health("2026-01-01").replace("Health full pilot", "Health full PILOT")
    src = source(tmp_path, "security", "health_markdown", text)
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "not_verified"
    assert o.facts["freshness"] == "stale"


def test_cleanup_preserves_source_mode(tmp_path):
    src = source(tmp_path, "cleanup", "cleanup_json", cleanup(mode="audit"))
    assert read_snapshot(cfg(tmp_path), src, NOW).facts["mode"] == "audit"


def test_preview_filters_other_project_and_unknown_states(tmp_path):
    raw = preview(state="invented-state")
    src = source(tmp_path, "previews", "preview_registry", raw)
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"
    raw["previews"]["one"]["repo"] = "other"
    src = source(tmp_path, "previews", "preview_registry", raw)
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "ok" and o.facts["selected"] == 0


@pytest.mark.parametrize(
    "dimension,fmt,data",
    [
        ("previews", "preview_registry", preview(STALE)),
        ("cleanup", "cleanup_json", cleanup(STALE)),
        ("security", "health_markdown", health("2026-01-01")),
        ("deps", "health_markdown", health("2026-01-01")),
        ("performance", "postgres_aggregate", {"captured_at": STALE, "results": []}),
    ],
)
def test_stale_sources_never_invent_current_counts(tmp_path, dimension, fmt, data):
    src = source(tmp_path, dimension, fmt, data)
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "not_verified"
    assert o.facts["freshness"] == "stale"
    assert o.facts["source_timestamp"]
    assert "selected" not in o.facts and "candidate_total" not in o.facts


@pytest.mark.parametrize("time", [None, "bad-date", "2026-01-11T00:00:00Z"])
def test_missing_invalid_or_future_evidence_time(tmp_path, time):
    src = source(tmp_path, "previews", "preview_registry", preview(time))
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


def test_fresh_cleanup_is_project_inventory_not_lane_receipt(tmp_path):
    src = source(tmp_path, "cleanup", "cleanup_json", cleanup())
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "attention" and o.facts["candidate_total"] == 3
    src = source(
        tmp_path,
        "cleanup",
        "cleanup_json",
        {"status": "ok", "mode": "report-only", "reason": "synthetic"},
    )
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


@pytest.mark.parametrize(
    "fields",
    [
        {"repository": "other/repo"},
        {"mode": "apply"},
        {"coverage": "partial"},
        {"candidate_totals": {"containers": True}},
    ],
)
def test_cleanup_wrong_identity_mode_or_schema_is_not_inventory(tmp_path, fields):
    src = source(tmp_path, "cleanup", "cleanup_json", cleanup(**fields))
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


def test_health_dimension_gates_and_full_document_limits(tmp_path):
    src = source(tmp_path, "security", "health_markdown", health())
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "ok"
    assert (
        read_snapshot(cfg(tmp_path), replace(src, dimension="deps"), NOW).status
        == "attention"
    )
    src = source(
        tmp_path,
        "security",
        "health_markdown",
        health().replace("Security [PASS]", "Security [FAIL]"),
    )
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "error"
    for limit in [
        "Audit non integralmente eseguito",
        "Security not executed",
        "Copertura parziale",
    ]:
        src = source(tmp_path, "security", "health_markdown", health(limit=limit))
        assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


def test_individual_secret_check_cannot_certify_security(tmp_path):
    text = (
        "# Health full pilot (example/pilot), 2026-01-10\n## Security\nSegreti [PASS]\n"
    )
    src = source(tmp_path, "security", "health_markdown", text)
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"
    src = source(
        tmp_path,
        "security",
        "health_markdown",
        health().replace("(example/pilot)", "(other/repo)"),
    )
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


def test_fresh_postgres_capture_without_typed_metrics_is_not_performance_pass(tmp_path):
    raw = {
        "captured_at": FRESH,
        "results": [
            {
                "host": "synthetic",
                "database": "pilot",
                "exit": 0,
                "stdout": "sensitive-synthetic",
                "stderr": "sensitive-synthetic",
            }
        ],
    }
    src = source(tmp_path, "performance", "postgres_aggregate", raw)
    o = read_snapshot(cfg(tmp_path), src, NOW)
    assert o.status == "not_verified" and o.facts["matched_databases"] == 1
    assert o.facts["coverage"] == "unverified"
    assert "sensitive-synthetic" not in json.dumps(o.facts)


def test_sources_regular_bounded_and_no_secret_file_reads(tmp_path):
    src = source(tmp_path, "previews", "preview_registry", preview())
    assert (
        read_snapshot(cfg(tmp_path), replace(src, path=str(tmp_path)), NOW).status
        == "not_verified"
    )
    link = tmp_path / "linked.json"
    link.symlink_to(src.path)
    assert (
        read_snapshot(cfg(tmp_path), replace(src, path=str(link)), NOW).status
        == "not_verified"
    )
    assert (
        read_snapshot(
            cfg(tmp_path), replace(src, path=str(tmp_path / "missing")), NOW
        ).status
        == "not_verified"
    )
    Path(src.path).write_text("{bad-json")
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"
    Path(src.path).write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


def test_config_sources_and_manual_baseline_without_numbers(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(f'''version = 1
project = "pilot"
repository_path = "{tmp_path}"
github_repo = "example/pilot"
forgejo_repo = "example/pilot"
forgejo_remote = "fj"
health_url = "https://example.test/health"
owner = "PM"
[sources.previews]
path = "{tmp_path}/previews.json"
format = "preview_registry"
project_key = "pilot"
[[points]]
id = "manual-old"
dimension = "roadmap"
title = "Original request"
kind = "manual"
original_source = "https://example.test/discussion"
owner = "PM"
''')
    c = load_config(p, "pilot")
    assert c.points[0].number is None and c.sources[0].max_age_seconds == 86400
    p.write_text(p.read_text().replace("preview_registry", "postgres_aggregate"))
    with pytest.raises(ConfigError):
        load_config(p, "pilot")


def test_nested_secret_gate_does_not_certify_dimension(tmp_path):
    text = (
        "# Health full pilot (example/pilot), 2026-01-10\n"
        "## Security\n### Segreti\nGate: PASS\n"
    )
    src = source(tmp_path, "security", "health_markdown", text)
    assert read_snapshot(cfg(tmp_path), src, NOW).status == "not_verified"


def test_manual_points_preserved_without_any_remote_calls(tmp_path):
    from orchestra.project_control.collect import Collector
    from orchestra.project_control.models import Point

    class NoRunner:
        def run(self, command, timeout):
            pytest.fail("manual baseline must not trigger a remote command")

    points = tuple(
        Point(
            f"old-{i}",
            "roadmap",
            "Original point",
            "manual",
            None,
            "https://example.test/discussion",
            "PM",
        )
        for i in range(51)
    )
    c = replace(cfg(tmp_path), points=points)
    collector = Collector(c, NoRunner(), lambda url, timeout: {}, NOW)
    collector.points()
    assert len(collector.report.points) == 51
    assert all(o.status == "not_verified" for o in collector.report.points)
    assert not collector.report.partial


def test_all_dimensions_use_configured_snapshot_adapters(tmp_path, monkeypatch):
    from orchestra.project_control.collect import Collector
    from orchestra.project_control.models import Observation
    from orchestra.project_control.render import detail, summary

    class NoRunner:
        def run(self, command, timeout):
            pytest.fail("network not part of this synthetic integration")

    src = source(tmp_path, "previews", "preview_registry", preview(STALE))
    c = replace(cfg(tmp_path), sources=(src,))
    collector = Collector(c, NoRunner(), lambda url, timeout: {}, NOW)

    def record(self, dimension, source, callback):
        self.report.observations.append(
            Observation(
                dimension, dimension, "not_verified", source, NOW, {}, "PM", "Verify"
            )
        )

    monkeypatch.setattr(Collector, "record", record)
    report = collector.run()
    assert len(report.observations) == 11
    assert report.partial
    assert "scadut" in summary(report)
    assert "evidenza del" in detail(report, "previews")
    assert json.loads(json.dumps(report.to_dict()))["schema_version"] == 1
