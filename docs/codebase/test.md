# Test map

- `test_repository_boundary.py`: ignore and tracked-content guard.
- `test_ledger_sync.py`: completion reconciliation and idempotency.
- `test_role_events.py` covers the role inbox envelope, legacy JSONL reading
  and CLI results for mixed input, version-required mode and corrupt lines.
- `test_slack_api.py`: request encoding and injected token behavior without
  network or credential access.
- `test_slack_thread.py`: route/thread selection with synthetic files.
- `test_slack_rename_thread.py`: synthetic Socket Mode shortcut/modal flow,
  authorization, provenance, immutable message remainder, assistant ownership,
  concurrent-change rejection and at-most-once submit behavior.
- `test_launchers.py`: launcher argument boundaries, typed H1/H3 exit gating,
  H6 receipt compatibility and one-cycle autospawn behavior with fake commands.
- `test_role_alert_producers.py`: offline H5 patch application and allowed or
  denied fake-Slack transport behavior for all three producer fixtures.
- `test_open_work.py`: synthetic Git/worktree and forge acquisition, bounded lane
  receipts, pending GO/stale HOLD correlation, malformed queue rows, partial
  forge failures, and deterministic atomic report writes.
- `test_lavori_aperti_cli.py`: scoped Canvas lookup/edit/readback, digest
  idempotence, invalid-input fail-closed behavior, metadata-only audit events,
  and offline application of the inactive Sentinella routine patch.
- `test_launchers.py`: launcher argument boundaries and one-cycle autospawn
  behavior with fake commands; slug rejection before effects and unchanged
  compatibility metadata with formatted tmux identity output.
- `test_child_lifecycle.py`: synthetic reservation concurrency, exact provider
  argv, malformed identity, watcher-before-release handshake, direct exit and
  signal results, owner/server mismatch, receipt persistence failure and abrupt
  wrapper interruption. Fake supervision exercises zero/nonzero closure after
  durable receipts/legacy EXIT, directory-sync failure, unavailable setup and
  tmux failure. Transport regressions model tmux's normalization of control tabs
  and preserve visible delimiters within socket paths. An independent strict
  fake format evaluator executes the atomic
  cleanup predicate against late server/owner/pane changes, including unexpected
  and replaced watcher panes. PID sidecar cases verify existing file/dangling
  symlink rejection before tmux, late collisions, exact worker identity schema
  and durable publication before the fake provider; read/parse/file-sync/
  directory-sync failures prevent provider start. Watcher cases cover source,
  legacy, both, absent/non-executable paths and no fallback after selected
  launch failure. These fakes do not certify the real tmux parser or import any
  runtime dashboard/watcher consumer.
- `test_child_supervision.py`: fake EINTR/ECHILD/WNOHANG/error and worker-invariant
  cases, plus four real Linux tests in new disposable worker subprocesses:
  direct exit0/7, adopted double-fork/setsid descendants that exit inside grace,
  and live descendants that exceed the two-second proof deadline. Every fixture
  exits on its own and is drained in its dedicated worker; no descendant is
  killed to manufacture an empty proof. An autouse guard prohibits subreaper
  setup in pytest. No real provider, tmux, prlimit or service is invoked.
  Pure synthetic `/proc` cases verify field22 after comm with spaces/right
  parentheses, invalid identity rejection and the exact documented consumer
   schema using mocked own-PID reads.
- `test_synthetic_evals.py`: schema and expected result checks for synthetic
  boundary cases.

Dashboard regression files (`test_dashboard_*.py`) use invented tmp_path data:
- descriptions/semantic_export: exact primary URL/owner/repo/number and head
  qualification, conflicting bodies/heads, bounded explicit markdown sections,
  sensitive/control/HTML rejection, unwired/empty-source behavior, post-curation
  precedence, blank fallback and curated partial closure, field-bound digest
  provenance, read-only findings, and actual selected compute/finish/asks paths.
  Pinned runtime/canonical qualification share a positive/negative corpus; narrow
  exports preserve donor and untouched output bytes, enforce acquisition/fixture
  pins, and reject unknown vectors before output.
