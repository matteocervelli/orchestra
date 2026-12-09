# Nexus control agent — Orchestra Slack bridge

## Approved authority

CTO approved the design scratch/controllo-progetti-chat/agente-nexus-controllo.md on25Nov and explicitly requests implementation coordinated with chat-nexus: Sol implementation lanes, focused tests, then ONE Sol review round, exact running-component inventory and activation/rollback commands. NO live activation until CTO approval. No real Slack, Atrium writes, agent registration, deploy, main push, commit or PR publication. The user-selected Sol review overrides the skill's generic opposite-family preference.

## Architecture

Extend existing Slack listener/sweep and publisher; do not create listener/daemon/cron/session model. Nexus owns intake/scheduler/capacity and a bounded fixed process adapter in its OWN worktree; chat-nexus owns those files. Orchestra owns a portable bridge and an opt-in hash-bound export for the existing runtime caller. Atrium owns work item/result state. Existing Slack reply ledger owns publication/reconciliation; no new durable inbox/delivery database.

## Requirements

REQ-01: default-off bridge. Explicit server binding for project ratio, exact user/channel/thread and command, with trusted code/config revision. No user-controlled executable/args/paths/host/model. Require byte-exact lowercase `controllo ratio` with one inner ASCII space and no outer spaces; reject extra lines/flags/shell/fences/quotes, bots/echo/edits/other authors/threads/projects. Production identity values stay OUTSIDE repository/tests; use synthetic examples only.
REQ-02: input envelope {channel,thread_ts,ts,user,text}, original timestamp strings, no inference from forwarded text. source_id nexus.project-control; keyed admission via Nexus public helper, not a duplicated ad-hoc POST builder. Ports injectable for tests; concrete lazy runtime connector must match public API agreed with chat-nexus. Coordination contract at external scratch/controllo-progetti-chat/contratto-nexus-implementazione.md when ready. Do not stop for permission; request root API alignment if contract differs.
REQ-03: bridge admits only through Nexus. Same event/retry gets same durable work item; changed revision conflicts. Different message_ts receives a new collection/reply even if source facts unchanged. No semantic notification suppression on interactive requests. Do not mark consumed before durable receipt is validated. An uncertain admission must not fall through to another coding-agent route or be lost when sweep marks advance: fail/raise safely so recovery revisits the same event/key. No new key on uncertain replies.
REQ-04: result read only from persisted work item {id,type=project_control,agent_role=project-control,source_id,external_id,revision,context:trusted original trigger/project, status, result:{payload:{schema_version:1,project,output,partial,collector_exit_code}}}. Validate identity, original routing and complete payload independently of collector text. pending/running => no terminal reply. done+exit0/2 valid => publish summary; exit2 requires partial=true and a visibly partial summary. failed/timeout => fixed safe failure summary, never raw errors/auth/stderr. All output <=12lines <=3500UTF8bytes with bold heading, bullet labels and final *Da fare per te:*; no table. No blind excerpts. Confirm precise schema with Nexus.
REQ-05: publisher uses existing slack_api.call and explicit original channel/thread/reply_to_ts. Existing thread_voice and reply ledger remain in path. No system_writer bypass, impersonation, forged TMUX session or new Slack client. Ambiguous delivery is reconciled by existing ledger, not blindly retried; do not treat queued/admitted as delivered. The collector never publishes or uses --write/--enqueue. A single pending message may be updated but no extra flood; simplest terminal-only response is acceptable.
REQ-06: recovery consumes only configured project_control work items through bounded existing-client reads, original routing from trusted binding/item context, no local store of application state. Provide process_event and tick/observe wiring usable from existing service callbacks. No direct adapter/collector process launched by this bridge. Nexus gate must ensure shared homelab capacity exists and is enabled, not capacity=None; bridge does not invent slots.
REQ-07: concrete integration is PREPARED ONLY. Exporter verifies exact caller hash, produces a review bundle into an explicit new external output directory, never changes runtime. One insertion into existing service.configure setup can install injected callbacks around listener.handle, slack_queue.sweep_row and an existing poll/tick callback. Cover ALL incoming paths before legacy tmux/inbox routing to avoid duplicate owners. On matched uncertain admission, abort the sweep before durable thread marks advance. Unknown message paths preserve existing behavior. No new listener/thread/loop. Fail closed on unsupported caller vectors. Preserve outside-patch bytes and supply rollback original+hashes and exact proposed commands; application is a separate CTO-approved operation, never an automatic deploy.
REQ-08: runtime config is non-secret TOML with enabled=false by default and exact binding/revision. Enable only through explicit config and expected revisions, with existing authenticated service client supplied; never read .env, auth stores, logs or secrets. A missing optional package/config while disabled does not cause live API/credentials access. Current Nexus integration is NOT assumed deployed. Tests never import or touch real runtime sources/auth.
REQ-09: TDD and synthetic regression tests: valid command, disabled, wrong author/thread/project, injection, duplicate admission, new message identical text, uncertain admission not lost, no legacy fallback on owned failure, malformed receipt, pending/done/failed, exit2 partial, output overflow/format, mismatched item binding, missing persistence, ambiguous publisher, restart/recovery, exact caller-export bytes/hash guards/no runtime mutation. Test concrete shim with synthetic listener/sweep/publisher and injectable Nexus ports. Root runs combined shadow proof once both repos are stable, no real HTTP writes or Slack.
REQ-10: preserve existing collector79tests, dependency/lock versions and source boundaries. Implement in this existing dedicated worktree (known prior collector changes belong to this task). No commit/PR/push, no runtime edits. Document limits and exact commands. All behavior must be reviewable without activating anything.

