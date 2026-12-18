# ADR 0034 — Applicability labels, governed exports, evaluation workspace and hardening

Status: Accepted
Date: 2026-12-18

## Context

Retrieval similarity is not legal applicability. Earlier retrieval benchmarks showed that
misleading or off-point authorities can appear near the top of lexical results. Draft output
also needs a controlled export path, professional evaluation must capture advocate scoring
without starting training, and the audit, MFA, retention and legal-corpus review records need
verifiable provenance. Synthetic/public data only; PostgreSQL remains authoritative; lexical
retrieval stays the default.

## Decision

1. **Applicability is a deterministic rule layer, not a classifier.** `backend/blackcoat/applicability.py`
   derives metadata from governed passage hits and classifies candidates as soft labels
   (`eligible`, `adverse_authority`, `arguably_inapplicable`, `professional_review_pending`,
   `exception_provision`) or hard labels (superseded/out-of-period, different jurisdiction,
   different instrument, off-point provision, different proceeding type). Rules are transparent
   and auditable; no trained weights are introduced. Candidates are labelled and ranked, never
   silently suppressed. Genuine adverse authorities stay visible and are flagged.
2. **Grounded answers carry applicability per passage.** Each exact passage includes its label,
   reasons, `arguably_inapplicable` and `adverse_authority`; arguable or adverse entries add
   explicit blockers. The ranked experiment is evaluated by `scripts/evaluate_applicability_ranking.py`
   against the synthetic v2 benchmark with dev/held-out splits; held-out scores are not used to
   tune rules. Lexical FTS remains the production default because reviewed legal metadata does
   not yet cover the production corpus.
3. **Exports are preview-only unless the exact revision is current and approved.**
   `/matters/{matter_id}/exports/draft` and `/exports/annexures` render DOCX or PDF without
   external libraries. An `approved` export requires the exact stored revision to be currently
   advocate-approved, un-invalidated and bound to the current source snapshot; otherwise 409.
   Previews always carry `UNAPPROVED INTERNAL PREVIEW`. Every export is audited. No filing or
   sending exists.
4. **Professional evaluation never starts training.** `evaluation.py` records advocate scores
   across ten weighted criteria (0–10 each, 100 total), critical criteria failures below 7,
   point corrections and separated notes for professional experience, approved learning
   examples and authoritative law. `training_triggered` is always false. Recording requires
   matter access and professional authority.
5. **Hardening is append-only and auditable.** Migration `20261217_0025` adds
   `professional_evaluations`, `matter_retention_policies`, audit `previous_hash`/`entry_hash`,
   user MFA fields and passage original-text/hash fields. `hardening.py` exposes audit-chain
   integrity verification, TOTP MFA setup/confirm/disable with encrypted secret, session
   revocation and per-matter retention with approved purge. MFA login is enforced in `auth.py`.
6. **Legal corpus review is reversible and preserves originals.** Reviewers can correct a
   passage; the original text and hash are preserved, the text hash changes and review returns
   to pending. Superseding a version marks the old version superseded, withdraws an old
   approval and leaves the replacement pending review. Review history stays append-only.
7. **Report hash binds traceability.** The integrated report SHA-256 includes evidence and
   authority traceability, so a late evidence link stales point-wise report reviews.

## Consequences

- Real adverse authorities remain visible with labels rather than being hidden; users must see
  why a candidate is arguably inapplicable.
- The production corpus still has zero professional reviews and no authentic judgments, so
  applicability metadata is thin and lexical retrieval stays the default.
- Misleading-authority hits in the synthetic ranked experiment drop to zero, but this is a
  synthetic diagnostic and does not prove production retrieval quality.
- Export formats are minimal valid DOCX/PDF structures, not court-formatted filings.
- Retention purge and MFA rely on configured secrets; the encrypted secret and production
  configuration must be provided operationally.
