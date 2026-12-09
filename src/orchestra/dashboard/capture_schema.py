"""Closed M3 diagnostic wire records; no user-defined schema or source readers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    kind: str
    required: bool = False
    nullable: bool = False
    limit: int = 16384
    choices: tuple[str, ...] = ()
    element: str = ""


def text_fields(names: str, kind: str = "T") -> dict[str, Field]:
    return {name: Field(kind) for name in names.split()}


def array(element: str, limit: int, *, required: bool = False) -> Field:
    return Field("array", required=required, limit=limit, element=element)


def enum(*choices: str, required: bool = False, nullable: bool = False) -> Field:
    return Field("enum", required=required, nullable=nullable, choices=choices)


TEXT_KEYS = "problem solution needs title kind repo title_it"
ROLES = (
    "workitems",
    "assembly",
    "active_identity",
    "active_dedupe",
    "canonical_identity",
    "canonical_history",
    "canonical_curation",
    "capture",
    "fields",
    "pages",
    "repos",
    "status",
    "health",
    "actions",
    "releases",
    "quality",
    "provenance",
    "sources",
    "probe_adapter",
    "exporter",
)
SEAMS = (
    "collapse",
    "finish",
    "pages_gates",
    "health",
    "releases",
    "actions_taken",
    "publish",
    "consumer_routes",
)
PROVENANCE_ERRORS = (
    "invalid_task_metadata_json",
    "task_metadata_schema",
    "invalid_work_provenance",
    "duplicate_task_metadata",
    "task_metadata_limit",
    "task_metadata_depth",
    "misplaced_task_metadata",
    "unclosed_task_metadata",
)
DENIED = frozenset(
    {
        "report",
        "final",
        "last",
        "transcript",
        "jsonl",
        "rawsession",
        "session_id",
        "header",
        "headers",
        "auth_http_headers",
        "auth",
        "authorization",
        "env",
        "environment",
        "token",
        "cookie",
        "stdout",
        "stderr",
        "password",
        "secret",
    }
)
UNSUPPORTED = frozenset(
    {
        "review",
        "reviews",
        "outcomes",
        "decisions",
        "queue",
        "triage",
        "proposals",
        "answers",
        "ask_overrides",
        "step_overrides",
        "step_checks",
        "ledger",
        "spawns",
        "html",
        "health",
        "release",
        "stage",
        "taken",
        "evidence",
        "child",
    }
)
SCHEMAS: dict[str, dict[str, Field]] = {
    "SourceStamp": {"role": enum(*ROLES, required=True), "sha256": Field("H", True)},
    "Input": {
        "raw_items": array("RawItem", 5000, required=True),
        "now": Field("F", True),
        "notes": array("NoteEntry", 20000),
        "tasks": array("Task", 20000),
        "historical_bindings": array("SourceOwner", 20000),
    },
    "RawItem": {
        "id": Field("ID", True),
        "repo": Field("T", True, limit=200),
        "slugs": array("ID", 200, required=True),
        "source": array("SourceKind", 20, required=True),
        "aliases": array("ID", 500),
        **text_fields(
            "kind title goal branch status updated problem solution needs approval"
        ),
        "issue": Field("Issue", nullable=True),
        "pr": Field("PR", nullable=True),
        "prs": array("PR", 200),
        "labels": array("S", 100),
        "pages": Field("Pages"),
        "children": array("Child", 200),
        "ask": array("Ask", 100),
        "steps": array("Step", 200),
        "pin": Field("B"),
        "hide": Field("B"),
        "priority": enum("P0", "P1", "P2", "P3"),
    },
    "Issue": {
        "number": Field("positive", True),
        "url": Field("U", True),
        **text_fields("host repo", "S"),
    },
    "PR": {
        "number": Field("positive", True),
        "url": Field("U", True),
        "state": enum("OPEN", "MERGED", "CLOSED", "open", "merged", "closed"),
        **text_fields("title closed branch"),
        "head_sha": Field("SHA"),
        **text_fields("host repo", "S"),
    },
    "Pages": {
        name: array("U", 200, required=True)
        for name in ("pre", "post", "mockup", "display")
    },
    "Child": {
        "slug": Field("ID", True),
        **text_fields("tool model", "S"),
        "running": Field("B"),
        **{k: Field("F", nullable=True) for k in ("duration", "idle", "cost")},
        "exit": Field("T", nullable=True, limit=16),
        **{k: Field("T", limit=40) for k in ("start", "end")},
        "outcome": Field("T"),
        "repo_refs": array("Repo", 100),
        "card": Field("Card", nullable=True),
    },
    "Card": {
        **text_fields(TEXT_KEYS),
        "repos": array("Repo", 100),
        "pages": Field("Pages"),
        "preview": Field("U"),
        "ask": array("Ask", 100),
        "steps": array("Step", 200),
        "work_provenance": Field("Declaration"),
    },
    "Ask": {
        "id": Field("T", True, limit=200),
        "question": Field("T", True),
        **text_fields("rec kind"),
        "link": Field("link"),
        "_item": Field("ID"),
        **{k: Field("B") for k in ("_answered", "answered", "multi")},
        "options": array("Option", 24),
        "questions": array("Question", 100),
    },
    "Option": {
        "value": Field("option", True),
        "label": Field("T", True, limit=1000),
        "recommended": Field("B"),
    },
    "Question": {"id": Field("T", limit=1000), "text": Field("T", limit=1000)},
    "Step": {
        "id": Field("step", True),
        "text": Field("T", True, limit=500),
        "cmd": Field("T", limit=1000),
        "link": Field("link"),
        "checked": Field("B"),
    },
    "Declaration": {
        "kind": enum("primary_integration", "local_artifact_review", required=True),
        "relation": enum("primary", "dependency", required=True),
        "subject": Field("Subject", True),
    },
    "Subject": {
        "repo": Field("Repo", True),
        "pr": Field("QualifiedPR"),
        "artifact": Field("T", limit=500),
    },
    "QualifiedPR": {
        "host": enum("github.com", "git.adlimen.dev", required=True),
        "repo": Field("fullname", True),
        "number": Field("positive", True),
        "url": Field("U", True),
    },
    "NoteEntry": {"owner_id": Field("ID", True), "note": Field("Note", True)},
    "Note": {
        **text_fields(TEXT_KEYS),
        "edited_fields": array("TextKey", 7),
        **{
            k: Field("B")
            for k in ("pin", "hide", "ui", "mockup_approved", "pages_exact")
        },
        **text_fields("status blocked dropped"),
        "priority": enum("P0", "P1", "P2", "P3"),
        "order": Field("order"),
        "repos": array("Repo", 100),
        "pages": Field("Pages"),
        "preview": Field("U"),
        "ask": array("Ask", 100),
        "steps": array("Step", 200),
        "steps_checked": array("Check", 200),
        "step_aliases": array("StepRoute", 500),
        "merged_into": Field("ID"),
        "detach_prs": array("positive", 200),
        "work_provenance": Field("Declaration"),
    },
    "Check": {"step_id": Field("step", True), "checked": Field("B", True)},
    "StepRoute": {
        "source_owner": Field("ID", True),
        "source_step": Field("step", True),
        "target_step": Field("step", True),
    },
    "Task": {
        "slug": Field("ID", True),
        "goal": Field("T"),
        "task_heading": Field("T"),
        "mtime": Field("F"),
        "work_provenance": Field("Declaration"),
        "provenance_errors": array("ParserError", 20),
    },
    "SourceOwner": {
        "kind": enum("task", "pr", required=True),
        "key": Field("T", True),
        "owner": Field("owner", True),
    },
    "Commit": {"oid": Field("SHA", True)},
    "ClosingIssue": {
        "number": Field("positive", True),
        "url": Field("U", True),
        "repository": Field("Repo", True),
    },
    "PRMeta": {
        "number": Field("positive", True),
        "state": enum("OPEN", "MERGED", "CLOSED"),
        "headRefName": Field("T", limit=200),
        "headRefOid": Field("SHA"),
        "mergeCommit": Field("Commit", nullable=True),
        "mergeable": enum("MERGEABLE", "CONFLICTING", "UNKNOWN"),
        "reviewDecision": enum(
            "APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED", nullable=True
        ),
        "closingIssuesReferences": array("ClosingIssue", 100),
    },
    "Probe": {
        "method": enum(
            "pr_meta",
            "main_contains",
            "tag_contains",
            "is_ancestor",
            "deploy_shas",
            "atrium_version",
            "preview_live",
            "release_membership",
            required=True,
        ),
        "args": Field("probe_args", True),
        "result": Field("probe_result", True, nullable=True),
        "observed_at": Field("TS", True),
        "freshness": enum("fresh", "stale", "unknown", required=True),
        "origin": enum(
            "provider_result", "existing_memo", "existing_cache", required=True
        ),
        "source_role": enum(*ROLES, required=True),
    },
    "Gap": {
        "code": enum(
            "missing_input",
            "nonexportable",
            "overflow",
            "conflict",
            "outside_increment",
            "not_replayed",
            required=True,
        ),
        "seam": enum(*SEAMS, required=True),
        "fieldpath": Field("fieldpath", True),
        "count": Field("positive", True),
    },
    "Coverage": {
        "mode": enum("PARTIAL_DIAGNOSTIC", required=True),
        "full_replay_ready": Field("false", True),
        "baseline_reproduced": enum("NOT_RUN", required=True),
        "gaps": array("Gap", 20000, required=True),
    },
    "Binding": {
        "final_generated": Field("TS", True),
        **{
            k: Field("H", True)
            for k in (
                "final_board_digest",
                "input_digest",
                "source_hashes_digest",
                "expected_digest",
            )
        },
    },
    "DetailStamp": {
        "id": Field("ID", True),
        "file": Field("S", True),
        "generated": Field("TS", True),
        "board_digest": Field("H", True),
        "byte_count": Field("bytes", True),
        "sha256": Field("H", True),
    },
    "ArtifactStamp": {
        "file": enum(
            "work-items.json",
            "work-items-archive.json",
            "work-items-quality.json",
            required=True,
        ),
        "generated": Field("TS", True),
        "byte_count": Field("bytes", True),
        "sha256": Field("H", True),
    },
    "Expected": {
        "invariant_schema": enum("orchestra-invariants/1", required=True),
        **{k: Field("ArtifactStamp") for k in ("board", "archive", "quality")},
        "details": array("DetailStamp", 5000),
        "invariants": array("InvariantRow", 5000, required=True),
        "source_owners": array("SourceOwner", 20000),
    },
    "InvariantRow": {
        "id": Field("ID", True),
        "aliases": array("ID", 500, required=True),
        "slugs": array("ID", 500, required=True),
        "ask": array("Ask", 100, required=True),
        "steps": array("Step", 200, required=True),
        "step_routes": array("StepRoute", 500),
        **{
            k: Field("T", nullable=True)
            for k in ("repo", "title", "needs", "status", "approval")
        },
        **{
            k: Field("B", nullable=True)
            for k in ("pin", "hide", "your_call", "running")
        },
        "priority": enum("P0", "P1", "P2", "P3", nullable=True),
    },
    "Capsule": {
        "schema": enum("orchestra-capture/1", required=True),
        "nonce": Field("nonce", True),
        "source_hashes": array("SourceStamp", 32, required=True),
        "input": Field("Input", True),
        "probes": array("Probe", 20000, required=True),
        "coverage": Field("Coverage", True),
        "binding": Field("Binding", True),
        "expected": Field("Expected", True),
        "capsule_digest": Field("H", True),
    },
}
PROBE_ARGS: dict[str, dict[str, Field]] = {
    "pr_meta": {"repo": Field("Repo", True)},
    "main_contains": {"repo": Field("Repo", True), "commit": Field("SHA", True)},
    "tag_contains": {
        "repo": Field("Repo", True),
        "commit": Field("SHA", True),
        "pattern": enum("ratio_release", "himalaia_release", required=True),
    },
    "is_ancestor": {
        "repo": Field("Repo", True),
        "commit": Field("SHA", True),
        "target": Field("SHA", True),
    },
    "deploy_shas": {"repo": Field("Repo", True)},
    "atrium_version": {},
    "preview_live": {"url": Field("U", True)},
    "release_membership": {
        "repo": Field("Repo", True),
        "commit": Field("SHA", True),
        "target": Field("SHA", True),
    },
}
PROBE_RESULTS = {
    "pr_meta": array("PRMeta", 5000),
    "main_contains": Field("B", nullable=True),
    "tag_contains": Field("B", nullable=True),
    "is_ancestor": Field("B", nullable=True),
    "deploy_shas": Field("array", nullable=True, limit=200, element="SHA"),
    "atrium_version": Field("SHA", nullable=True),
    "preview_live": Field("B"),
    "release_membership": Field("B", nullable=True),
}

SCHEMAS["RequestNonce"] = {"nonce": Field("nonce", True)}
SCHEMAS["PublishObservation"] = {
    "generated": Field("TS", True),
    "board_digest": Field("H", True),
    "invariants": array("InvariantRow", 5000, required=True),
    "stamp": Field("ArtifactStamp"),
}
