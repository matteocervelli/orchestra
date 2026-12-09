# Architecture and ownership

Orchestra is a reusable SDLC workflow employee. This repository stores only
reviewable implementation assets: source, tests, documentation, and synthetic
evaluation fixtures.

## Ownership boundaries

- Atrium owns durable work-unit, session, run, question, approval, and artifact
  state.
- Nexus owns orchestration, policy, FIFO ordering, cancellation, exact resume,
  capacity, adapter selection, and dispatch.
- Orchestra defines workflow behavior and adapters but is not a second state
  authority or scheduler.
- GitHub owns the public backlog. Forgejo owns CI execution.

The extracted launch scripts document the legacy operational mechanism and make
it testable. They are not installed or activated by this repository. A live
cutover requires the P0 proof in `matteocervelli/nexus#64` and must demonstrate
that Nexus is the sole dispatch owner.

## Role inbox events

The `a-cto.jsonl` format stores one UTF-8 JSON object per line. New events use
`schema_version: 1` and include all eight common fields.

| Field | Value |
| --- | --- |
| `da`, `a` | Non-blank sender and recipient identifiers. |
| `tipo` | Non-blank event kind. The producer selects its event kinds. |
| `slug` | Lane or work identifier using ASCII letters, digits, underscores or hyphens, or `null`. |
| `testo` | Non-blank message, which may contain line breaks. |
| `link` | Absolute HTTP(S) URL or `null`. |
| `priorità` | `P0` (highest) through `P3`, or `null` if unspecified. |
| `scadenza` | Timestamp with seconds and a timezone (`Z` or `±HH:MM`), or `null`. |

Two optional fields carry metadata. `ts` is the event timestamp in the same
format as `scadenza`. `payload` is a JSON object for event-specific data. For an
escalation it can hold `opzioni`, `prove` and `raccomandazione`, with the decision
deadline in `scadenza`.

Producers call `orchestra.role_events.validate_role_event(row)` before encoding
and appending. Consumers pass individual lines to `parse_role_event(line)`.
On versioned lines the parser enforces the envelope, raising `RoleEventError`
for unsupported versions, malformed JSON or invalid fields. Callers own their
file cursors and error handling.

The same parser reads historical unversioned lines. It recognizes aliases such
as `to`, `message`, `lane_slug`, and `decisione_richiesta_entro`. A historical
event without a recipient uses `cto`. Other absent fields are exposed as
`None`. `RoleEvent.raw` exposes the original decoded object, including numeric
timestamps, structured reports, and escalation data. The Python attribute
`priorita` reads the wire field `priorità`.

Run the checker as a Python module with the Orchestra package available.

```sh
python -m orchestra.role_events example-events.jsonl
python -m orchestra.role_events --require-version example-new-events.jsonl
```

The first command accepts historical and versioned lines. Use
`--require-version` for files expected to contain only new events. The command
reads the entire file without writing it, reports invalid lines by number on
stderr and prints a count of versioned, historical and invalid lines. It exits
with `0` for valid input, `1` for invalid lines and `2` for unreadable input or
incorrect usage.

## Excluded data

The repository excludes live `STATE.md`, continuation notes, ledger rows, queue
files, tasks, logs, answers, pages, credentials, tokens, sessions, caches, and
other machine-local runtime artifacts. The guard test verifies both ignore rules
and tracked-file absence.
