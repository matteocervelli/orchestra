from typing import Any

import pytest


class Guarded(dict[str, Any]):
    def __getitem__(self, key: str) -> Any:
        if key in {
            "report",
            "transcript",
            "auth",
            "header",
            "env",
            "evidence",
            "child",
        }:
            raise AssertionError("private value accessed")
        return super().__getitem__(key)

    def __deepcopy__(self, memo: Any) -> Any:
        raise AssertionError("input graph copied")


def source_shape() -> Guarded:
    return Guarded(
        id="task-a",
        repo="nexus",
        kind="",
        title="",
        issue=None,
        pr=None,
        branch="",
        status="",
        problem="",
        solution="",
        needs="",
        pages={"pre": [], "post": [], "mockup": [], "display": []},
        review=None,
        evidence=object(),
        child=object(),
        children=[
            Guarded(
                slug="child-a",
                tool="codex",
                model="synthetic",
                running=False,
                duration=1,
                idle=0,
                exit="0",
                cost=0,
                start="",
                end="",
                outcome="",
                report=object(),
                card=None,
                repo_refs=[],
            )
        ],
        slugs=["task-a"],
        labels=[],
        updated="",
        source=["task"],
    )


def test_source_shape_projects_without_reading_private_values_or_copying_graph() -> (
    None
):
    from orchestra.dashboard.capture_projection import project_record

    gaps: list[dict[str, Any]] = []
    raw = source_shape()
    projected = project_record("RawItem", raw, gaps=gaps)
    assert projected["problem"] == projected["solution"] == projected["needs"] == ""
    assert projected["children"][0]["card"] is None
    assert "evidence" not in projected and "child" not in projected
    assert "report" not in projected["children"][0]
    assert len(gaps) >= 3
    assert set(gaps[0]) == {"code", "seam", "fieldpath", "count"}
    assert raw["children"][0]["card"] is None


def test_unknown_field_invalid_without_reading_value_or_leaking_key() -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    raw = source_shape()
    raw["private-arbitrary-key"] = object()
    with pytest.raises(ProjectionError) as caught:
        project_record("RawItem", raw)
    assert caught.value.code == "unknown_field"
    assert "private-arbitrary-key" not in str(caught.value)


def test_default_off_does_not_access_request_inputs_or_clock() -> None:
    from orchestra.dashboard.capture import prepare_capture, seal_capture

    assert prepare_capture(object(), object()) is None
    assert (
        seal_capture(None, public=object(), archive=object(), quality=object()) is None
    )


def test_expected_and_probe_nested_private_sentinels_are_not_read() -> None:
    from orchestra.dashboard.capture_projection import project_record

    gaps: list[dict[str, Any]] = []
    row = Guarded(
        id="a",
        aliases=[],
        slugs=[],
        ask=[
            Guarded(
                id="q",
                question="Approval?",
                auth=object(),
                options=[],
            )
        ],
        steps=[],
        env=object(),
    )
    expected = Guarded(
        invariant_schema="orchestra-invariants/1", invariants=[row], transcript=object()
    )
    result = project_record("Expected", expected, gaps=gaps)
    assert "auth" not in result["invariants"][0]["ask"][0]
    probe = {
        "method": "preview_live",
        "args": Guarded(url="https://example.test/", header=object()),
        "result": True,
        "observed_at": "2026-10-27T00:00:00Z",
        "freshness": "fresh",
        "origin": "existing_memo",
        "source_role": "probe_adapter",
    }
    project_record("Probe", probe, gaps=gaps)
    assert any(g["code"] == "nonexportable" for g in gaps)


def test_mapping_keys_do_not_execute_user_hash_or_equality() -> None:
    from collections.abc import Iterator, Mapping

    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    class Key(str):
        def __hash__(self) -> int:
            raise AssertionError("private hash canary")

    class Input(Mapping[Any, Any]):
        def __iter__(self) -> Iterator[Any]:
            return iter([Key("id")])

        def __len__(self) -> int:
            return 1

        def __getitem__(self, key: Any) -> Any:
            raise AssertionError("private getter canary")

    with pytest.raises(ProjectionError) as caught:
        project_record("Ask", Input())
    assert caught.value.code == "unknown_field"


def source_stamps() -> list[dict[str, str]]:
    return [
        {"role": role, "sha256": "b" * 64}
        for role in (
            "workitems",
            "assembly",
            "active_identity",
            "active_dedupe",
            "capture",
            "quality",
        )
    ]


def test_historical_binding_conflict_does_not_create_pending(tmp_path: Any) -> None:
    from orchestra.dashboard.capture import prepare_capture
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest

    bindings = [
        {"kind": "task", "key": "a", "owner": owner} for owner in ("old-a", "old-b")
    ]
    with pytest.raises(ProjectionError) as caught:
        prepare_capture(
            [source_shape()],
            {"historical_bindings": bindings},
            request=CaptureRequest(tmp_path, "a" * 32),
            source_hashes=source_stamps(),
            clock=1,
        )
    assert caught.value.code == "conflict"
    assert list(tmp_path.iterdir()) == []


