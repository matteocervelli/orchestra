# Controllo Ratio from Slack

A reply containing `controllo ratio` in the configured Ratio thread admits an
interactive request through Nexus. The existing Slack service intercepts the
raw event before routing it to tmux or the inbox. The command must be exactly `controllo ratio`: lowercase, one ASCII space,
no leading or trailing spaces. Other text does not admit a control request. Both Slack timestamps retain their original strings.
Nexus gives the same work item to a retry of the same reply. A new reply creates
a separate request even if the collected evidence is unchanged.

The bridge is disabled if its external TOML is missing or `enabled = false`.
Use the [synthetic binding example](../examples/project-control-binding.toml)
to prepare `scratch/slack/project-control-binding.toml` beneath the service
root. An enabled binding requires the exact user, channel, thread, project,
collector revision, collector config SHA-256 and absolute collector paths.
The existing Nexus environment configures the service's authenticated client.
A missing client or incompatible Nexus package prevents enabled startup.

## Recovery and delivery

After the socket ACK, the first message callback checks admission before legacy
routing. The existing sweep calls the same bridge. An uncertain or malformed
admission aborts the sweep before it writes thread marks. The next sweep can
observe the original message under the same key, within the existing Slack
history and thread-fetch limits.

On the existing poll callback, the bridge scans one bounded list of up to 100
work items with the configured role. It validates origin, project, binding,
original timestamp and revision against persisted context, then reads each
candidate through the Nexus result helper. A full list is reported incomplete
because this Atrium endpoint has no cursor. Results outside that list may
require operator reconciliation. Pending and running items wait. A finished
item gets a validated terminal summary, partial results have a visible marker
and execution failures get fixed text.

The existing Slack publisher receives the original channel, thread and
`reply_to_ts`. The bridge checks the receipt for this reply and the current
thread voice before entering the publisher. The publisher still applies its own
voice check, and the existing ledger owns retry and reconciliation. Conflicting
or unreadable receipts and voice-blocked results remain unconfirmed. The bridge
will not submit a new publication after the original Slack message reaches
the ledger's retention window minus 120 seconds. A matching unexpired receipt
can still confirm delivery. The bound is based on the event timestamp to prevent
a late resend after receipt expiry. Deferred or incomplete observations report
counts through the service's existing log callback.

## Prepare a review bundle

Run these commands from the Orchestra worktree with example paths replaced by
the approved local paths. Take the caller hash from the reviewed source
inventory. The export takes a static source copy outside the runtime tree and
creates a new external directory. It preserves all caller bytes except the
insertion between button configuration and socket creation.

```bash
orchestra_runtime=/srv/example/orchestra
bundle=/var/tmp/example-control-slack-review
reviewed_caller_sha256='<reviewed SHA-256>'
static_source=$(mktemp -d)
cp -- "$orchestra_runtime/bin/orchestra_slack_service.py" "$static_source/service.py"
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python3.12 scripts/export_project_control_slack.py \
  --caller-copy "$static_source/service.py" \
  --expected-sha256 "$reviewed_caller_sha256" \
  --runtime-root "$orchestra_runtime" \
  --output "$bundle"
(cd "$bundle" && sha256sum -c SHA256SUMS)
```

Review `service.patch`, the manifest and the byte-identical exported package.
Compare the runtime listener, queue, publisher, reply ledger and thread voice
hashes with the approved inventory before applying. The exporter checks the
caller hash and the setup, sweep and poll sites. It produces the proposal and
original caller under `proposed/` and `rollback/` respectively.

## Proposed application and rollback

Application requires explicit approval and an attestation of the pinned Nexus
build, the active process role, shared homelab capacity, collector hash and
revision, authenticated service client and permitted thread voice. The default
pilot binding stays disabled until those checks pass. The commands below are
for the operator who receives that approval. Use the unit name from the
running-component inventory.

```bash
slack_unit=example-slack.service
caller=bin/orchestra_slack_service.py
package=bin/orchestra_project_control
(
  set -eu
  cd "$bundle"
  sha256sum -c SHA256SUMS
  cmp -- "rollback/$caller" "$orchestra_runtime/$caller"
  test ! -e "$orchestra_runtime/$package"
  test ! -L "$orchestra_runtime/$package"
  stage=$(mktemp -d "$orchestra_runtime/bin/.project-control-slack.XXXXXXXX")
  cp -a -- "proposed/$package" "$stage/orchestra_project_control"
  install -m "$(stat -c '%a' "$orchestra_runtime/$caller")" \
    "proposed/$caller" "$stage/orchestra_slack_service.py"
  mv -T -- "$stage/orchestra_project_control" "$orchestra_runtime/$package"
  mv -T -- "$stage/orchestra_slack_service.py" "$orchestra_runtime/$caller"
  rmdir -- "$stage"
  systemctl --user restart "$slack_unit"
  systemctl --user is-active "$slack_unit"
)
```

Rollback restores the original caller after checking the exact proposed bytes.
It leaves the unused package in place for inspection. Keep the external
binding disabled before any later reapplication.

```bash
(
  set -eu
  cd "$bundle"
  sha256sum -c SHA256SUMS
  cmp -- "proposed/$caller" "$orchestra_runtime/$caller"
  stage=$(mktemp -d "$orchestra_runtime/bin/.project-control-slack-rollback.XXXXXXXX")
  install -m "$(stat -c '%a' "$orchestra_runtime/$caller")" \
    "rollback/$caller" "$stage/orchestra_slack_service.py"
  mv -T -- "$stage/orchestra_slack_service.py" "$orchestra_runtime/$caller"
  rmdir -- "$stage"
  systemctl --user restart "$slack_unit"
  systemctl --user is-active "$slack_unit"
)
```

## Synthetic verification

```bash
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python3.12 -m pytest -q \
  tests/unit/project_control tests/unit/test_repository_boundary.py
```

The tests use fake transports, copied-shape callback stubs and invented Slack
bindings. The operator approval and runtime readiness checks remain separate
from these tests.
