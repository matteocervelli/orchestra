# Dashboard producer

These helpers keep card text and provenance consistent without changing the
dispatcher, approval state or open questions. They are source for an external
runtime consumer; importing the package never starts services or discovers a
runtime directory. See the [repository boundary](../../README.md#runtime-boundary)
and the [implementation contract](../specs/2026-10-27-dashboard-card-producer.md).

## Prepare compact history for review

The inactive R1 history publisher keeps the raw terminal archive and complete
stamped details, and adds `work-items-history-index.json` for compact history
lists. It restores all 22 present compatibility fields and hidden/hide values
after the existing bounded projection; it preserves full asks, steps and their
order. Missing or nonboolean terminal `your_call` is rejected rather than inferred.

Use Python 3.12 and isolated static donor copies matching the reviewed relative
hash vector in [provenance](../provenance/dashboard-history-publisher-r1-20261104.json):

```sh
uv run python scripts/export_dashboard_history.py \
  --donor "$isolated_donor_copy" --output "$new_review_bundle"
```

The output directory must be new and outside the donor copy. The export binds
the caller and its existing quality dependency, requires the new history helper
to be absent, and emits only the adapted caller, canonical history helper,
manifest and patch. Its only caller changes are `publish` and one import; it
preserves identity, curation, build and main. The broad producer exporter is not
the R1 composition path. Python 3.12 is required for the reviewed AST pins.

Before any directory creation or artifact write, the ordinary publisher validates
generation, statuses, safe unique/disjoint IDs, public/detail membership, stamps
and projected summary parity. Each fully stamped detail and the single index
must fit 10 MiB inclusive in compact UTF-8 JSON; cap+1 and nonfinite JSON fail.
This finite index does not introduce partitioning or cleanup. Existing files
are never deleted. Writes remain atomic per file and ordered detail → raw
archive → quality → index → active; a write failure leaves the active board at
its previous generation, without promising a transaction across all files.

This command creates a review bundle only. Development and review do not
authorize runtime application, migration, merge or deployment. See the
[SOURCE contract](../specs/2026-11-04-dashboard-history-publisher-r1.md).

## Author a new task

Supply a specific Italian title describing the subject and intended change.
Before the already-authorized spawn, invoke the installed helper with literal
arguments and the explicit runtime root:

```sh
python3 bin/dashboard-producer-title.py --root "$runtime_root" \
  --item "$task_slug" --title-it "$task_title" --phase start
```

The caller must stop that new launch if validation fails. The helper prints
`written` or `preserved`; its output is text, not JSON. It locks the notes file
for the whole transaction, fills only a missing title, and preserves an existing
nonblank `title_it` or `title` and all other note fields. Do not use a task slug,
model name or generic fallback as the title.

Ensure the actual child prompt or task explicitly requires reading COMMON.
At delivery, call the same helper with `--phase complete` and the same task ID.
This validates metadata; it neither proves successful implementation nor changes
approval or completion state. Do not modify already-running tasks to manufacture
adoption evidence. Confirm real caller adoption with new-task receipts; the
presence of this CLI alone does not provide universal prevention.

## Declare the task's primary subject

Place exactly one metadata block immediately after the task heading, with only
blank lines in between. Do not supply `source` or `validation`: the reader assigns
origin. For a local review, name the actual artifact being reviewed. This example
refers to the existing producer contract in this repository:

````markdown
# Rivedere il contratto del produttore delle card

```json orchestra-task-meta
{"schema":"orchestra-task-meta/v1","work_provenance":{"kind":"local_artifact_review","subject":{"repo":"orchestra","artifact":"docs/specs/2026-10-27-dashboard-card-producer.md"},"relation":"primary"}}
```
````

Use that role only when the primary deliverable is this artifact review. Do not
relabel integration work to suppress a missing-PR warning. Classification does
not certify review, merge, delivery or an independent approval.

For primary integration, first obtain a current, checked PR receipt with exact
host, owner/repository, integer number and matching URL. The following builds the
same accepted task block from that verified object, without inventing a PR:

```python
import json

from orchestra.dashboard.provenance import parse_task_provenance, qualified_pr

# canonical_repo and verified_primary come from the checked receipt.
primary = qualified_pr(verified_primary, canonical_repo)
if primary is None:
    raise ValueError("Receipt does not match the configured repository authority")
metadata = {
    "schema": "orchestra-task-meta/v1",
    "work_provenance": {
        "kind": "primary_integration",
        "subject": {"repo": canonical_repo, "pr": primary},
        "relation": "primary",
    },
}
task_text = (
    "# Integrare la correzione dei titoli delle card\n\n```json orchestra-task-meta\n"
    + json.dumps(metadata, ensure_ascii=False)
    + "\n```\n"
)
_, errors = parse_task_provenance(task_text)
if errors:
    raise ValueError(errors)
