# ADR 0014 — Advocate methodology as versioned professional knowledge

- Status: accepted
- Date: 2026-12-14
- Supersedes: none
- Related: ADR 0013 (professional practice layer)

## Context

Advocate Subodh Kumar Srivastava described, in a structured interview on 2026-12-13, how a
practising tax advocate investigates and resolves a matter. The description is valuable method,
but it is not statute, and several of its legal statements must be checked against governed
sources before they can drive any conclusion: reassessment limitation and approval, rectification
maintainability, remand powers, pre-deposit, stay conditions, penalty waiver, mens rea and NRI
exemptions.

Two failure modes must be prevented. Treating the interview as law would encode unverified
assumptions as authority. Leaving it in chat history would lose it and make review impossible.

## Decision

1. The method is stored as a versioned JSON baseline,
   `data/professional/advocate_methodology_v1.json`, with `authority:
   professional_experience` and status `draft_pending_advocate_signoff`.
2. It records the twenty investigation steps in order, the seven fact classes, the nineteen
   matter stages, the fifteen review dimensions and nine authorization boundaries.
3. Every statutory statement from the interview is a *verification item* with a status of
   `unverified`, `partially_verified`, `verified` or `contradicted`. An item can only become
   `verified` with a `verified_against` reference to a governed source. Until then it blocks
   authoritative drafting.
4. `backend/blackcoat/methodology.py` loads and validates the baseline and fails closed:
   a skipped or reordered step, a dangling dependency, a missing fact class, stage or review
   dimension, a boundary that does not require advocate approval, or a `verified` claim without a
   governed source raises `MethodologyError`.
5. `methodology.py` is exposed read-only at `GET /api/v1/practice/methodology` and
   `GET /api/v1/practice/methodology/verification-queue` to authenticated users.
6. The baseline is not searchable as statute, is never returned by legal retrieval and is never
   a citation. No model is trained from it.

## Consequences

- The method is reviewable, diffable and versioned. A later interview adds a new baseline; it
  does not silently rewrite v1.0.
- The verification queue is visible and countable, so the gap between practice and law is not
  hidden.
- Nothing here can be used as a citation, so the answer boundary in ADR 0012 is unchanged.
- A reviewer must still confirm the baseline itself with the advocate; status stays
  `draft_pending_advocate_signoff` until that happens.
