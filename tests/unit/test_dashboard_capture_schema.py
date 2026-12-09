import pytest


@pytest.mark.parametrize(
    "raw", [{}, {"id": True, "question": "q"}, {"id": "q", "question": None}]
)
def test_required_and_exact_type_fail_closed(raw: object) -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    with pytest.raises(ProjectionError):
        project_record("Ask", raw)


def test_task_heading_distinct_from_auth_header() -> None:
    from orchestra.dashboard.capture_projection import project_record

    gaps = []
    result = project_record(
        "Task",
        {"slug": "task", "task_heading": "# Goal", "header": object()},
        gaps=gaps,
    )
    assert result["task_heading"] == "# Goal" and "header" not in result
    assert gaps[0]["code"] == "nonexportable"


def test_bounds_do_not_truncate_or_coerce_boolean_to_number() -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    for value in (
        {"id": "q", "question": "x" * 16385},
        {"number": True, "url": "https://github.com/matteocervelli/nexus/pull/1"},
    ):
        with pytest.raises(ProjectionError):
            project_record("Ask" if "id" in value else "PR", value)


@pytest.mark.parametrize(
    ("method", "args", "result"),
    [
        (
            "pr_meta",
            {"repo": "nexus"},
            [{"number": 207, "state": "MERGED", "mergeCommit": {"oid": "a" * 40}}],
        ),
        ("main_contains", {"repo": "nexus", "commit": "a" * 40}, None),
        (
            "tag_contains",
            {"repo": "ratio", "commit": "a" * 40, "pattern": "ratio_release"},
            False,
        ),
        (
            "is_ancestor",
            {"repo": "nexus", "commit": "a" * 40, "target": "b" * 40},
            True,
        ),
        ("deploy_shas", {"repo": "nexus"}, ["a" * 40]),
        ("atrium_version", {}, None),
        ("preview_live", {"url": "https://example.test/"}, True),
        (
            "release_membership",
            {"repo": "nexus", "commit": "a" * 40, "target": "b" * 40},
            None,
        ),
    ],
)
def test_closed_probe_methods_preserve_actual_unknown_results(
    method: str, args: object, result: object
) -> None:
    from orchestra.dashboard.capture_projection import project_record

    row = {
        "method": method,
        "args": args,
        "result": result,
        "observed_at": "2026-10-27T00:00:00Z",
        "freshness": "unknown",
        "origin": "existing_memo",
        "source_role": "capture",
    }
    projected = project_record("Probe", row)
    assert projected["result"] == result and projected["args"] == args
    assert projected["freshness"] == "unknown"


def test_qualified_primary_and_artifact_declarations_keep_distinct_roles() -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    pr = {
        "host": "github.com",
        "repo": "matteocervelli/nexus",
        "number": 207,
        "url": "https://github.com/matteocervelli/nexus/pull/207",
    }
    primary = {
        "kind": "primary_integration",
        "relation": "primary",
        "subject": {"repo": "nexus", "pr": pr},
    }
    assert project_record("Declaration", primary) == primary
    local = {
        "kind": "local_artifact_review",
        "relation": "primary",
        "subject": {"repo": "nexus", "artifact": "review://candidate/a"},
    }
    assert project_record("Declaration", local) == local
    with pytest.raises(ProjectionError):
        project_record(
            "Declaration", {**primary, "subject": {"repo": "ratio", "pr": pr}}
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/foreign/nexus/pull/207",
        "http://github.com/matteocervelli/nexus/pull/207",
        "https://github.com/matteocervelli/nexus/pull/208",
        "https://[broken",
        "https://user:private@example.test/a",
        "https://example.test/a?access_token=synthetic",
    ],
)
def test_primary_url_owner_number_and_private_url_fail_closed(url: str) -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    with pytest.raises(ProjectionError):
        project_record("PR", {"number": 207, "url": url})


def test_closing_issue_repository_must_match_url() -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    with pytest.raises(ProjectionError):
        project_record(
            "ClosingIssue",
            {
                "number": 207,
                "url": "https://github.com/matteocervelli/nexus/issues/207",
                "repository": "ratio",
            },
        )


@pytest.mark.parametrize("url", ["//host/path", "https://example.test/a?session=x"])
def test_links_reject_network_paths_and_sensitive_queries(url: str) -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    with pytest.raises(ProjectionError):
        project_record("Ask", {"id": "q", "question": "Q", "link": url})


def test_container_limits_report_overflow() -> None:
    import orchestra.dashboard.capture_projection as projection

    with pytest.raises(projection.ProjectionError) as items:
        projection.project_items({str(i): {} for i in range(5001)}, [])
    assert items.value.code == "overflow"
    with pytest.raises(projection.ProjectionError) as invariants:
        projection.project_invariants([{}] * 5001, [])
    assert invariants.value.code == "overflow"


def test_global_projection_budget_stops_without_truncating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import orchestra.dashboard.capture_projection as projection

    monkeypatch.setattr(projection, "MAX_BYTES", 128)
    with pytest.raises(projection.ProjectionError) as caught:
        projection.project_record("Ask", {"id": "q", "question": "x" * 200})
    assert caught.value.code == "overflow"
    with pytest.raises(projection.ProjectionError):
        projection.project_record("Card", {"steps": [{"id": "s", "text": "t"}] * 201})


def test_typed_leaf_null_false_order_options_and_invalid_values() -> None:
    from orchestra.dashboard.capture_projection import ProjectionError, project_record

    ask = {
        "id": "q",
        "question": "Which?",
        "_item": "old",
        "answered": False,
        "multi": True,
        "options": [{"value": "a", "label": "A", "recommended": False}],
        "questions": [{"id": "child-q", "text": "Question"}],
    }
    assert project_record("Ask", ask) == ask
    assert (
        project_record(
            "Note",
            {"order": -9999, "steps_checked": [{"step_id": "s", "checked": False}]},
        )["order"]
        == -9999
    )
    for name, value in [
        ("Option", {"value": "other", "label": "Other"}),
        ("Question", {}),
        ("Child", {"slug": "a", "cost": float("nan")}),
        ("Child", {"slug": "a", "cost": -1}),
        ("Task", {"slug": "task", "goal": "/home/private/file"}),
        ("Note", {"order": 10000}),
    ]:
        with pytest.raises(ProjectionError):
            project_record(name, value)
