# Read-only project control

The `controllo` entrypoint collects current evidence for the existing health
workflow. It is a source adapter and bounded presenter, not a scheduler, state
store, Slack publisher or cleanup service. It never changes observed projects.

## Invocation

After this package is installed, its declared entrypoint is:

```sh
controllo example --config /operator/config/example.toml
controllo example --config /operator/config/example.toml --json
controllo example --config /operator/config/example.toml --detail health
```

The entrypoint declaration does **not** install the command into the current
shell. A checkout can be exercised without installing anything:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3.12 \
  -m orchestra.project_control.cli example --config /operator/config/example.toml
```

Alternatively set `ORCHESTRA_CONTROL_CONFIG_DIR` to an explicit operator-owned
configuration directory; `controllo example` then reads only its `example.toml`.
Use the [synthetic configuration](../examples/project-control.toml) as the shape
for a new project. Real configurations and reports stay outside the repository.
They contain source locations and owner labels, never credentials or shell
commands. Existing authenticated `gh`, `fj`, Git and SSH provide access; the
collector does not open their credential files.

The default output is a Slack summary of at most twelve lines. JSON contains
all eleven dimensions, evidence time, source, facts, next step and responsible
owner. `--detail ID` prints exactly one dimension or configured original point.
An unknown ID is rejected before collection. No output files or publication
happen by default. Use the same command for a manual run or an existing job.

Exit status is `0` for completed configured collection, `1` for invalid input,
and `2` when a configured source cannot be verified. A verified unhealthy
service or failed pipeline is an observation, rather than an unavailable source.
Unconnected adapters remain explicitly visible even when exit status is zero.
Sources have a capped fifteen-second timeout and the whole collection has a
ninety-second budget. HTTP includes an outer wall-time bound for DNS and slow
streaming. A timed-out process group is terminated; no observed service is
stopped. Remote error text and issue bodies are never rendered.

## Current vertical slice

Implemented sources are health/version, remote primary branch commits, Forgejo
checks for the current Forgejo commit, open requests on both services, local
worktree/branch counts, bug-labelled GitHub issue counts, all open issue counts
and configured original issue/PR states. List limits are explicit: reaching a
limit produces a lower bound, never an exact total. Forgejo and GitHub requests
are not paired by number and no reconciliation is inferred from matching counts.

Health is not accepted as healthy when database or Redis says unhealthy/error.
Unknown deployed commits remain unknown: no Git ancestry or functional delivery
is invented from missing objects. A closed issue or merged PR does not certify
that the feature was published or tested. Configured original point titles are
trusted operator labels; no remote titles, descriptions or customer data enter
the report. Open requests never generate a new merge/deploy consent question.

The eleven dimensions are `health`, `ci`, `prs`, `worktrees_branches`, `previews`,
`cleanup`, `security`, `deps`, `bugs`, `performance`, `roadmap`. Existing file sources for the other dimensions are optional configuration, as
specified below. Bug counts do not include private application reports; roadmap
counts do not verify all acceptance criteria. The output declares these limits.

## Existing evidence adapters

Configure optional `[sources.previews]`, `[sources.cleanup]`, `[sources.security]`,
`[sources.deps]` and `[sources.performance]` tables. Each requires `path` and
`format`, with optional `project_key` and `max_age_seconds`. Defaults are 24 hours,
or 36 hours for performance. Formats are dimension-specific and validated; no
config value is executed as a command.

All source files are explicitly named, bounded to 2 MiB and required to be regular
files, with final-component symlinks and credential paths rejected. File mtime is
not evidence time. Missing/malformed times, times more than five minutes in the
future, corrupt schemas, identity mismatches and unavailable sources remain
unverified. Old sources retain their evidence date and age but never their old
counts as current facts. Structured facts include `source_timestamp`,
`checked_at`, `age_seconds`, `freshness` and `coverage`; source text is not copied.
The report becomes partial if a configured source cannot be verified.

Supported contracts:

- `preview_registry`: `{generated, previews: {id: {repo, state, owner,
  expires_at, limits}}}`. The complete registry is filtered by `project_key`
  (default repository name). Only state totals and counts of missing ownership,
  expiry or CPU/memory limits are returned, never logins, passwords, raw errors or
  preview IDs. Missing owners or expired previews require attention, not removal.
- `health_markdown`: the explicit legacy header
  `# Health full PROJECT (REPOSITORY), YYYY-MM-DD`, with matching identity and a
  named `## Security [PASS|WARN|FAIL]` or `## Dependencies [PASS|WARN|FAIL]` section
  (Italian `Sicurezza` and `Dipendenze` also supported). A section-level
  `Gate: PASS|WARN|FAIL` is accepted. A nested secrets-check PASS is not an audit
  gate. Document-wide statements of incomplete execution override a gate. Other
  legacy shapes are unverified rather than guessed; no JSON health schema is
  claimed in this phase.
- `cleanup_json`: `schema_version: 1`, matching `repository`, `captured_at`,
  `mode: report-only|audit|dry-run`, `coverage: complete` and nonnegative integer
  `candidate_totals` keyed only by worktrees, branches, containers, volumes or
  images. A lane-local receipt or a Markdown inventory is not this machine
  contract. No cleanup command is generated or executed.
- `postgres_aggregate`: the existing `{captured_at, results: [{database, exit,
  stdout, stderr, ...}]}` capture is matched by explicit project database key.
  Only capture counts and exit outcomes are exposed. SQL stdout/stderr and names
  are never copied. This existing schema lacks validated typed performance
  metrics, so a fresh successful capture still has unverified coverage. A stale
  capture is rejected before copying results. No SQL or load test is executed.

Configured original points also support `kind = "manual"`, with `number`
omitted. Their title, owner and original discussion link are preserved while
current delivery remains unverified. Any number of manual points causes no
additional remote calls. Issue/PR metadata stays batched; an open/closed state
never invents a new decision for the user.

Runtime scheduling, status/dashboard projections and publication remain separate
consumers of this report. They must preserve PM content, use existing locks and
routines, deduplicate semantically and avoid introducing another state authority.
No timer is added or enabled by the evidence command.

## Validation

Tests use invented configuration, injected transports and temporary directories:

```sh
PYTHONPATH=src python3.12 -m pytest tests/unit/project_control \
  tests/unit/test_repository_boundary.py -q
ruff check src/orchestra/project_control tests/unit/project_control
mypy --strict src/orchestra/project_control
```

Live smoke is a separate, explicitly requested read-only invocation using the
operator's external configuration. Check its evidence timestamp, source failures,
summary format and configured original points. Do not run a production write to
prove collection. Test success does not claim live activation or installation.