```

The qualifier validates shape and the explicit configured owner/project list; it
does not fetch a repository or prove PR existence, approval or completion. A
Forgejo repository under another namespace is a separate relationship requiring
its own verified scope; this registry does not rewrite or authorize that owner.
Display aliases and bare task/card numbers remain insufficient primary evidence.

## Preserve curated text

An explicit `Dropped` on the canonical card closes grouped work, including work
already at Integration/Main. Its curated fields and provenance survive note
aggregation. A dropped alias does not close the canonical card; running children
still prevent a closure override. Closure does not attest production deployment.

Nonblank note titles win even without `pin`. For other text keys, a value present
in both the note and `edited_fields` wins over an older child report. Fields not
explicitly edited retain the existing card/pin precedence. An edited empty value
removes stale child text, then the ordinary title/status fallback can fill the
projected field; the final projection need not remain an empty string.

Normal heading parentheses are preserved. Only the exact legacy wrapper
`# Task: filename-slug (goal)` extracts its goal, keeping inner parentheses.
A different slug does not establish that wrapper.

For an uncurated task card, the presentation layer can reuse a bounded Italian
author heading or an explicit `Obiettivo`, `Scopo` or `Consegna corrente` section,
including inline labels. It leaves the original task goal/header/text intact for
identity and ownership. Conflicting subjects, English-only headings, operational
instructions and unsafe path/command text retain the quality finding; this is
not universal title prevention or a translation service. Explicit curated titles
remain authoritative.

Before and after stripping author prefixes, recovery rejects token-like `ghp_`/`sk-`
values with at least 8 suffix characters, `AKIA` plus 16 alphanumeric characters,
contiguous hexadecimal runs of at least 24 characters, opaque base64/URL-safe runs of at
least 40 characters, and email shapes without a fixed domain suffix list.
These conservative presentation thresholds can reject legitimate long strings
and do not provide general secret or PII anonymization. Curated `title_it` and
`title` precedence is unchanged.

This title recovery is limited to task sources. Uncurated PR/issue titles keep
their existing fallback and quality finding. The changed canonical `text.py`
requires a fresh core export; the historical applied-delta export accepts only
`sources.py` changes and correctly rejects this contribution.

A failed technical child alone does not create a human question. Concrete note
or child questions, decisions, manual needs and legacy human-status overrides
remain visible; an explicit empty note ask override remains authoritative. This
does not change lifecycle status or declare the failed work complete.
Explicit ask rows retain their order and answer ownership, including kind/link
rows without question text. Only the needs-derived technical-failure placeholder
is retired, before question normalization; explicit rows are never filtered.

To distinguish an authored result from a human request, put `needs_intent`
beside the `needs` field in the same note or child card:

```json
{
  "needs": "Candidata respinta; il riesame resta a carico dell'agente.",
  "needs_intent": {
    "kind": "information",
    "text": "Candidata respinta; il riesame resta a carico dell'agente."
  }
}
```

