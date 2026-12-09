from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from orchestra.open_work import CanvasError
from orchestra.open_work_delivery import (
    CANVAS_SECTION_IDENTITY,
    append_audit,
    load_canvas_section_id,
    update_canvas_section,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "bin/lavori_aperti.py"
PATCH = ROOT / "deploy/adapters/lavori-aperti-routine.patch"
FIXTURES = ROOT / "tests/fixtures/lavori_aperti"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lavori_aperti_cli", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_canvas_update_replaces_only_the_unique_section_and_reads_it_back() -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    marker_seen = False

    def api(method: str, payload: dict[str, object]) -> dict[str, object]:
        nonlocal marker_seen
        calls.append((method, payload))
        if method == "canvases.edit":
            change = payload["changes"]
            assert isinstance(change, list) and len(change) == 1
            assert change[0]["operation"] == "replace"
            assert change[0]["section_id"] == "section-open-work"
            content = change[0]["document_content"]
            assert content["markdown"].startswith(
                f"```text\n{CANVAS_SECTION_IDENTITY}\n"
            )
            marker_seen = True
            return {"ok": True}
        criteria = payload["criteria"]
        assert isinstance(criteria, dict)
        if criteria.get("contains_text") == CANVAS_SECTION_IDENTITY:
            return {"ok": True, "sections": [{"id": "section-open-work"}]}
        return {
            "ok": True,
            "sections": [{"id": "section-open-work"}] if marker_seen else [],
        }

    changed = update_canvas_section(
        "F0CQR3R8DG8",
        "section-open-work",
        CANVAS_SECTION_IDENTITY,
        "- synthetic",
        api,
    )

    assert changed
    assert [method for method, _ in calls] == [
        "canvases.sections.lookup",
        "canvases.sections.lookup",
        "canvases.edit",
        "canvases.sections.lookup",
    ]
    edit = calls[2][1]
    assert "section_id" not in edit
    assert len(edit["changes"]) == 1


def test_canvas_update_is_idempotent_when_digest_marker_exists() -> None:
    calls: list[str] = []

    def api(method: str, payload: dict[str, object]) -> dict[str, object]:
        calls.append(method)
        criteria = payload.get("criteria")
        if (
            isinstance(criteria, dict)
            and criteria.get("contains_text") == CANVAS_SECTION_IDENTITY
        ):
            return {"ok": True, "sections": [{"id": "section-open-work"}]}
        return {"ok": True, "sections": [{"id": "section-open-work"}]}

    assert not update_canvas_section(
        "F0CQR3R8DG8",
        "section-open-work",
        CANVAS_SECTION_IDENTITY,
        "- synthetic",
        api,
    )
    assert calls == ["canvases.sections.lookup", "canvases.sections.lookup"]


def test_canvas_update_fails_closed_on_ambiguous_section() -> None:
    def api(_method: str, _payload: dict[str, object]) -> dict[str, object]:
        return {"ok": True, "sections": [{"id": "one"}, {"id": "two"}]}

    with pytest.raises(CanvasError, match="operator pin"):
        update_canvas_section(
            "F0CQR3R8DG8", "pinned", CANVAS_SECTION_IDENTITY, "- synthetic", api
        )


def test_canvas_update_rejects_partial_identity_and_foreign_digest() -> None:
    def unused_api(_method: str, _payload: dict[str, object]) -> dict[str, object]:
        raise AssertionError("partial identity must fail before Slack")

    with pytest.raises(CanvasError, match="invalid canvas target"):
        update_canvas_section(
            "F0CQR3R8DG8", "dedicated", "orchestra-open", "- synthetic", unused_api
        )

    def foreign_api(method: str, payload: dict[str, object]) -> dict[str, object]:
        criteria = payload["criteria"]
        assert isinstance(criteria, dict)
        if criteria.get("contains_text") == CANVAS_SECTION_IDENTITY:
            return {"ok": True, "sections": [{"id": "dedicated"}]}
        assert method == "canvases.sections.lookup"
        return {"ok": True, "sections": [{"id": "foreign"}]}

    with pytest.raises(CanvasError, match="outside the dedicated section"):
        update_canvas_section(
            "F0CQR3R8DG8",
            "dedicated",
            CANVAS_SECTION_IDENTITY,
            "- synthetic",
            foreign_api,
        )


def test_canvas_update_checks_final_payload_bound() -> None:
    with pytest.raises(CanvasError, match="content bound"):
        update_canvas_section(
            "F0CQR3R8DG8",
            "dedicated",
            CANVAS_SECTION_IDENTITY,
            "# Lavori aperti\n" + "x" * 1_048_576,
            lambda *_: {"ok": True},
        )


def test_canvas_update_checks_utf8_byte_bound() -> None:
    with pytest.raises(CanvasError, match="content bound"):
        update_canvas_section(
            "F0CQR3R8DG8",
            "dedicated",
            CANVAS_SECTION_IDENTITY,
            "€" * 400_000,
            lambda *_: {"ok": True},
        )


def test_canvas_update_rejects_remote_match_outside_operator_pin() -> None:
    def api(_method: str, _payload: dict[str, object]) -> dict[str, object]:
        return {"ok": True, "sections": [{"id": "lookalike-code-block"}]}

    with pytest.raises(CanvasError, match="operator pin"):
        update_canvas_section(
            "F0CQR3R8DG8",
            "intended-code-block",
            CANVAS_SECTION_IDENTITY,
            "- synthetic",
            api,
        )


def test_canvas_section_pin_is_regular_bounded_and_exact(tmp_path: Path) -> None:
    pin = tmp_path / "pin"
    pin.write_text("temp:C:exact-section\n")
    assert load_canvas_section_id(pin) == "temp:C:exact-section"

    link = tmp_path / "link"
    link.symlink_to(pin)
    with pytest.raises(CanvasError, match="unavailable"):
        load_canvas_section_id(link)


def test_audit_writer_rejects_even_scalar_corpus(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="metadata fields only"):
        append_audit(tmp_path / "audit.jsonl", {"text": "customer corpus"})


def test_cli_input_error_does_not_write_or_contact_slack(tmp_path: Path) -> None:
    module = load_script()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    config = runtime / "bad.json"
    config.write_text(json.dumps({"version": 9}))

    assert (
        module.main(
            [
                "--runtime-root",
                str(runtime),
                "--repository-config",
                str(config),
                "--publish-canvas",
            ]
        )
        == 2
    )
    assert not (runtime / "scratch/lavori-aperti.md").exists()


def test_cli_is_idempotent_and_audits_metadata_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = load_script()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    config = runtime / "repositories.json"
    config.write_text(json.dumps({"version": 1, "repositories": []}))
    monkeypatch.chdir(runtime)
    argv = [
        "--runtime-root",
        ".",
        "--repository-config",
        "repositories.json",
    ]

    assert module.main(argv) == 0
    report = runtime / "scratch/lavori-aperti.md"
    first = report.stat()
    assert module.main(argv) == 0
    second = report.stat()

    assert (first.st_ino, first.st_mtime_ns) == (second.st_ino, second.st_mtime_ns)
    events = [
        json.loads(line)
        for line in (runtime / "scratch/lavori-aperti.audit.jsonl")
        .read_text()
        .splitlines()
    ]
    assert [event["report_changed"] for event in events] == [True, False]
    assert all("text" not in event and "content" not in event for event in events)


def test_cli_audits_canvas_subprocess_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = load_script()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    config = runtime / "repositories.json"
    config.write_text(json.dumps({"version": 1, "repositories": []}))
    (runtime / "scratch").mkdir()
    (runtime / "scratch/lavori-aperti-canvas-section-id").write_text(
        "section-open-work\n"
    )

    def fail_canvas(*_args: object) -> bool:
        raise subprocess.TimeoutExpired("op read", 30)

    monkeypatch.setattr(module, "update_canvas_section", fail_canvas)
    result = module.main(
        [
            "--runtime-root",
            str(runtime),
            "--repository-config",
            str(config),
            "--publish-canvas",
        ]
    )

    assert result == 1
    event = json.loads(
        (runtime / "scratch/lavori-aperti.audit.jsonl").read_text().splitlines()[-1]
    )
    assert event["status"] == "canvas_error"
    assert event["canvas_changed"] is False
    assert event["repositories"] == 0


def test_sentinella_adapter_is_inactive_and_uses_the_existing_scheduler(
    tmp_path: Path,
) -> None:
    fixture = tmp_path / "runtime"
    fixture.mkdir()
    (fixture / "ruoli.yaml").write_text((FIXTURES / "ruoli.yaml").read_text())

    subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=fixture, check=True)
    subprocess.run(["git", "apply", str(PATCH)], cwd=fixture, check=True)
    configured = (fixture / "ruoli.yaml").read_text()

    assert 'quando: "*/30 * * * *"' in configured
    assert "bin/lavori_aperti.py" in configured
    assert "--publish-canvas" in configured
    assert "F0CQR3R8DG8" in configured
    assert not list((ROOT / "deploy").rglob("*lavori-aperti*.timer"))
    assert not list((ROOT / "deploy").rglob("*lavori-aperti*.service"))
