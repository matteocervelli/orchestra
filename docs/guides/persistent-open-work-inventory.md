# Persistent open-work inventory guide

The collector prepares one deterministic Markdown view of work that can otherwise
remain split across repositories, forges, live lanes, and the CTO queue. It is
shipped inactive: do not install the sources, apply the routine adapter, edit the
Slack Canvas, or restart a service without explicit CTO GO.

## Repository inventory

Create the runtime-only file `scratch/lavori-aperti-repositories.json`; never
commit it because it contains machine-local paths.

```json
{
  "version": 1,
  "repositories": [
    {
      "name": "example",
      "path": "/absolute/path/to/repository",
      "base": "main",
      "forgejo": "owner/example",
      "github": "owner/example"
    }
  ]
}
```

`name`, `path`, and `base` are required. `path` must be absolute. Either forge
field may be omitted when the repository is not present on that forge. The
collector never discovers additional roots or owners implicitly.

## Prepared command

After the reviewed package and entrypoint are installed in the operational
Orchestra directory, a local-only run is:

```bash
python3 -B bin/lavori_aperti.py \
  --runtime-root . \
  --repository-config scratch/lavori-aperti-repositories.json
```

This writes `scratch/lavori-aperti.md` and the metadata-only audit JSONL. It does
not contact Slack without `--publish-canvas`.

Before enabling Canvas publication, create exactly one dedicated code block in
Canvas `F0CQR3R8DG8` whose only content is `orchestra-open-work-v1`. A human H2
heading named `Lavori aperti` may precede it, but remains outside the collector's
replace target. Resolve the code block once with `canvases.sections.lookup`,
verify it manually, and store its returned section ID as the only line in the
runtime-only file `scratch/lavori-aperti-canvas-section-id`. The collector
requires both the stable identity lookup and that exact operator-pinned section
ID to match, and fails closed otherwise. The publish command adds:

```bash
python3 -B bin/lavori_aperti.py \
  --runtime-root . \
  --repository-config scratch/lavori-aperti-repositories.json \
  --publish-canvas \
  --canvas-id F0CQR3R8DG8
```

Success is the emitted metadata event with `status=ok`; `canvas_changed=false`
means the digest readback matched the same dedicated section and proved that it
was already current.

## CTO-gated Sentinella activation

`deploy/adapters/lavori-aperti-routine.patch` is the only prepared schedule
change. From the operational Orchestra root, after explicit CTO GO:

1. confirm the reviewed collector sources and runtime-only repository inventory
   are installed;
2. confirm the unique Canvas code block and its pinned section-ID file;
3. run `git apply --check` with the adapter path and inspect the exact diff;
4. apply that same adapter once;
5. validate the existing `ruoli.yaml` through the installed
   `orchestra_routine_schema.load_routines` parser;
6. let the already-running Sentinella load the routine on its next sweep;
7. read back `scratch/lavori-aperti.md`, the latest metadata-only audit row, and
   the unique Canvas digest marker in that same pinned code block.

The routine expression is `*/30 * * * *`, under `ingegnere-sistema`, and invokes
the publish command above. Do not add a crontab, systemd timer/service, workflow,
or agent-owned recurring timer. No Sentinella restart is required because its
existing sweep reloads `ruoli.yaml`.

If the run fails, report only the source, exit code, and counts already exposed
by the collector. Never attach queue bodies, lane `.err` files, task text, customer
artifacts, or the audit/report corpus to the event.

## Rollback

With separate authorization, remove only the `lavori-aperti-30min` routine from
`ruoli.yaml` and validate the existing schema again. Leave the last Markdown
report and metadata audit in place for readback unless deletion is separately
approved. No timer or service cleanup is expected because none is created.