Only `kind` (`information` or `request`) and a nonblank string `text` are
accepted. Unknown keys, wrong types, missing fields and a stale text match
preserve legacy request behavior. Curation selects this metadata from the same
source that supplied `needs`, including pin and `edited_fields`; a winning
source without metadata does not inherit a losing source's declaration.
`information` removes only the question derived from that exact needs text and
the generated asking fallback. Explicit asks, decisions, answer ownership and
independent PR `needs-human` / triage gates remain; those gates receive their
existing concrete request text. A changed needs string or a later explicit ask
can open a new question without clearing the old marker. The declaration
neither answers a question nor changes lifecycle state. Do not persist `ask: []`
to hide an informational result.

Mockup approval inference uses the question, never its recommendation. It
recognizes sentence-start requests such as `Approvi il nuovo mockup?`, including
a request after a sentence rejecting an older candidate. It accepts only the
listed approval/confirmation/acceptance/validation verbs and a direct mockup
object, within 2000 characters and at most 16 sentence fragments. Other wording
stays an answerable `decide`; supply an explicit `kind` for unsupported phrasing.
Explicit ask kinds and decision calls retain priority. This is a conservative
request classifier, not an attestation that the proposal was accepted.

The inert core exporter now binds `wi_fields.py` and re-exports its classifier
and constants from canonical SOURCE. An ask-capable caller without that pinned
donor, or a missing/duplicate classifier binding, fails before bundle output.
Existing answer, gate and page helpers remain in that adapter. Use a fresh core
export with the complete reviewed before vector; the historical sources-only
applied-delta path does not admit this change. Existing unmarked rejection
notes require their author/root to adopt the metadata. SOURCE tests alone do not
clear the currently reported human-card errors or authorize a runtime apply.

`duplicate_ask_id` reports a nonempty ID repeated among open asks. It retains all
asks, does not answer them, and excludes already-answered entries from that check.

## Interpret quality evidence

A local artifact review can omit a primary PR only with valid task/note
classification and no contradictory evidence. A child report cannot declare
itself trusted; a present but invalid declaration keeps the warning. Structural
success does not prove that approvals or requests are current. A merge alone
does not satisfy an independent visual or activation request.

Published details bind the exact item ID, microsecond generation and public-board
digest. Missing, stale or mismatched detail evidence cannot grant an exemption.
Board state and asks remain authoritative. Consumers must accept the existing
timestamp field with fractional seconds.

## Compose a reviewed update

The exporter requires an explicit donor root and new output directory. It checks
the pinned donor hashes, exports the canonical package byte-for-byte and produces
an exact patch plus before/after hashes. It never applies the patch. When updating
an already-applied bundle, use `--against-applied-bundle` and hand off `delta.diff`,
not the original donor-before patch. Recheck every target hash before and after
the runtime owner's application; drift requires reconciliation, not a blind fix.

Validate generated adapters as well as canonical source: the consumer Ruff check
must add no findings. The existing `E741` on `wi_common.O` remains a disclosed
legacy finding, not a globally suppressed rule. Explicit re-exports preserve the
consumer API. Verify served curated fields and legacy task headings afterwards.

The default core does not replace identity/collapse adapters. Their optional
candidate requires a separate identity dry run and proof that old exact-ID links,
asks, steps, priority and answers survive; retaining aliases alone is insufficient.
Verify the whole assembly → note merge → exact-ID consumer path: grouping tests
alone do not prove that an upstream assembly retained a historical curated ID or
its note/pin. The identity candidate remains blocked on that integration proof.
The operational identity compatibility audit reproduced a loss before collapse;
a positive check on already-collapsed cards cannot replace that baseline. A next
review needs an authorized, sanitized pre-collapse capsule with extracted cards
only (never session logs) and baseline/candidate ask, step and route comparisons.
Launcher lifecycle hooks and real caller adoption also remain separate from a
rendering update. No bundle or draft PR authorizes merge, deploy or cutover.

## Validate a source revision

Shared CI checks Vulture at confidence 80, Radon grade B or below (including
closures), and Python 3.12 unit tests with at least 80% branch-aware coverage.
Tests distinguish text fallback, explicit choices, qualified references and bound
detail enrichment; a structural pass still does not establish semantic freshness.