def test_mapping_getter_exception_is_sanitized() -> None:
    from collections.abc import Iterator, Mapping

    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    class Malicious(Mapping[str, Any]):
        def __iter__(self) -> Iterator[str]:
            return iter(["id", "question"])

        def __len__(self) -> int:
            return 2

        def __getitem__(self, key: str) -> Any:
            raise RuntimeError("PRIVATE-CANARY")

    with pytest.raises(ProjectionError) as caught:
        project_record("Ask", Malicious())
    assert "PRIVATE-CANARY" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_canonical_dormant_handle_seals_final_binding_and_contains_capture_error(
    tmp_path: Any,
) -> None:
    from orchestra.dashboard.capture import CaptureHooks
    from orchestra.dashboard.capture_store import CaptureRequest, load_capture

    hook = CaptureHooks(CaptureRequest(tmp_path, "a" * 32), source_stamps())
    raw = source_shape()
    hook.before_collapse({"task-a": raw}, 1)
    raw["problem"] = "changed after boundary"
    raw["children"].clear()
    final = {
        "id": "task-a",
        "aliases": ["task-a"],
        "slugs": ["task-a"],
        "ask": [],
        "steps": [],
        "status": "Doing",
        "stage": object(),
    }
    hook.after_publish([final], "2026-10-27T23:59:59.000001Z", "d" * 64)
    assert hook.outcome and hook.outcome.state == "COMMITTED"
    payload = load_capture(
        tmp_path, expected_nonce="a" * 32, committed=hook.outcome.receipt
    )
    assert payload["input"]["raw_items"][0]["problem"] == ""
    assert len(payload["input"]["raw_items"][0]["children"]) == 1
    assert payload["binding"]["final_board_digest"] == "d" * 64
    assert payload["binding"]["final_generated"] == "2026-10-27T23:59:59.000001Z"
    hook.after_publish(object(), object(), object())
    assert len(list((tmp_path / ".pending").glob("*.tmp"))) == 1


def test_hook_unknown_input_stops_capture_without_stopping_normal_caller(
    tmp_path: Any,
) -> None:
    from orchestra.dashboard.capture import CaptureHooks
    from orchestra.dashboard.capture_store import CaptureRequest

    hook = CaptureHooks(CaptureRequest(tmp_path, "a" * 32), source_stamps())
    hook.before_collapse({"a": {"genuine-unknown": object()}}, 1)
    assert hook.outcome.state == "NOT_COMMITTED"
    hook.after_publish(object(), object(), object())
    assert list(tmp_path.iterdir()) == []


def test_probe_observations_remain_ordered_and_conflicts_fail_closed(
    tmp_path: Any,
) -> None:
    from orchestra.dashboard.capture import prepare_capture, record_probe
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest

    pending = prepare_capture(
        [source_shape()],
        {},
        request=CaptureRequest(tmp_path, "a" * 32),
        source_hashes=source_stamps(),
        clock=1,
    )
    row = {
        "method": "preview_live",
        "args": {"url": "https://example.test/"},
        "result": True,
        "observed_at": "2026-10-27T00:00:00Z",
        "freshness": "fresh",
        "origin": "existing_memo",
        "source_role": "capture",
    }
    record_probe(pending, row)
    record_probe(pending, row)
    assert len(pending.probes) == 2
    with pytest.raises(ProjectionError):
        record_probe(pending, {**row, "result": False})
    assert [p["result"] for p in pending.probes] == [True, True]


def test_streaming_byte_overflow_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    import orchestra.dashboard.capture as capture
    from orchestra.dashboard.capture_projection import ProjectionError

    monkeypatch.setattr(capture, "MAX_BYTES", 16)
    with pytest.raises(ProjectionError) as caught:
        capture.canonical_bytes({"approved": "x" * 20})
    assert caught.value.code == "overflow"


def test_source_hash_limit_reports_overflow(tmp_path: Any) -> None:
    from orchestra.dashboard.capture import prepare_capture
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest

    sources = source_stamps() + [source_stamps()[0]] * 33
    with pytest.raises(ProjectionError) as caught:
        prepare_capture(
            [source_shape()],
            {},
            request=CaptureRequest(tmp_path, "a" * 32),
            source_hashes=sources,
            clock=1,
        )
    assert caught.value.code == "overflow"


@pytest.mark.parametrize("failure", ["getter", "iterator", "source_iterator"])
def test_prepare_entrypoint_sanitizes_input_and_source_access(
    tmp_path: Any, failure: str
) -> None:
    from collections.abc import Iterator, Mapping

    from orchestra.dashboard.capture import prepare_capture
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest

    class Inputs(Mapping[str, Any]):
        def __iter__(self) -> Iterator[str]:
            if failure == "iterator":
                raise RuntimeError("SYNTHETIC_PRIVATE_CANARY")
            return iter(["notes"])

        def __len__(self) -> int:
            return 1

        def __getitem__(self, key: str) -> Any:
            raise RuntimeError("SYNTHETIC_PRIVATE_CANARY")

    class Sources(list[Any]):
        def __iter__(self) -> Iterator[Any]:
            raise RuntimeError("SYNTHETIC_PRIVATE_CANARY")

    inputs = {} if failure == "source_iterator" else Inputs()
    sources = (
        Sources(source_stamps()) if failure == "source_iterator" else source_stamps()
    )
    with pytest.raises(ProjectionError) as caught:
        prepare_capture(
            {},
            inputs,
            request=CaptureRequest(tmp_path, "a" * 32),
            source_hashes=sources,
            clock=1,
        )
    assert caught.value.code == "source_access"
    assert "SYNTHETIC_PRIVATE_CANARY" not in str(caught.value)
    assert caught.value.__suppress_context__
    assert list(tmp_path.iterdir()) == []


