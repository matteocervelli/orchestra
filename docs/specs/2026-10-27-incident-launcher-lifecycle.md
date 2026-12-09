# Incident launcher lifecycle — isolated increment I1

Approved source: Matteo approved the homelab incident plan and isolated tests on
2026-10-27. This authorizes source development only, not runtime deployment.
Base: 2381177a7e6051f9731a0894c7f8e425593b3560 (local origin/auto/integration).

## Scope

Harden the existing versioned scripts/spawn.sh, not a new scheduler. Preserve
the six-argument CLI, provider selection, ORCHESTRA_ROOT boundary, log/metadata
compatibility and optional watcher. No runtime imports, shared tmux calls,
prlimit, service startup, dependency updates, cache moves or cleanup executor.
Runtime central already patched kill-window/prlimit; do not overwrite that file.
This increment is not the entire incident plan: reaper, managed server, health,
cache migration, helper services and parent restore remain separate increments.

## Requirements

- REQ-01: validate slug as ASCII alphanumeric with internal hyphen/underscore,
  max128, no leading dash, slash or traversal, before filesystem/process effects.
  Resolve relative task against ORCHESTRA_ROOT. Preserve quoted paths and exact
  requested model, including Pi; reject unknown tool, never silent fallback.
- REQ-02: exclusive atomic reservation for a slug under the configured isolated
  runtime root; reject reused/existing log/identity paths instead of truncating
  prior evidence. Preserve a failed/incomplete reservation for explicit diagnosis;
  no automatic removal of unknown/stale state.
- REQ-03: let tmux allocate the index. Obtain immutable window/pane IDs with
  new-window's formatted output, address watcher by that ID, never max(index)+1.
  Worker execution starts only after parent has persisted its launch identity and
  attempted watcher creation; use a bounded handshake. Malformed/failed tmux
  output fails closed, not a command against default/current window.
- REQ-04: helper waits for the direct provider command and records actual exit
  and duration before cleanup. Completion record persistence failure prevents
  window closure. A trapped termination never manufactures exit0. An abrupt
  untrappable wrapper death leaves no success receipt and no broad reaping.
  Detached provider descendants are not proven absent merely by direct exit;
  if ownership/liveness cannot be proved, keep window and report uncertainty.
- REQ-05: cleanup only the owned window in the original server/socket identity,
  verified from launch metadata and unique ownership marker; unknown/reused
  identity, server replacement or foreign marker prohibits closure. No commands
  targeting a human window/session by name, no kill-server and no global pkill.
- REQ-06: test with fake tmux/provider/process interfaces exclusively in this
  increment. Tests must fail if a real provider, tmux, prlimit or external service
  is called. Cover success/nonzero, immediate exit/watcher race, duplicate slug,
  concurrent index allocation, signal/interruption, receipt failure, malformed
  tmux output, ownership mismatch/server identity change, shell quoting.
- REQ-07: preserve existing unrelated launcher/autospawn tests; extend fakes to
  model new contracts rather than weakening expectations. Update codebase map
  and document remaining runtime/real-isolated-tmux acceptance as NOT RUN.

## File Manifest

- scripts/spawn.sh (modify)
- scripts/child-wrapper.py (new, optional narrowly scoped executable helper)
- src/orchestra/child_lifecycle.py (new, lifecycle primitives only if needed)
- src/orchestra/child_supervision.py (new, Linux worker-local descendant tracking)
- tests/unit/test_launchers.py (modify)
- tests/unit/test_child_lifecycle.py (new)
- tests/unit/test_child_supervision.py (new, bounded synthetic subprocess tests)
- docs/specs/2026-10-27-incident-launcher-lifecycle.md (this spec)
- docs/codebase/INDEX.md (update)
- docs/codebase/test.md (update)

If a requirement cannot be satisfied safely inside this manifest, report the
concrete gap before expanding it. No pyproject/lock/CI/security module changes.

## Validation and delivery

TDD waves: argument/reservation tests RED→GREEN; ownership/handshake/receipt
RED→GREEN; interruption/concurrency/compatibility RED→GREEN. Standard library
first, no new dependencies. Use existing compatible Python3.12 environment with
frozen/no-sync commands; missing tools are NOT RUN, no shared environment mutation.
Run focused tests, Bash syntax, Ruff format/lint and mypy on affected Python plus
existing repository boundary tests. Report commands, baseline and hashes.
Parent diff review then independent opposite-family review before any ship.
No commit/push/PR/merge/live install under this increment. No real tmux smoke until
separate test-socket command/ownership/teardown scope is reviewed by parent.

## Parent amendment I1a — normal completion MUST close its window

2026-10-27: Matteo explicitly said proceed after parent rejected unconditional
retention. Keeping every completed window is NOT acceptable incident resolution.
This amendment overrides REQ-06's fake-process-only restriction solely for bounded
synthetic Python descendants in their own disposable worker subprocess; tmux,
LLM providers, prlimit and services remain faked/forbidden. No live deployment.

Chosen proof: on Linux, the dedicated single-threaded worker enables and verifies
PR_SET_CHILD_SUBREAPER before starting its sole provider root. Do not set it in
the launcher, parent agent or pytest runner. Preserve normal SIGCHLD semantics;
no SIG_IGN/SA_NOCLDWAIT, no competing waiter/thread or unrelated child spawning
during proof. After Popen.wait of the direct provider, drain adopted children
with waitpid(-1, WNOHANG), retry EINTR; only ECHILD proves the tracked descendant
tree empty. Zero means live descendants, not empty. Bound drain by 2 seconds
monotonic; unknown/unsupported/setup failure or grace expiry retains the window
and an explicit reason. No killing descendants to manufacture proof.