- history_index/history_export: all 22 present fields, absence and hidden/hide,
  bounded summaries versus full raw/details, strict terminal/schema and stamp
  validation, same-stamp summary mismatch, actual UTF-8 cap/cap+1 for index and
  detail, and failure before mkdir/write. The copied pinned ordinary publisher
  verifies case-insensitive terminal partition, detail/raw/quality/index/active
  order, failure before active, exact outside-publish bytes, donor hash guards,
  byte-identical helper export and no deletion. Tests execute selected static
  source with synthetic inputs only; they never import or run a runtime build.
- titles/sources/text: shared admission, curated title precedence, meaningful
  parentheses, transactional note preservation, deterministic lock contention
  and atomic-write failure; edited_fields projection and explicit blank fallback;
- provenance/identity: bounded metadata, exact-mandate receipts, owner/forge
  separation, stable opaque IDs, independent asks and exact-ID synthetic lookup;
- quality: local artifact versus integration, bound detail parity and stale or
  missing snapshot evidence;
- runtime export: immutable donor hashes, canonical byte equality, thin adapter
  imports, explicit CLI inputs and separate non-ready identity candidates.
- diagnostic capture: closed schema and recursive projection, privacy sentinels,
  exact overflow diagnostics, repository/URL coherence, default-OFF AST hooks,
  final normalized live projection, one-shot no-replace storage, and reader
  rejection for wrong nonce, name, digest, byte count, device, inode, mode or
  symlink. These are synthetic SOURCE tests and do not activate capture.
These tests do not claim runtime activation, real API link resolution, semantic
truth of reports or provider/network verification.

Source quality CI also runs Vulture at confidence 80 and Radon with closures,
rejecting any grade above B. Unit coverage includes public text/choice contracts,
reference authority, bound child-detail evidence and the explicit-path quality
module CLI; the shared Python 3.12 branch-aware coverage threshold remains 80%.


`test_dashboard_history.py` covers explicit historical source→opaque ownership,
missing raw targets, atomic conflicts/collisions, new raw task IDs, independent
child cards, protected fields and qualified PR objects for both forges. It uses
invented fixtures only. A separate external frozen Nexus slice exercises real
Assembly inputs and exact-ID consumer lookup without executing full build/log
readers; it is not committed as runtime data or claimed as full activation proof.

`test_dashboard_repository_projection.py` exercises the pinned SOURCE publisher/main bodies emitted by the real exporter with synthetic data and injected writer boundaries: YourCall12, C1 aliases/negative values, live/archive/detail coherence, digest, nested references and raw audit1. Extraction origin and Python3.12 AST pins are in producer provenance. Runtime export tests require the explicit 30-file inventory and verify one merged compatibility bundle, common/helper/before-vector guards, failure before output and unchanged donor bytes. These do not certify loaded consumer old URLs or real producer builds.

`tests/unit/project_control/` covers synthetic healthy and inconsistent-health
responses, remote divergence, failed/unavailable CI, listing caps, explicit point
provenance, malformed configuration, CLI modes/exit codes, no output-file writes,
process/output/HTTP limits and the shared collection budget. Live smoke remains
separate from tests and does not certify runtime installation.
Snapshot regressions add freshness, future/missing timestamps, identity and
schema rejection, partial audit coverage, nested subcheck gates, restricted
metadata, source immutability and manual baselines without network requests.

The Slack control tests cover exact command ownership, uncertain acceptance
before the history mark, Nexus v2 wire and bounded recovery, persisted identity
and payload checks, voice and receipt reconciliation and hash-bound export
against handwritten callback fixtures.

Runtime deployment and real isolated-tmux acceptance: **NOT RUN by these tests**.
The source increment never installs or mutates the operational runtime. Normal
completion may request exact owned-window closure after verified-empty drain;
failure, unknown ownership/membership or incomplete persistence retains it.
No worker receipt claims confirmed closure. Subreaper tracking does not prove
completion of jobs delegated to pre-existing external daemons.

Parent-restore coverage is synthetic and injected: `test_parent_restore.py`
checks strict contracts, selection, clock/boot evidence, identity collisions and
goal guards; `test_parent_restore_purity.py` forbids I/O and executable output;
`test_codex_observation.py` exercises handshake, RPC ledger, leases, reconnect,
schema pins and lifetime bounds through fake byte channels; and
`test_parent_restore_observation.py` composes acquisition, planner and renderer.
No live registry, provider, tmux, process or operational restore is exercised.