def test_seal_is_one_shot_final_stamp_bound_and_never_claims_complete(
    tmp_path: Any,
) -> None:
    from orchestra.dashboard.capture import (
        prepare_capture,
        seal_capture,
        validate_capsule,
    )
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest, load_capture

    generated = "2026-10-27T23:59:59.123456Z"
    pending = prepare_capture(
        [],
        {},
        request=CaptureRequest(tmp_path, "a" * 32),
        source_hashes=source_stamps(),
        clock=1,
    )
    stamp = {
        "id": "old",
        "file": "old.json",
        "generated": generated,
        "board_digest": "d" * 64,
        "byte_count": 1,
        "sha256": "e" * 64,
    }

    def artifact(name: str) -> dict[str, Any]:
        return {
            "file": name,
            "generated": generated,
            "byte_count": 1,
            "sha256": "e" * 64,
        }

    outcome = seal_capture(
        pending,
        public={
            "generated": generated,
            "board_digest": "d" * 64,
            "invariants": [],
            "stamp": artifact("work-items.json"),
        },
        archive=artifact("work-items-archive.json"),
        quality=artifact("work-items-quality.json"),
        detail_manifest=[stamp],
        emitted_at=generated,
    )
    loaded = load_capture(tmp_path, expected_nonce="a" * 32, committed=outcome.receipt)
    assert loaded["expected"]["details"] == [stamp]
    with pytest.raises(ProjectionError):
        seal_capture(pending)
    loaded["coverage"]["full_replay_ready"] = True
    with pytest.raises(ProjectionError):
        validate_capsule(loaded)


def test_missing_changed_and_duplicate_stamps_fail_before_file_commit(
    tmp_path: Any,
) -> None:
    from orchestra.dashboard.capture import prepare_capture, seal_capture
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest

    generated = "2026-10-27T00:00:00Z"
    public = {"generated": generated, "board_digest": "d" * 64, "invariants": []}
    for number, details in enumerate(
        [
            [
                {
                    "id": "a",
                    "file": "wrong.json",
                    "generated": generated,
                    "board_digest": "d" * 64,
                    "byte_count": 1,
                    "sha256": "e" * 64,
                }
            ],
            [
                {
                    "id": "a",
                    "file": "a.json",
                    "generated": generated,
                    "board_digest": "c" * 64,
                    "byte_count": 1,
                    "sha256": "e" * 64,
                }
            ],
        ]
    ):
        pending = prepare_capture(
            [],
            {},
            request=CaptureRequest(tmp_path, f"{number:032x}"),
            source_hashes=source_stamps(),
            clock=1,
        )
        with pytest.raises(ProjectionError):
            seal_capture(
                pending, public=public, detail_manifest=details, emitted_at=generated
            )
    assert list(tmp_path.iterdir()) == []


def test_unexportable_probe_never_reads_result_or_claims_facts(tmp_path: Any) -> None:
    from orchestra.dashboard.capture import prepare_capture, record_probe
    from orchestra.dashboard.capture_store import CaptureRequest

    class PrivateProbe(dict[str, Any]):
        def __getitem__(self, key: str) -> Any:
            if key != "method":
                raise AssertionError("private result access")
            return super().__getitem__(key)

    pending = prepare_capture(
        [],
        {},
        request=CaptureRequest(tmp_path, "a" * 32),
        source_hashes=source_stamps(),
        clock=1,
    )
    record_probe(pending, PrivateProbe(method="release_facts", result=object()))
    assert pending.probes == []
    assert pending.gaps[-1]["code"] == "nonexportable"


def test_probe_requires_a_registered_source_hash(tmp_path: Any) -> None:
    from orchestra.dashboard.capture import prepare_capture, record_probe
    from orchestra.dashboard.capture_projection import ProjectionError
    from orchestra.dashboard.capture_store import CaptureRequest

    pending = prepare_capture(
        [],
        {},
        request=CaptureRequest(tmp_path, "a" * 32),
        source_hashes=source_stamps(),
        clock=1,
    )
    row = {
        "method": "preview_live",
        "args": {"url": "https://example.test/"},
        "result": True,
        "observed_at": "2026-10-27T00:00:00Z",
        "freshness": "fresh",
        "origin": "existing_memo",
        "source_role": "probe_adapter",
    }
    with pytest.raises(ProjectionError):
        record_probe(pending, row)
    assert pending.probes == []
