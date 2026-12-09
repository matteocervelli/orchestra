# Changelog

All notable changes to Orchestra are documented here.

## [Unreleased]

### Fixed

- Reject Windows drive-qualified paths in stateless security envelope records.
- Avoid duplicate nonterminal Forgejo CI runs in the reusable pipeline.
- Enforce the ignored tracked-file policy across every tracked path, including
  force-added credential-like filenames.

- Dashboard export preserves explicit canonical card closure through aggregation,
  including curated text and provenance, without claiming deployment.

- Canonical `bin/` Slack sink routes releases to the approved default channel
  (with environment/config overrides), retries unavailable release channels once
  on Orchestra, and clears nightly recovery silently. Nightly resolves its runtime
  root outside the working directory; a service template preserves relay settings.
- Escape Slack control sequences in release text and fail visibly when nightly
  CI queries fail, preserving the existing alert state.

- Refresh automatic PR descriptions and their body digests when source text
  changes; recover previously missing sections while preserving curated fields.
- Inactive SOURCE recovers bounded authored descriptions from the exact primary
  PR after curation, marks absent evidence honestly and reports duplicate title
  details. The text layer stops partial outcomes inventing human asks while
  preserving lifecycle settlement and acquired descriptions before assembly dedupe.

- SOURCE author-derived titles reject recognizable token, opaque-run and email
  shapes before display. Curated titles retain precedence; this bounded filter
  does not provide general PII anonymization.
- Inactive SOURCE dashboard export pairs alias-merged needs with its author's
  intent marker, clearing stale metadata when an unmarked alias wins. Its narrow
  dedupe adapter remains a runtime-unaccepted candidate, separate from identity.

- Inactive SOURCE dashboard distinguishes exact-text author information from
  human requests and infers mockup approval from an explicit approval question;
  later questions, independent gates and recorded answers remain authoritative.
- SOURCE presentation reuses specific Italian task subjects without changing
  task identity inputs; failed technical work no longer creates a placeholder
  human question while explicit decisions and curated text remain authoritative.
- Inactive SOURCE ownership candidate preserves explicit source assignments and
  separates display projects from cited dependencies, mathematical terms and
  exclusions. Unidentified projects no longer default to Orchestra in that candidate.

### Added

- Inactive SOURCE R1 compact history publisher with preserved rich details/raw
  archive, 10 MiB preflight bounds and a separate narrow hash-bound review export.
- Inert legacy dashboard repository-alias companion with pinned Native helper
  generation, exact donor hashes and a standalone JavaScript behavior gate.
- Dedicated repository baseline with dual-forge flow and Forgejo-only CI.
- Reviewable launcher, Slack client, thread routing, and ledger reconciliation
  source extracted from the operational Orchestra directory.
- Runtime-state exclusion policy, guard tests, and synthetic boundary fixtures.
- Seed the reusable Orchestra workflow repository with dual-forge flow,
  Forgejo-only CI, reviewable launcher and Slack/ledger sources, documentation,
  tests, and synthetic boundary fixtures.

### Changed

- Reconcile the initial promotion changelog with the included implementation
  commits and current Nexus dependency status.