## File Manifest

- src/orchestra/project_control/slack_bridge.py
- src/orchestra/project_control/nexus_port.py
- src/orchestra/project_control/slack_runtime.py
- scripts/export_project_control_slack.py
- tests/unit/project_control/test_slack_bridge.py
- tests/unit/project_control/test_slack_runtime.py
- tests/unit/project_control/test_slack_export.py
- docs/specs/2026-11-25-project-control-slack-agent.md
- docs/guides/project-control-slack-agent.md
- docs/examples/project-control-binding.toml
- docs/codebase/INDEX.md
- docs/codebase/architecture.md
- docs/codebase/test.md

If real responsibility requires another bounded module, amend this manifest first and notify root. Source uses relative imports where necessary for byte-identical exported package use. No machine paths, actual Slack IDs, tokens or native runtime refs committed. Guide paths synthetic.

## Validation and gate

Use Python3.12 with existing frozen tool environment, no dependency installs. Existing usable env is the other Orchestra worktree board-orchestra-promote-9/.venv; always PYTHONPATH=src and PYTHONDONTWRITEBYTECODE=1. Run implementation readiness checker first. Observe new test failure then minimum code. Run only touched tests + collector + repository-boundary regression, Ruff format/lint and strict MyPy on touched sources. Return commands/results and data needed for single Sol review; do not run your own extra review rounds. Root coordinates chat-nexus and reviewer. Blocking findings after the one review are fixed and checked deterministically; no second review without CTO authorization. Activation remains off throughout.

## Integration decisions

The version 2 Nexus connector uses the public `ControlBinding`, `ControlConfig`,
`enqueue_control` and `read_control_result` interface. The immutable context is
flat and its original revision remains readable after command/config rotation
under the same trusted Slack binding. Recovery uses the existing role-filtered
list with limit 100 and reports a full result as incomplete. It has no cursor.

The export adds one call after `configure_buttons(listener)` in the existing
service. Composition happens at `listener.process_message`, the first callback
after the existing ACK, and at `slack_queue.sweep_row` and `listener.poll_dm`.
The runtime factory is fixed to the existing Nexus service-client factory and
is lazy on enable. A matching, unexpired ledger receipt confirms delivery
without another publisher request. Voice-blocked results, conflicting receipts
and results beyond the recoverable ledger window remain unconfirmed.
Activation and rollback are separate from the review bundle.
