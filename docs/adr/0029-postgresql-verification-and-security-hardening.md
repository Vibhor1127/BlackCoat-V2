# ADR 0029 — PostgreSQL verification, concurrency and acquisition/import hardening

## Status

Accepted — 16 December 2026.

## Context

A real PostgreSQL verification pass was outstanding, a concurrent argument
review path could leave an approved argument live after contrary authority was
linked, and the financial import and judgment acquisition paths needed focused
security hardening.

## Decision

### PostgreSQL and migration verification

- Local PostgreSQL 17.12 with pgvector 1.0.0 was verified through the isolated
  `blackcoat_test` and `blackcoat_vec` databases. The earlier WSL port-forward
  issue was a keepalive problem, not a schema problem.
- Alembic has one head chain: `20261216_0020 -> 20261216_0021 -> 20261216_0022`.
  No duplicate `0021` revision exists. The verifier checks a clean upgrade,
  downgrade to base, re-upgrade, schema drift, and upgrade from `0020` with
  existing data preserved.
- `review_argument` locks the matter row and a contrary-authority link or
  adverse assessment demotes an approved argument through
  `_invalidate_argument_approval`, with an audit event. New Income Tax/GST runs
  and confirmed financial imports call broad approval invalidation so dependent
  workflow approvals are withdrawn.

### Security hardening

- Judgment acquisition validates every redirect destination before connecting
  (`_ValidatedRedirectHandler`), restricts official URLs to HTTPS port 443 and
  the allowlist, and keeps unscanned or scanner-unavailable imports in
  `quarantined_scanner_unavailable` state. Quarantined versions cannot be
  approved, downloaded or reviewed; passage `source_authenticated` is false.
- Financial spreadsheets enforce ZIP member limits, per-member and total
  decompressed-size limits, shared-string caps, row/column caps and CSV
  `strict=True`; malformed CSV and oversized inputs return validation errors.
- CSV exports guard formula-leading cells through the exported `csvCell`
  helper.
- Existing cross-matter isolation and professional-authority checks remain
  enforced on every route.

## Consequences

Migration 0022 adds report reviews and drafting tables and is verified on both
SQLite and real PostgreSQL. Quarantine is a first-class review blocker rather
than a warning. Regression tests cover the concurrency race, import limits,
redirect/port SSRF checks, quarantine blocks and CSV formula guarding.
