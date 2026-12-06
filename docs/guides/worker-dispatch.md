# Worker dispatch

Use the repository launcher with an explicit worker type when a task has a
definition of done.

```bash
ORCHESTRA_ROOT=/path/to/fixture-runtime scripts/spawn.sh --worker impl \
  fixture claude model high /path/to/fixture-repo /path/to/fixture-task.md
```

The versioned templates in `scripts/workers/` cover `impl`, `review`, `release`,
`health` and `stato`. The launcher prepends the chosen template to a runtime copy
of the task and tells the worker where to write its JSON report. Every typed
dispatch gets a fresh directory beneath the configured runtime's `logs/`
directory. The spawn row still points `task` at the original file and adds
`worker` and `worker_report` for the consumer. The six positional arguments
continue to work with the existing metadata and prompt.

## Closure

After the worker executes the checks in the template and task, it writes its
report at the supplied path. A completed implementation report can look like
this on a synthetic repository.

```json
{
  "worker": "impl",
  "status": "completed",
  "verification": "git diff --check HEAD",
  "result": "exit 0; no whitespace errors",
  "evidence": "synthetic fixture check output"
}
```

For a blocked run, use `"status": "blocked"`, `"reason"` and `"next_step"` with
the same `"worker"` field. The validator checks worker identity and requires
nonempty text for the applicable report fields. The operator verifies the
reported evidence against the task's definition of done.

```bash
scripts/worker_done.py impl /path/to/fixture-runtime/logs/worker.example/report.json
```

| Output | Exit | Meaning |
| --- | --- | --- |
| `completed` | 0 | Required verification, observed result and evidence reference are present. |
| `blocked` | 1 | Reason and next step are present. |
| `invalid` | 2 | Report absent, malformed, for a different worker, or missing required fields. |

The source launcher gives every typed run fresh `report.json` and `handoff.md`
paths and names both in the child prompt and spawn metadata. At exit it calls
the versioned H3 adapter with those exact paths. The adapter emits
`WORKER_CLOSURE`, rejects an invalid report before the cleanup hook, validates
the handoff, rejects a completed report when the provider exited nonzero, and
only then records the exit. The child waits for the parent to persist the spawn
row before the gate can call the cleanup hook, and the parent signals readiness
before it starts the optional watcher. The launcher writes the adjacent provider
`wall` and `EXIT` trailer before the cleanup hook, then appends
`HANDOFF_GATE=<code>`. Historical exit readers retain their contract. A completed lane requires
explicit provider success, a completed worker report and a valid H3 handoff. A documented
block may be recorded as blocked; an invalid report requires follow-up. The
validator reads the explicit report file and does not execute its claimed
verification command.

## Runtime adoption

The installed launcher has a separate adoption step. A reviewed runtime update
must resolve the launcher, five templates, worker validator and handoff adapter
from the same approved repository revision. Before activation, run an isolated
fixture through the installed wrapper candidate and verify completion, blocked
and absent-report outcomes, plus a six-argument launch. Nexus remains
responsible for dispatch and exit-state transitions.