A source refactor does not rewrite an installed runtime package. Previously
reviewed runtime composition remains a separate snapshot with its own hashes;
source CI or PR approval does not authorize a new runtime export/application.


### Explicit historical ownership (F1 SOURCE milestone)

The inert canonical `groups` and `collapse` APIs accept keyword-only
`historical_bindings`. Omit it to retain the previous API behavior. Pass an
explicit sequence (including `[]`) to preserve new raw IDs and apply only
reviewed source ownership, for example:

```python
bindings = [
    {"kind": "task", "key": "employee-task", "owner": "opaque-old-card"},
    {"kind": "pr", "key": verified_primary_url, "owner": "opaque-pr-card"},
]
mapping, identities = groups(items, notes, tasks, pr_issues,
                             historical_bindings=bindings)
```

`verified_primary_url` must be the exact qualified source PR URL with verified
host/owner/repository/number. These records come from a coherent previous public
snapshot supplied by the caller; task prose, bare numbers and dependencies do
not establish ownership. The package never loads bindings itself. Same-source
multiple owners, unrelated target collisions, conflicting primary/protected
values or aliases reaching another curated owner raise
`HistoricalBindingConflict` before assembly mutation. The exception exposes
`reason`, `source` and `owners`; callers must retain that diagnostic and block
activation rather than catch it and fall back to inference. Different published
owners remain separate even with the same PR, and an absent raw target is created
so its historical note and exact-ID link remain reachable.

This SOURCE milestone does not activate identity, wire a runtime caller, migrate
notes, normalize repository filters or project qualified result metadata. The
bounded frozen Nexus replay proves324/207 ownership and note reachability only.
Full same-generation pre-collapse child-card/ask/step/flag and live/archive action
compatibility still require a separately reviewed sanitized capsule. The M3
capture source is implemented as an explicit, one-shot diagnostic candidate;
the normal exporter leaves it OFF and no live hook is installed.

## Explicit shadow handoff (SOURCE only)

The default exporter does not wire the observer. `shadow_adapter` prepares an
explicit dormant transformation of a reviewed already-core caller, including
its existing main. Applying or invoking that caller requires ROOT's separate
hash, ownership and one-run approval; this Source API is not activation.

`main(shadow_request=None, shadow_prior=None, shadow_witness=None)` keeps the
normal CLI OFF. True/False are invalid requests, not flags. `--check` never
creates an observer or consumes a request. There is no requestfile/env watcher
or boolean CLI switch. In a requested run, the same observer reaches build and
publish, actual loaded profile admission happens after consume at the real
asm/ctx boundary, baseline/publish each run once, and main returns the original
seal CommitResult privately. Capture does not replace normal producer output.

ROOT supplies two complete verified preceding public publications and their
byte lengths/SHA plus canonical board digest. `project_prior_publications`
projects only ownership metadata to PriorBindingInput; it does not read files,
verify byte claims or create a witness. ROOT constructs PriorWitness referencing
that exact object after its independent verification. Missing slugs, unknown or
conflicting owners, foreign PRs, stale/incomplete prior and forbidden fields
block; current expected output, pr_no/links/children are not surrogate authority.
Known rich fields are ignored without reading their values; this metadata
projection does not claim that a rich postgraph or consumer has been replayed.

Keep the first actual CommitResult in the same process. Only COMMITTED with its
original capability may enter `read_receipt(request.directory,result.receipt)`;
JSON or dataclasses.replace without that capability is rejected. A shallow copy
that retains it is not promised rejection. NOT_COMMITTED/COMMIT_UNKNOWN never
become PASS from file presence; no retry, overwrite or cleanup. Generation and
digest come from the successful final publish. Shared metadata must first pass
ROOT's local schema/privacy scan. No roots, report/tasktext, secrets or native
paths are emitted. See the [M4 amendment](../specs/2026-10-27-dashboard-shadow-m3s.md).

