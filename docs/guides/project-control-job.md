# Existing periodic routine adapter

The manual collector and this adapter call the same collection functions.
There is no scheduler, timer installation or direct Slack sender in the package.

## Explicit use

From an operator-owned checkout:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3.12 \
  -m orchestra.project_control.job example \
  --config /operator/config/example.toml \
  --runtime-root /operator/shadow-runtime --write
```

Without `--write` the adapter refuses before loading configuration or creating
files. Add `--enqueue` only when writing a summary to the existing CTO inbox is
intended. It appends a structured event to `scratch/ruoli/a-cto.jsonl`; the CTO's
existing publisher remains responsible for delivery. It never calls Slack.

The existing project-status routine can invoke this command on its existing
schedule. Prepare and verify its caller change separately: these source files do
not enable periodic execution. Do not add another daemon or scheduler.

## Derived views

Under the explicitly selected runtime root, the adapter writes:

- `scratch/controllo-progetti/PROJECT/runs/RUN-ID.json`: immutable evidence;
- the matching Markdown file: one independently retrievable block per point;
- `scratch/controllo-progetti/PROJECT/latest.json`: current derived snapshot;
- `scratch/controllo-progetti/PROJECT/dashboard-state.json`: the existing dashboard
  schema's `health.last_run` and `health.gates` projection;
- `stato/controllo-PROJECT.md`: short summary, separate from PM-authored state.

The dashboard projection is an input view, **not an activated dashboard page**.
An existing consumer must merge this explicit input without overwriting authored
content. Unknown observations retain `verified=false` and their original status,
even though the dashboard's three-state gate vocabulary represents them as WARN.
These files do not become task or backlog authority.

A per-project lock spans collection and projection. JSON/latest/status writes
are atomic; snapshots cannot replace an existing run. Symlink output paths are
rejected. No observed project is changed. Queue append has its own lock and an
event identity that recovers a lost delivery receipt after a successful append.
The saved receipt means **queued for the CTO**, never delivered to Slack.

An identical semantic observation does not enqueue another periodic summary;
a changed state can enqueue a new one. Running without `--enqueue` does not
consume notification eligibility. Unsupported or failed source collection
remains explicit in the report and partial exit status.

## Pilot validation before activation

Run against a temporary/shadow runtime first. Check the same source timestamps
in stdout, JSON, Markdown and dashboard data; repeat unchanged evidence and
expect no duplicate queue event. Confirm the PM-authored status file is unchanged.
Only then prepare the exact caller command for the existing periodic routine.
Tests use synthetic reports, injected collection and temporary roots, without
accessing the real operational runtime.

## Recovery limits

Queue delivery is at-least-once around a process or host crash, not a guarantee
of exactly-once Slack publication. The existing consumer must deduplicate the
provided event_id. A corrupted delivery receipt fails closed and needs operator
reconciliation; the adapter never deletes or silently resets operational state.
