# Project control — existing-job adapter

## Authority

User-approved construction plan includes an on-demand command and the same collection in existing periodic routines. This phase prepares and tests the explicit external-runtime adapter; no new scheduler, service, runtime activation, Slack/API sender or changes to observed projects. The root implements these independent modules while the Codex lane completes source adapters.

## Requirements

REQ-01: module orchestra.project_control.job runs the same load_config/collect/summary functions. CLI PROJECT --config PATH --runtime-root PATH --write [--enqueue]. No writes unless --write explicit. No path discovery. Invalid slug/config rejected before writing. Existing scheduler invokes this CLI; package never schedules itself.
REQ-02: serialize at most one collection/projection per project with flock on an explicit runtime-root control lock. Save each immutable JSON snapshot under scratch/controllo-progetti/PROJECT/runs/RUN-ID.json, latest.json and matching full Markdown details, and stato/controllo-PROJECT.md. Atomic replace derived latest/status files; never touch stato/PROJECT.md. Real runtime is not used by tests. Reuse the Report schema; all original points remain individually retrievable.
REQ-03: project a dashboard-compatible health {last_run,gates} derived view in the run directory. Unknown maps to WARN only with explicit verified=false and original observation status. This is a view of the same snapshot, not independent state. Existing dashboard consumer can take this file explicitly; do not modify dashboard UI or existing authored fields.
REQ-04: optional --enqueue appends ONE summary to runtime-root/scratch/ruoli/a-cto.jsonl, never Slack. Keep <=12 lines. Deduplicate identical semantic content across periodic runs ignoring observation clock/age; report status or facts change can notify again. Include event_id, run_id, source snapshot and project. Queue append under its own lock; do not parse/print other message contents except event_id for idempotent crash recovery. Malformed legacy lines do not break audit but remain untouched. Metadata tracks last QUEUED fingerprint, not last non-enqueued run.
REQ-05: validate runtime paths/symlinks before overwrite; no observed-project writes, deletion, cleanup, subprocess scheduler control or credential access. Failed writes return an error and do not claim publication. Existing latest/queue files are not corrupted by partial serialization. A crash after queue append but before metadata update must not duplicate the same event on retry.
REQ-06: tests use injected collect_fn and clock with synthetic Report/temp roots: first run outputs, same semantic content no extra notification, changed state new notification, no enqueue then enqueue still notifies, crash-like old metadata with existing event_id no duplicate, concurrent lock, preserved PM file, immutable snapshot collision, foreign symlink rejected, unknown dashboard gate explicitly unverified, CLI no --write causes no writes. Run only touched tests and repository boundary; root independent review after stable diff.

## File Manifest

src/orchestra/project_control/job.py
src/orchestra/project_control/projection.py
tests/unit/project_control/test_job.py
docs/specs/2026-11-25-project-control-job.md
docs/guides/project-control-job.md

No changes to the lane-owned source/config/render/model modules. Activation is separate from successful local tests. No commit/PR/push or automatic delivery.
