# Lane consumption

The observation module runs on caller-supplied captures. Dispatch and closure
have no dependency on this module. The operational launcher and its
`cleanup_hooks record-exit` adapter live outside the repository. The shell
source extraction in this repository is inert.

## Capture contract

| Metric or source | Required evidence |
| --- | --- |
| Duration, all runtimes | The launcher's adjacent `wall=<seconds>` and `EXIT=<code>` lines. Failed lane exits count. The PID file's start ticks identify a process. Duration comes from the launcher trailer and is converted from seconds to minutes. |
| Codex exec JSON | `turn.completed` events with explicit nonnegative integer `input_tokens` and `output_tokens`. Add completed turns. Cached input and reasoning are already included in their corresponding totals. A complete capture ends with `turn.completed`. |
| Claude stream JSON | Terminal `result.usage` with explicit `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, and `cache_read_input_tokens`. Add these four counters once. Intermediate messages do not contribute. |
| Pi print mode and unknown runtimes | The launcher emits text for Pi. Token coverage is unavailable for these captures. |

The runtime launcher source establishes the capture modes and writes the trailer
before the closure hook. Nexus's Orchestra runner source and its unit fixtures
establish the Codex and Claude event formats. Its usage normalizer establishes
the relationship between the primary and cached or reasoning counters. These
contracts were checked against local source and exercised with synthetic data.

An external adapter supplies a snapshot of a finished run, the effective
provider after any fallback, a stable run key and the managed area from
orchestration metadata. Keep one row per run key when aggregating. Capture files
can be reused under the same slug, so the caller must bind both streams to the
same run before observing it. This module does not resolve runtime paths.

Invoke `observe_lane` separately from dispatch and exit recording, using
read-only binary streams. Pass `None` if a capture cannot be opened. Stream read
errors and incomplete usage produce missing metrics independently. For a runtime
adoption, collect from a separate process or report job after exit recording.
Only emit the returned metrics and coverage counts.

`aggregate_by_area` reports total lanes, lanes with a duration, lanes with
attested tokens, and the corresponding observed sums. An area with zero
measurements for a metric has a null sum. An explicitly measured zero counts
toward coverage. No measurement controls eligibility, approval or closure.

## Synthetic verification

Run `PYTHONPATH=src python -m pytest -q tests/unit/test_lane_consumption.py`.
The fixtures exercise the launcher trailer, distinct provider contracts,
missing and unreadable evidence, and aggregation with partial coverage.

## Producer manifest

The versioned launcher can publish a manifest for a finished lane when the
orchestrator supplies both `ORCHESTRA_LANE_AREA` and `ORCHESTRA_H6_INBOX`.
The area is a managed identifier supplied by the dispatcher. The launcher
records the provider it actually dispatches. A disabled or incomplete
configuration keeps the ordinary lane path.

`scripts/lane_manifest.py begin` allocates a unique run key and a private
stdout file before the provider starts. The customary slug log links to
that file for live viewing. The provider writes directly to the unique file,
so reusing the slug switches the live link without changing the prior
capture. The publisher records the capture device and inode at allocation
and includes the complete identity at exit. Pi has no event identity in
the manifest.

The launcher writes the adjacent `wall` and `EXIT` trailer, then attempts
the manifest publication in a detached process. The JSON file is visible
in the private inbox only after all contents are written. A duplicate
with identical metadata is idempotent, and an incompatible duplicate
leaves the first manifest intact. The exit code of the lane and pane
closure are independent of publication success.

The launcher extraction is versioned here. Installing its adapter and
connecting the dispatcher area to the operational launcher are separate
deployment steps. Until that adoption, legacy lanes do not publish
manifests. The reporting timer is a separate installation and remains
disabled until explicitly enabled.

## Collector runtime

Install `src/orchestra/{__init__,collect,lane_consumption}.py` from the
approved main revision under `~/.local/lib/orchestra/h6/orchestra/`.
Install the user timer and render its paired service from `deploy/systemd/`.
Replace `@H6_CAPTURE_ROOT@` with the absolute `.h6-captures` path used by
the local launcher. Verify the rendered units together before installation.
The service reads the manifest inbox under the user's systemd state directory
and writes `orchestra/h6/report.json` there. Create the `orchestra/h6` and
`orchestra/h6/inbox` directories with mode `0700` before the first run.

After installation, run `systemctl --user daemon-reload` and verify
`systemctl --user is-enabled orchestra-h6.timer` reports `disabled`.
To stop collection after activation, run
`systemctl --user disable --now orchestra-h6.timer` followed by
`systemctl --user stop orchestra-h6.service`.

The synthetic smoke test invokes the versioned producer and collector through
their normal command-line entry points. Run it with
`uv run --frozen pytest -q -rs tests/unit/test_lane_collector.py`. Forgejo
also verifies the rendered service and timer with `systemd-analyze` in CI.
