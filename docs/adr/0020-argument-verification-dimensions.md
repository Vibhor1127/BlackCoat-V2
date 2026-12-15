# ADR 0020 — Independent argument verification dimensions and PostgreSQL approval concurrency

Status: Accepted (2026-12-15)

## Context

A governed supporting citation proves that a passage exists. It does not prove
that the passage supports the proposition, that the version applies today, or
that adverse authority was considered. Concurrent evidence changes, finding
reviews, argument approvals and workflow approvals also need one serialisation
point so an outdated approval cannot stay active.

## Decision

1. Argument review evaluates nine independent dimensions in
   `GET /api/v1/matters/{id}/investigation/arguments/{argument_id}/verification`:
   citation identity, passage authenticity, proposition support, statutory
   applicability, temporal applicability, jurisdictional applicability, factual
   similarity, adverse authority and professional approval.
2. A `verified` or `advocate_approved` decision is refused with 409 unless every
   dimension is met. Citation identity and passage authenticity come from the
   stored link and passage, proposition support and factual similarity from a
   recorded authority assessment, statutory and temporal applicability from the
   source version, and jurisdiction from the source and matter, or from a
   written professional jurisdiction note when they differ.
3. The review payload must state the adverse-authority result and a written
   note. `none_found_documented` records a documented search and is explicitly
   not proof that no adverse authority exists. If a contrary authority is linked,
   only `adverse_assessed` is accepted.
4. The verification snapshot is stored in `legal_arguments.verification_json`
   (migration `0019`). Reading the argument again recomputes the dimensions and
   reports `snapshot_current=false` if the snapshot is no longer met.
5. `invalidate_approvals` locks the matter row before scanning live approvals.
   Workflow approval, checklist update, finding evidence change and finding
   review lock the same matter row, so approval creation and withdrawal are
   serialised on PostgreSQL. A finding cannot receive two current reviews for
   the same version and evidence hash.
6. `backend/tests/test_postgres_concurrency.py` runs only against a real
   PostgreSQL database and covers simultaneous finding reviews, evidence change
   with finding review, checklist change with workflow approval, argument
   approval with a contrary authority link, and approval with invalidation.

## Consequences

- Adding a supporting link is necessary but not sufficient for verification.
- Acceptance tests and the UI review form now supply the adverse-authority
  result, note and optional jurisdiction note.
- A stale verification snapshot or approval is visible and auditable; nothing
  is deleted.