## Collector helpers in the composed source package

The closed producer package includes `collector_caller.py`,
`collector_checkpoint.py` and the four dormant capture modules, bringing its
explicit inventory to 30 files (29 Python modules plus the shadow pin JSON). Their
Phase A implementation prepares bounded coverage and checkpoint results through
injected callbacks. Ordinary storage callback failures return fixed error codes;
cancellation remains propagated, and booleans cannot masquerade as timestamps.

This packages the helpers without wiring the operational caller. Phase B still
requires the real caller budget, atomic storage contract, coverage and consumer
proofs. The global budget of 25 requests, collector allowance of at most 20 and
reserve of 5 are unchanged. Shadow capture remains default OFF; SOURCE
persistence does not authorize runtime installation or activation.

## Dormant diagnostic capture candidate

`--include-capture-candidate` rewrites only the emitted SOURCE caller. It passes
an explicitly supplied handle before collapse and, after every ordinary write
succeeds, seals against the normalized live rows actually stored in the final
public projection. The default remains `False`; no request discovery, provider
call, runtime installation, retry or cleanup is added. A committed capsule is
partial diagnostic evidence, not proof of replay completeness.

The capture reader accepts only the caller-retained typed receipt and verifies
nonce, filename, digest, byte count, device, inode, ownership and mode through
no-follow file descriptors. Oversized containers fail with `overflow`; malformed
or inconsistent issue/repository references fail closed before persistence.


### Inactive alias intent export candidate (2026-10-30)

Normal SOURCE export now includes `bin/wi_dedupe.py` with only its reviewed
`merge_notes` function adapted and an import of canonical
`curation.select_needs_intent`. The function's entire Python 3.12 AST (name,
signature, guards, alias ordering and merge operations) must match the reviewed
fingerprint; a changed donor fails export before bundle creation. This is not a
full-module canonical replacement. All other donor symbols remain intact.

Each scalar `needs` winner also selects or clears its own intent metadata,
including when two aliases supply exactly the same text. A marker-only alias,
a skipped migrated alias, or a superseded note cannot supply metadata for another
source's text. Existing target priority, asks, step routes, flags and ordering
remain governed by the donor merge. The existing exact-text classifier still
validates the selected marker against the final text.

The manifest explicitly records `dedupe_intent_candidate` with
`runtime_accepted: false`, and only `bin/wi_identity.py` remains deferred in normal
export. Identity opt-in is unnecessary and remains separate. Export output is
inert: the frozen runtime composition has no exception or apply authorization
from this SOURCE change. Any runtime use requires a separately reviewed manifest
and protected-file decision. Provenance records this candidate surface and the current canonical curation hash;
historical donor and shadow pins remain unchanged and do not attest acceptance.

The old applied-bundle mode cannot extend a prior inventory that excluded dedupe.
It raises `DedupeInventoryTransitionError` naming the dedupe candidate and the
required separately reviewed six-file composition with a fresh before vector.
It emits no delta artifacts and does not extend the existing five-file freeze.
Missing/unbound dedupe donors raise `MissingDedupeDonorError` before output;
ownership vectors also require this effective rewritten donor.

Python 3.12 is required for the reviewed AST fingerprint; other Python minor
versions fail with an explicit diagnostic. Fixture provenance binds the selected
source function AST and fixture bytes to the reviewed donor hash.

The new global selector lookup changes shadow callback dependencies. Any future
shadow admission needs separately reviewed callback/dependency pins; existing
pins remain unchanged and shadow stays OFF. Canonical curation pins and the
`_apply_text_fields` / `_apply_edited_text` selector dependencies also need
separate review; the drift began with human-intent and includes this rename.
This repair cannot reconstruct the
provenance of mismatched needs/intent pairs already persisted by older merges:
a migrated canonical target remains its own editable source. Do not silently
migrate legacy notes or infer a marker's original author from matching text.
If an explicitly authorized future migration rewrites a target, invalid marker
schemas are sanitized by the canonical selector; assess those records separately.

