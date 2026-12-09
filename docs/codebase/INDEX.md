# Codebase map

Operator workflow: [dashboard producer](../guides/dashboard-producer.md).

| Path | Responsibility |
| --- | --- |
| `src/orchestra/` | Python source extracted for review and reuse. |
| `src/orchestra/agent_channel_*.py`, `bin/agent_channel.py` | Shared agent-channel service, Notify adapter, queued CMO identity workflow, durable receipts and unmounted HTTP/CLI/MCP handlers. See the [integration guide](../guides/agent-channel.md). |
| `src/orchestra/parent_restore_contracts.py` | Frozen parent-restore records/enums, bounded strict UTF-8 registry decoder and direct-record validation. Observation consistency rejects cross-fact claims on one physical pane even when unselected; no observational adapter or state store. |
| `src/orchestra/parent_restore.py` | Pure opt-in dry-run planner and canonical digest/JSON renderer, with explicit contract re-exports. Exact live identity yields typed attach; verified absence permits typed open only for goal none. No commands, provider mapping, execution or implicit goal/input action. |
| `src/orchestra/parent_restore_observation.py` | Explicit bounded acquisition from injected owner/host snapshots and an admitted protocol session, with exact enrollment, revalidation and existing planner records; no live discovery or bootstrap. |
| `src/orchestra/codex_observation.py`, `_schemas/codex_0164/` | Pinned metadata-only consumer and in-memory session preserving handshake IDs, ledger, framing, exclusive leases and lifetime caps. No process launcher or state authority. |
| `src/orchestra/security/contracts.py` | P1 immutable stdlib envelope records and strict bounded wire codec; no scanner or gate execution. |
| `src/orchestra/security/profile.py`, `request.py` | Trusted bounded profile/context/runtime records and independently recomputed request/plan admission. |
| `src/orchestra/security/inventory.py`, `lock_metadata.py`, `js_metadata.py`, `yaml_loader.py` | Pinned Git inventory and bounded uv1-r3/pnpm9/npm3 metadata/graph coverage; no resolver or host marker pruning. |
| `src/orchestra/security/process.py` | Bounded trusted Git transport/state/closure helper and separate raw-byte NativeRunner; independent stream/file limits, hashes and explicit cleanup failure; no diagnostic redaction bypass. |
| `src/orchestra/security/runtime.py` | Executable identity and exact retained capability/provisioning/interpreter binding, rechecked at spawn and cleanup; no live authority provider. Process retains compatible explicit re-exports. |
| `src/orchestra/security/artifact.py`, `bootstrap.py` | Full installed-style manifest, parser-tree/license/provenance and loaded-origin verification before producer execution. |
| `src/orchestra/security/profiles/pilot-v1.json` | A catalog only: missing B native assets intentionally prevent activation. |
| `scripts/` | Legacy launcher/autospawn source, inert unless explicitly invoked. |
| `scripts/worker_done.py`, `scripts/lane_handoff.py` | H1 closure classification and H3 handoff gate composed by typed launcher exits. |
| `src/orchestra/orchestra_permissions.py` | H5 exact role scopes used by the offline producer adapter. |
| `src/orchestra/slack_rename_thread.py`, `slack_rename_thread_context.py`, `slack_rename_thread_ui.py` | Inert message-shortcut service for authorized, provenance-checked Slack thread-root title updates. |
| `deploy/adapters/sentinella-slack-rename-thread-*` | Separately gated listener patch and shortcut-only manifest fragment; never auto-applied. |
| `src/orchestra/open_work*.py`, `bin/lavori_aperti.py` | Metadata-only open-work acquisition, deterministic report delivery, and the inactive CLI adapter. |
| `scripts/child-wrapper.py`, `src/orchestra/child_lifecycle.py` | I1b exclusive reservations, immutable tmux IDs, bounded parent/worker handshake, durable worker PID sidecar and direct-provider receipts. Existing `.pid` evidence, including dangling symlinks, blocks before tmux; worker publication refuses later collisions and syncs the directory before provider start. Optional watcher selects the first executable in `scripts/watch.sh`, then `bin/watch.sh`, without fallback after launch failure. After proven descendant drain and synced EXIT evidence, one server-side conditional requests exact-window closure only for matching server, marker and exact worker/watcher pane membership; uncertain state retains. Cleanup intent/request is distinct from confirmed closure. |
| `src/orchestra/child_supervision.py` | Linux worker-local subreaper setup/verification, dashboard-compatible worker identity (`pid` positive integer, `start_time` decimal string from `/proc/<worker-pid>/stat` field22), and two-second adopted-child drain after direct wait. Stat parsing handles spaces and right parentheses in comm. Only ECHILD proves the descendant tree empty. Setup rejects non-main/multiple threads, abnormal SIGCHLD and pre-existing children; the launcher and pytest never enable subreaping. This is lifecycle tracking, not a sandbox or a receipt for external daemon jobs. |
| `tests/unit/` | Unit, contract, guard, and synthetic-fixture tests. |
| `tests/unit/security/test_contracts.py` | Strict wire cases and the synthetic shared producer/consumer corpus, including nested lock scopes and Bandit batches. |
| `evals/synthetic/` | Non-production evaluation cases with no live data. |
| `.forgejo/workflows/ci.yml` | Forgejo lint, type-check, security, and tests. |
| `docs/specs/` | Approved issue-derived implementation contracts. |

