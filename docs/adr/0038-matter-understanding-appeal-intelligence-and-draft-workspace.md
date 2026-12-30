# ADR 0038 — Complete document understanding, appeal intelligence and editable draft workspace

Date: 2026-12-19
Status: accepted
Branch: `feat/m1-application-foundation`

## Context

BlackCoat had document extraction, notice intelligence, indexed retrieval,
investigation records, governed drafting, exports and an independent verifier.
The gaps were: no complete page-level processing manifest, no structured
matter understanding or progressive case brief, no GST/Income Tax appeal
lifecycle records (rectification/appeal, delay condonation, pre-deposit), and
draft revisions could not be edited, compared, or section-locked without
relying on a full rebuild.

Statutory sources for Income Tax, UP GST, IGST Rules and official
notifications remain pending acquisition. No legal conclusion may depend on
them yet.

## Decision

### 1. Page-level processing manifest and matter understanding

`backend/blackcoat/matter_understanding.py`:

- `build_page_manifest` lists every document version and every page. A version
  that is available without page rows is still listed with
  `version_available_without_pages`. Unreadable, uncertain or unverified OCR
  pages are listed with explicit `unresolved_problems`; no page is silently
  skipped.
- `build_matter_understanding` runs the existing local `notice_intelligence`
  extraction over extracted page text, combines it with recorded allegations,
  interview statements, evidence links, bundles, validity checks, authority
  links and saved reconciliation runs. It extracts GSTIN/PAN/name candidates
  and marks them `unverified_extraction`. It always reports
  `local_processing_only=true`, `external_model_used=false`,
  `legal_conclusions_made=false` and `human_review_required=true`.
- `build_case_brief` returns a concise 12-item overview and expandable details
  with explicit provenance classes: `departmental_allegation`,
  `client_reported_fact`, `documentary_evidence`, `verified_fact`,
  `staff_observation`, `ai_hypothesis`, `advocate_approved_conclusion`.
  Page references stay available in the manifest.
- Routes: `GET /api/v1/matters/{id}/processing-manifest`,
  `GET /api/v1/matters/{id}/understanding`, `GET /api/v1/matters/{id}/case-brief`.
  All require matter read access; outsiders get 404.

### 2. Appeal intelligence records

`backend/blackcoat/appeal_intelligence.py` and migration `20261218_0026` add
`remedy_assessments`, `delay_condonation_records` and `pre_deposit_records`.

- **Procedural branches** are listed per regime (`gst`, `income_tax_1961`,
  `income_tax_2025`) with `sequence_is_mandatory=false`. The 1961 and 2025
  Income-tax regimes stay separate.
- **Remedy assessment** records reasons, evidence and unresolved requirements.
  Suitability starts `not_concluded`; the system never selects a remedy. An
  advocate decision needs professional authority and `expected_version`
  (409 on stale version).
- **Delay condonation** computes `delay_days` with calendar dates when a
  service/communication date and a filing date exist. Missing causes,
  evidence, statutory version or affidavit facts produce explicit missing
  information. No cause or affidavit fact is invented. The response records
  that rectification does not presumptively extend limitation; binding
  limitation stays `not_concluded`.
- **Pre-deposit** stores exact Decimal (`0.01`) amounts per tax head and demand
  component (CGST/SGST/UTGST/IGST/cess/tax/interest/penalty). It returns exact
  totals by head and component. Because the applicable rate, limit and
  conditions are not professionally verified in the governed corpus, the
  calculation is always `blocked`, `calculated_deposit` is `null`, and the
  missing authority (for example CGST Act, 2017, s. 107(6); or the relevant
  Income-tax provision) is named explicitly. No practitioner statement is
  hard-coded as law.

### 3. Editable draft workspace and cross-paragraph consistency

`backend/blackcoat/drafting_workspace.py` adds:

- Paragraph edit on a revision: creates a new immutable revision, keeps all
  other paragraphs, and invalidates any earlier approved revision on the same
  draft (`Superseded by a later draft revision`). The old revision can no
  longer be exported as approved (409).
- Section regeneration: rebuilds only the selected section from current
  governed sources and creates a new revision.
- Section locks (`draft_section_locks`): a locked section cannot be edited or
  regenerated (409) until unlocked. `section_locks` is included in the draft
  view.
- Revision comparison: `GET .../drafts/{id}/compare` returns added, removed and
  changed paragraphs.
- Review decision now also accepts `returned_to_staff`.

`backend/blackcoat/draft_consistency.py` runs inside `verify_draft_revision`
and blocks approval on:

- more than one GSTIN or PAN in the draft;
- a stated FY/AY not recorded in the matter;
- an `Rs`/`INR`/`₹` amount not present in the recorded reconciliation or source
  record;
- out-of-order dates in the statement of facts;
- a prayer that does not request relief appropriate to the draft type or
  requests a different remedy;
- language admitting liability;
- a missing annexure reference when an annexure index exists.

`verify_draft_revision` combines authority verification and consistency
blockers; a failed verification blocks final approval and approved export.

## Consequences

- The analysis stays deterministic and local; no confidential document text
  goes to an external model.
- The new tables extend the schema to 55 tables; migration `0026` upgrades,
  downgrades and matches the models (SQLite drift test passed).
- Approval gates are unchanged in strength; consistency adds new blockers.
- Pre-deposit and limitation computations remain blocked until the relevant
  statutory provisions are acquired and professionally reviewed.
- New backend routes are not yet represented in the React workspace. The
  existing UI, tests and build still pass; UI wiring is the next task.

## Tests

- `backend/tests/test_matter_understanding.py`
- `backend/tests/test_appeal_intelligence.py`
- `backend/tests/test_draft_workspace_and_consistency.py`
- `backend/tests/test_migrations.py` updated for the new tables.
