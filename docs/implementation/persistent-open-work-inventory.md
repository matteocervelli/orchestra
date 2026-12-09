# Persistent open-work inventory

## Scope

`bin/lavori_aperti.py` is an inactive CLI adapter around three reusable modules:

- `open_work.py` validates the repository inventory and collects local Git plus
  Forgejo/GitHub pull-request metadata;
- `open_work_runtime.py` reads lane receipts and the CTO queue without reading
  lane logs, task bodies, or customer artifacts;
- `open_work_delivery.py` renders the report, writes it atomically, appends a
  metadata-only audit event, and optionally updates one Slack Canvas section.

It does not own scheduling or durable application state. Sentinella remains the
only scheduler, Nexus remains the orchestration authority, and Atrium remains the
durable application-state authority.

## Acquisition contract

The repository inventory is an explicit versioned JSON file. For each entry the
collector:

1. compares worktree heads and local branches with the configured base ref;
2. lists open Forgejo PRs through `fj` and open GitHub PRs through `gh`;
3. reports a forge failure as source, repository, and exit code while retaining
   the other successful sources.

GitHub is requested with a 1,000-row bound. Forgejo's installed `fj pr list`
does not expose pagination, so reaching its 50-row bound is reported as an
acquisition error rather than claiming that a truncated inventory is complete.

Lane acquisition reads only role registries, PID liveness through the installed
`wi_liveness.ChildLiveness`, and bounded regular `.exit` receipts. A registered
lane confirmed as `interrupted` without a valid receipt is reported as
`no_outcome`; `.err` files are never opened. Unknown liveness is not treated as
terminal.

Queue acquisition is bounded to 32 MiB. Malformed JSONL rows and non-object rows
are counted and ignored. Pending GO and stale HOLD records expose only stable
identifiers, source, timestamp, and a bounded repository/lane/task identifier.
Their free text is used only for classification and is never copied into the
report or audit stream. A later explicit reference or correlated decision marks
the request as followed up. File-based ack and central markers count only when
they are regular, non-symlink artifacts that are not older than the GO request.

## Delivery contract

The report is deterministic for unchanged source state: it contains no generation
timestamp or moving age counter. `scratch/lavori-aperti.md` is replaced through a
same-directory temporary file, file and directory `fsync`, and `os.replace`; an
identical report leaves the existing inode and modification time unchanged.

Canvas publication is opt-in. The adapter:

1. reads a bounded, regular, non-symlink runtime file containing the section ID
   selected and verified by the operator;
2. resolves the dedicated code block carrying the stable identity
   `orchestra-open-work-v1` with `canvases.sections.lookup`, and fails unless
   the sole result is the pinned section ID;
3. skips the write only when the current report digest resolves to that same
   section ID;
4. calls `canvases.edit` with exactly one `replace` change containing the
   resolved `section_id`;
5. looks up the digest marker and fails unless readback resolves to the same
   dedicated code-block section ID.

An optional operator-owned `Lavori aperti` heading is outside the replace target.
The replacement document keeps the identity, report, and digest marker together
in one code block, so target selection, no-op detection, and post-write readback
must all resolve to the exact section ID pinned before activation. Slack's API
returns section IDs but not section content; the explicit pin is therefore the
authority for the destructive boundary rather than a substring lookup alone.

There is deliberately no whole-document replacement or fallback. Slack documents
the section lookup and scoped edit contracts in
[`canvases.sections.lookup`](https://docs.slack.dev/reference/methods/canvases.sections.lookup/)
and [`canvases.edit`](https://docs.slack.dev/reference/methods/canvases.edit/).

Every run appends only counts, status, booleans, timestamp, and report SHA-256 to
`scratch/lavori-aperti.audit.jsonl`. The audit writer rejects nested values and
unknown fields so report text, PR titles, queue corpus, and log content cannot be
added accidentally.

## Failure behavior

| Failure | Result |
| --- | --- |
| Invalid repository config or oversized/unreadable queue | Exit 2; no Canvas call |
| One Git/forge source fails | Partial report plus metadata-only acquisition error |
| Missing, ambiguous, or mismatched Canvas pin/section | Exit 1 after the local atomic report; no whole-canvas edit |
| Canvas write without digest readback | Exit 1 and a `canvas_error` audit event |
| Audit append failure | Exit 1 |

The committed Sentinella adapter is a review artifact only. It adds one `*/30`
routine to the existing `ingegnere-sistema` role and does not add a cron entry,
systemd unit, timer, service, workflow, or second scheduler.

## Verification

The focused suite uses invented Git repositories, forge responses, lane receipts,
queue rows, and Canvas responses:

```bash
uv run ruff format --check src/orchestra/open_work.py \
  src/orchestra/open_work_runtime.py src/orchestra/open_work_delivery.py \
  bin/lavori_aperti.py tests/unit/test_open_work.py \
  tests/unit/test_lavori_aperti_cli.py
uv run ruff check src/orchestra/open_work.py \
  src/orchestra/open_work_runtime.py src/orchestra/open_work_delivery.py \
  bin/lavori_aperti.py tests/unit/test_open_work.py \
  tests/unit/test_lavori_aperti_cli.py
uv run mypy --strict src/orchestra/open_work.py \
  src/orchestra/open_work_runtime.py src/orchestra/open_work_delivery.py \
  bin/lavori_aperti.py
uv run pytest tests/unit/test_open_work.py \
  tests/unit/test_lavori_aperti_cli.py tests/unit/test_status_routine.py -q
```