There is no application database, service entrypoint, deploy automation, or
runtime data directory in this repository.

The persistent open-work collector is an inert consumer of explicit repository,
lane-receipt, and CTO-queue metadata. Its only prepared schedule change is an
unapplied `*/30` routine patch for the existing Sentinella; it creates no
scheduler, timer, workflow, or durable state authority. See the
[operator guide](../guides/persistent-open-work-inventory.md).

Checkpoint A adds foundations, not scanner adapters or a security gate. A valid
installed-style synthetic request reaches a fixed producer-unavailable exit2;
there is no success stub. The [checkpoint spec](../specs/2026-10-23-security-envelope-checkpoint-a-issue-189.md)
retains mandatory B→D adapters, consumer/policy, fenced evidence and exact-pair
CI. Synthetic subprocess tests do not certify immutable runtime mounts, OS
isolation, scoped registry coverage or live activation.

## Dashboard producer source

`dashboard/descriptions.py` recovers bounded authored primary-PR sections after
curation. `scripts/export_dashboard_semantic.py` composes only three ordinary
caller sites (including pre-dedupe metadata retention), text/helper and findings-only quality
changes against explicit copied current or planned-R1 vectors. It never applies
a bundle. See the [semantic content contract](../specs/2026-11-04-dashboard-semantic-content.md).

`src/orchestra/dashboard/` contains inert canonical title, note-lock, task-header,
card-text, provenance and quality helpers. Identity/collapse is a separate dormant
candidate; core export does not replace runtime grouping.
`dashboard/history_index.py` adds the R1 compact-history projector and preflight
with no filesystem access. `scripts/export_dashboard_history.py` prepares a
separate narrow hash-bound review bundle for the ordinary publisher; it changes
only publish and one import, retaining the existing identity/curation stack.
See the [history publisher contract](../specs/2026-11-04-dashboard-history-publisher-r1.md).
`scripts/dashboard_producer_title.py` requires an explicit root/item/title/phase;
`scripts/export_dashboard_producer.py` creates hash-checked review bundles outside
the donor tree and never applies them. See the
[producer contract](../specs/2026-10-27-dashboard-card-producer.md) and
[relative donor provenance](../provenance/dashboard-card-producer-20261027.json).

Public repository projection reuses `dashboard/repository.py` from ROOT, with no new registry. The existing exporter can produce one explicitly requested producer+repository compatibility bundle. Its fixed package inventory is26 (including the dormant R1 history helper). See `docs/specs/2026-10-27-dashboard-public-repository-projection.md`.

`src/orchestra/project_control/` adds explicit-config, read-only project evidence
collection and a bounded Slack/JSON/detail CLI. It has no scheduler, storage or
publication authority; see [project control](../guides/project-control.md).
`project_control/snapshots.py` adapts explicitly configured existing reports with
bounded reads, evidence freshness and conservative schema/coverage admission.

`project_control/slack_bridge.py` owns exact Slack admission and persisted result
validation. `nexus_port.py` connects the public Nexus helpers and bounds role
scans. `slack_runtime.py` composes the existing listener, sweep and reply callbacks.
`scripts/export_project_control_slack.py` emits the hash-bound one-insertion review
bundle. See the [Slack control guide](../guides/project-control-slack-agent.md).