The CLI builds its full candidate output before checking an applied-bundle delta.
A rejected old inventory can therefore leave a full candidate directory, although
no delta artifacts are written. Never use that directory as an accepted delta.
Inventory transition diagnostics do not replace comparison of the entire target
set: other additions or removals may coexist with the new dedupe candidate.


## Grounded PR descriptions (inactive SOURCE)

`export_dashboard_semantic.py --donor <isolated-copy> --output <new-bundle>`
prepares four files for review against the explicit current before vector. For
`--variant planned_r1`, the donor copy must already contain the separately
reviewed R1 caller and history helper. Neither form applies its output.

The caller retains its acquired PR list before existing assembly last-wins
deduplication and passes that original list through defaulted `Ctx.source_prs`
into `fill_text` after curation. Provider calls/order and assembly selection stay
unchanged. Body-absent matching rows supply no description evidence; they do not
shadow a valid body. Identical acquired bodies remain usable; differing raw body
bytes (including line-ending differences) conflict and reject. Comparison of one
real search/release body pair remains a preactivation check; this SOURCE task
authorizes no new fetch. Identity/head conflicts still reject. Only blank or
exact primary-PR title fallback fields may use authored H2 Problem/Problema and
Solution/Soluzione (preferred) or Summary sections. The source must match exact
qualified URL, owner/repository, number and any supplied heads. Conflicts fail
closed. Bodies are limited to 64 KiB UTF-8 and sections to 1200 characters;
oversized, conflicting, fenced-code, HTML, control/bidi or recognized sensitive
sections are rejected without truncation or raw-body export. This filter is
bounded and does not claim general secret/PII detection. Generic token keys in
YAML/equal assignments and quoted credential keys are included in that finite
filter, including the exact secret_key/secret-key keyword family. Arbitrary
credential-word suffixes are not rejected by that keyword branch. Canonical
app-ratio/app-himalaia project keys and the observed release body field are
documented in provenance; repository qualification remains strict.

Recovered text explicitly says it is the PR author's description. It supplies
no delivery or deployment proof and performs no translation. Curated and edited
fields stay authoritative, including existing ordinary fallback behavior after
an explicit empty edit. Without evidence, blank fields keep ordinary fallbacks;
only exact technical-title fields receive an honest placeholder and read-only
finding. `source_prs=None` preserves ordinary unwired caller behavior; an explicit
empty list means recovery is wired without usable evidence. An explicitly empty
Solution section remains authoritative over Summary. Even one exact technical
field receives a finding; existing severity applies (error for human cards,
warning otherwise). Exact-title detection intentionally does not match
clipped titles or a problem title augmented with triage prose.

`description_provenance` binds each recovered field to its selected text hash,
exact qualified primary URL and source-body hash. It is producer-only metadata:
the current consumer preserves the text but ignores this provenance. It is
separate from work-provenance and never grants approval or lifecycle authority.
The status/settle source stays byte-identical. After lifecycle settlement, the
text layer suppresses only the generated question for a partial Backlog outcome
with empty needs and no independent or explicit request. Curated closures,
authored requests, independent signals and legacy overrides remain visible; the
existing `Orchestra:` finding still does not suppress any question.

The static acquisition fixture pins the observed body/repository field requests
and merged bodyless-row shape; synthetic probes exercise it without provider
calls. Both donor vectors also bind the complete copied wi_sources.py,
wi_health.py and wi_release_links.py bytes against their inspected source hashes;
omission or drift rejects before output. Current/R1 vectors contain 15/16 files;
the output still contains four. Fixture byte/AST pins and output preservation
checks are enforced before export. Adding Ctx.source_prs invalidates dormant
closed shadow schema/callable pins: shadow remains OFF pending separately
reviewed profile/schema updates.

Automatically recovered PR descriptions refresh from the current primary body on
each fill. Missing-section placeholders remain eligible for later recovery; removed
sections lose their automatic text and provenance. Curated or manually edited fields
remain authoritative.
