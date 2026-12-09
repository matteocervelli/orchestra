# Project control — existing-source adapters

## Authority and dependency

Continuation of the user-approved construction plan: complete missing adapters AFTER the first real pilot command, without another control service. Work in the same dedicated feature worktree. The first implementation must be stable and root-confirmed before this phase starts. No runtime/config edits by the lane, no commit/PR/push, scheduler activation, cleanup or source-system changes.

## Requirements

REQ-01: extend Config with optional sources.<dimension> tables for previews/cleanup/security/deps/performance. A source has path, format, max_age_seconds (default86400; performance129600), project_key (optional). Formats explicitly supported: preview_registry, health_markdown, cleanup_json, postgres_aggregate. Paths are explicit trusted external report files; never discover .env, credentials or login records. Config remains one TOML per project.
REQ-02: safe bounded loading, regular files only, max2MiB; no raw report/body/error fields rendered or copied into facts. Preserve source path/reference, actual evidence timestamp, check time, freshness state and coverage. Future timestamp >5min, missing time, corrupt schema, project mismatch, read failure => not_verified. Stale source => not_verified with source_timestamp/age and next step, never a stale PASS. Missing optional source => not_configured. Use injected time and temporary synthetic fixtures in tests.
REQ-03: preview_registry matches existing public mirror {generated,previews:{id:{repo,state,...}}}. Filter repo by project_key (pilot app-ratio), allowlist state and owner/expires_at/limits metadata; never read per-preview credential files, login fields or raw errors. Report selected count, per-state totals, missing owner/scadenza/limits. Missing owners are attention, not automatic closure. Unknown states or malformed selected entry do not count as good. No container lifecycle commands.
REQ-04: health_markdown recognizes the explicitly documented legacy report header '# Health full PROJECT (REPO), YYYY-MM-DD' and source labels, plus machine-backed future JSON only if explicitly supported. For security/deps, get the named section and conservative PASS/WARN/FAIL gate. A section can never override document-wide limits ('not executed', 'non verificato', 'non integralmente', etc.). Per-check PASS of Segreti is not full security audit. Return partial coverage/not_verified when the report says partial or the intended dimension cannot be unambiguously inferred. Never echo document prose. Current pilot report from12Nov is stale, so do not extract obsolete counts as current.
REQ-05: cleanup_json only certifies a project-wide report with matching repository identity, explicit report-only mode, timestamp, coverage and candidate totals. A lane-local {status,mode,reason} receipt is NOT a project inventory; not_verified. Markdown inventory may be linked as context but not parsed into fresh machine facts. No generation/execution of removal commands.
REQ-06: postgres_aggregate supports existing {captured_at,results:[{host,database,exit,stdout,stderr}]} as an aggregate evidence source only; select configured project database identifiers without printing names/SQL/raw strings. Current stale capture20Nov must report stale without copying rows. An exit0 without a validated typed metrics schema means source exists but coverage unverified. Do not infer performance from health. No SQL/network/load testing.
REQ-07: observations for all11 dimensions persist in one report; five previously unconnected dimensions use these adapters when configured. Summary stays <=12 lines and surfaces stale/missing evidence without flooding details. Detail exposes source freshness and actual gap. No source errors swallowed as PASS; partial exit remains explicit.
REQ-08: support manual baseline points without inventing completion. Extend points kind=manual, number omitted; retain original_source/title/owner and return current delivery not_verified with next step. The orchestrator can enumerate all51 old points in the one config without51 network requests; GitHub points remain batched. Human decisions are not inferred from issue open/closed. Optional requested_action is not needed in this phase; never invent asks.
REQ-09: focused test coverage: fresh and stale each format; missing/invalid/future timestamp; wrong project; ignored sensitive fields; preview missing ownership; lane-only cleanup receipt; source immutability; unknown schema; JSON CLI includes all dimensions. Rerun first-slice tests and quality on touched modules. Real smoke on externally supplied config after root extends it, not before.

## File Manifest

Allowed concrete paths:
- `src/orchestra/project_control/models.py`
- `src/orchestra/project_control/config.py`
- `src/orchestra/project_control/collect.py`
- `src/orchestra/project_control/render.py`
- `src/orchestra/project_control/snapshots.py`
- `tests/unit/project_control/test_snapshots.py`
- `tests/unit/project_control/test_control.py`
- `docs/guides/project-control.md`
- `docs/examples/project-control.toml`
- `docs/codebase/INDEX.md`
- `docs/codebase/architecture.md`
- `docs/codebase/test.md`
- `docs/specs/2026-11-25-project-control-sources.md`

Do not change pyproject dependencies, uv.lock, scheduler or dashboard package. Split snapshot code by format only if size/responsibility requires, extending this manifest explicitly first.

## Delivery

Report exact tests and narrow quality results, actual supported formats, failure/freshness semantics and no activation. Leave a stable diff for root's independent opposite-family review. Missing audit data is an honest result, not a blocker requiring user secrets or fabricated metrics.
