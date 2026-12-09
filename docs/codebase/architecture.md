# Architecture map

The repository is an inert workflow-source package. Python modules contain
portable helpers; shell scripts preserve the legacy launcher behavior for
review and tests. No service starts from package import or repository checkout.

External ownership remains unchanged: Atrium stores durable application state,
Nexus owns orchestration and dispatch, GitHub owns backlog, and Forgejo owns CI.
The operational Orchestra directory is an external runtime consumer and is not
modified or read by tests.

The Slack rename-thread source is an inert application service behind the
existing Web API callable. A separate adapter patch routes the unique message
shortcut only after the external Socket Mode listener has acknowledged it.
Modal coordinates and bot provenance remain bound in process; the repository
does not add a listener, token store, scheduler, or durable state authority.

Typed launcher runs compose the H1 worker report and H3 handoff gate before the
external cleanup hook. The six-argument launcher path remains ungated for
compatibility. H5 role scopes remain a portable policy module plus an offline
producer patch; versioned fixtures prove transport behavior without runtime or
Slack access.

The dashboard package has no root discovery, network client or generator. Runtime
consumption uses byte-identical package exports and thin adapters. Notes admission
changes one missing title under the shared lock; provenance is classification,
not approval authority. Detail enrichment needs exact item, unique microsecond
generation and compact-board digest binding. Default core bundles exclude identity
and collapse adapters. A separately reviewed candidate preserves opaque curated
IDs because the observed Atrium consumer performs exact-ID lookup.

Dashboard private helpers separate admission, parsing, qualified identity, page
projection, alias assembly and audit reporting. Public entrypoints retain their
contracts; helpers neither fetch evidence nor gain approval/state authority.

Public repository normalization is terminal inside exported publish, after all upstream state processing and before live/archive partition, board digest and detail stamps. It copies only outer records; raw_live remains the audit input at the original single call position. Only affected-item repo is normalized in quality output. Auditing an already canonical board is a different input. The opt-in unified export compares proposals against one hash-bound SOURCE donor vector and does not apply them. Old URL consumer compatibility and M3S activation remain separate gates.

## Lane consumption

`orchestra.lane_consumption.observe_lane` reads one completed, isolated launcher
capture and returns only the caller's lane ID, area, actual runtime, and measured
tokens. `aggregate_by_area` adds available measurements and reports how many
lanes supplied each metric. See the [capture contract and synthetic
verification](../guides/lane-consumption.md).

## Persistent open-work inventory

The open-work CLI composes three bounded helpers: repository/forge metadata,
lane and CTO-queue metadata, and deterministic delivery. It receives repository
paths through a runtime-only versioned config and does not discover machine roots.
Lane collection uses liveness plus bounded `.exit` receipts and never opens lane
logs. Queue text may classify GO/HOLD state but only identifiers and counts leave
the acquisition boundary.

Local delivery is an atomic replace of one scratch Markdown file. Optional Slack
delivery first resolves the operator-pinned dedicated Canvas code block, performs
one section-scoped change, and proves the content digest through lookup readback.
Sentinella remains the sole scheduler through an inactive routine adapter; no
runtime activation is part of the repository change.

## Project control

Project control is an opt-in source adapter with injected command/HTTP transports
and clock. Default collection emits stdout only. Eleven dimensions retain
explicit unavailable/unconfigured states; health and tracker metadata never
certify functional delivery. Existing runtime consumers retain scheduling,
locking, state and publication ownership.
Snapshot adapters preserve source time separately from observation time. Manual
baseline points preserve original provenance without acquiring completion or
approval authority. Expired or incomplete evidence remains explicitly unverified.

The disabled-by-default Slack control bridge composes the existing after-ACK
message interception, history sweep and polling callbacks. Nexus admits the
event with a stable key and owns execution and capacity. Atrium stores the work
item, and the existing Slack thread voice and reply ledger own delivery. The
exporter preserves the original caller for rollback.

## Parent restore observation

Parent restore is a pure planning surface: `parent_restore` depends on typed
contracts and never calls filesystem, process, environment, clock, network,
provider or tmux interfaces. Frozen records carry explicit selection plus a
host/boot/monotonic planning context. Historical bindings are not current
presence after reboot; fresh complete observations determine absence.

Observation acquisition is a separate injected boundary. It retains one Codex
connection generation, monotonic RPC IDs, a ledger and buffers from handshake
through exclusive acquisition leases. Metadata-only read/get/read plus a second
host snapshot bind the observation; missing and error remain unknown, paused
remains paused, and active metadata never issues a new turn. There is no live
owner/provider bootstrap or executable restore in this repository.