Subreaper tracks orphaned descendants, including normal double-fork/setsid. It
is lifecycle tracking, NOT a security sandbox or a proof about work dispatched
to pre-existing external daemons. External delegated jobs need Nexus isolation
and their own job receipt; do not advertise them terminated by this check.
References checked by parent: Linux man-pages PR_SET_CHILD_SUBREAPER(2const),
PR_GET_CHILD_SUBREAPER(2const), wait(2):
https://www.man7.org/linux/man-pages/man2/PR_SET_CHILD_SUBREAPER.2const.html
https://www.man7.org/linux/man-pages/man2/waitpid.2.html

Normal zero AND nonzero provider completion with proven-empty descendants and
matching ownership must request closure of precisely its window, after durable
completion and legacy EXIT writes. Sync directories after newly published receipt
links; failed persistence means no closure. Separate recorded requested cleanup
from confirmed closed: a worker killed by its own window teardown cannot certify
the latter. No successful cleanup claim on tmux failure.

Avoid check-then-kill across independent tmux connections: recheck original
server identity and ownership marker in a single server-side conditional command
that issues exact-ID kill-window only when predicates match, otherwise no-op.
New-window/server identity data must use actually supported tmux format fields;
verify local tmux documentation, never teach fakes an invented format. If the
safe conditional cannot be established, report gap instead of unconditional kill.

The conditional must also match the exact recorded pane IDs/count (worker and
optional watcher). Added/replaced human panes or unknown watcher membership
prohibit closure even when the window ownership marker still matches. Obtain
watcher ID from split-window formatted output; never infer it from pane index.
Only validated identity fields may enter tmux expressions, never prompt/task text.

Required new RED→GREEN: empty tree closes exactly owned window; live/orphaned
descendant retains; adopted descendant eventually exits closes; direct nonzero
preserved; setup unavailable retains; EINTR/ECHILD/WNOHANG distinguished;
late ownership/server change prevents kill; receipt/directory sync failure
prevents cleanup. Synthetic double-fork child exits on its own within bounded
time; fixtures must never target existing processes or live sockets. Record
real Linux proof tests separately from fake tmux tests. Parent and independent
review remain required, real isolated tmux acceptance still NOT RUN.

### Parent test-socket authorization, 2026-10-27

Under Matteo's approved isolated tests, parent may run the separately inspected
scratch homelab-i1a-tmux-probe-20261027.py: mkdtemp-owned socket, tmux -S exact
socket -f /dev/null, new i1probe session, bounded sleep120 dummy panes only.
Normal/watcher close and owner-change/extra-pane rejection; source hash binding.
Teardown only that newly created server after PID recheck; no default socket,
existing session, LLM/provider, systemd or prlimit. Retain temporary evidence
directory; no filesystem deletion. This does not authorize live installation.

Parent extends this same isolated probe to launch()/real worker on that exact
test socket, with command_for injected to a bounded Python print+exit0/7 fixture
and launcher tmux forced to the private socket. Verify resulting completion,
legacy EXIT and actual disappearance of the owned window within10seconds. No
real model, shell profile or service command; source modules remain unchanged.

## Parent amendment I1b — runtime liveness and watcher compatibility

2026-10-27: source-only compatibility corrections within approved incident work.
No runtime installation, consumer import, provider routing change or host action.
The prior review snapshot is withdrawn before dispatch; re-freeze after tests.

- REQ-08: publish logs/<slug>.pid with JSON integer pid >0 and decimal string
  start_time from Linux /proc/<worker-pid>/stat field22, compatible with the
  existing dashboard consumer. Identity belongs to the dedicated worker waiting
  for the provider, not the launcher parent or direct provider. Parse comm with
  spaces and right parentheses correctly. Publish only after handshake and
  ownership validation, before provider spawn; inability to obtain or durably
  publish identity must prevent provider start. Use exclusive atomic publication
  and directory sync, never overwrite existing sidecars (including symlinks).
  Reservation must reject existing .pid evidence before creating any tmux window;
  concurrent publication still refuses overwrite. Retain evidence on failure.
- REQ-09: resolve optional watcher at root/scripts/watch.sh first (source layout),
  then root/bin/watch.sh (legacy runtime layout), choosing the first executable
  candidate. No PATH search, user supplied shell string or fallback after a
  selected watcher's launch failure. Both absent/non-executable remains optional;
  failed attempted split still leaves membership unknown and prohibits cleanup.
  Record the actual returned watcher pane exactly as I1a requires.

Keep the current ten-path manifest, no new module/dependency required. Update
nearby tests/maps, with RED then GREEN for existing sidecar rejection, stat
parsing, correct worker identity, identity/persistence failure before provider,
late sidecar collision, source/legacy/both/absent watcher selection. Tests use
only synthetic fixtures and mocked /proc reads or the existing dedicated worker
fixture; never load the runtime consumer or inspect runtime logs. Model consumer
compatibility with its exact documented schema, not activity heuristics.

The full code tree remains necessary for deployment. Do not add installation
automation here. Runtime provider policy and persistent tmux server limits are
separate reconciliation tasks, not implicitly fixed by REQ-08/09.
