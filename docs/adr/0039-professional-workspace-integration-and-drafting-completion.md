# ADR 0039 — Professional workspace integration, hardened financial consistency and point-wise review

Date: 2026-12-19
Status: accepted
Branch: `feat/m1-application-foundation`

## Context

ADR 0038 added page manifests, matter understanding, the 12-point case brief,
appeal-intelligence records, editable draft revisions, section locks and draft
consistency checks. Those backend routes were not wired into React. Financial
consistency extraction only recognised currency-prefixed amounts. Professional
review existed only at whole-revision level. Government legal sources are still
not in the governed corpus, so pre-deposit and limitation conclusions must stay
blocked.

## Decision

### 1. Case brief and matter dashboard frontend

`frontend/src/MatterBriefPanel.tsx` loads `/case-brief`, `/understanding` and
`/processing-manifest`. It shows the twelve overview answers first, then
expandable provenance-classified details, extracted identities marked as
unverified extraction, and the complete page manifest grouped by document
version. Unreadable pages, versions without page rows and unresolved problems
are never hidden. It states that processing is local and that no legal
conclusion is made.

### 2. GST and Income Tax appeal workspace

`frontend/src/AppealWorkspace.tsx` connects the existing appeal-intelligence
routes. The applicable legislation is selected explicitly among GST,
Income-tax Act 1961 and Income-tax Act 2025. Procedural branches come from the
server and are presented as options, not a mandatory sequence. Remedy
assessments keep `suitability=not_concluded`; only a user with professional
authority records a decision against the exact assessment version. Delay
records show delay days, missing information and `limitation_conclusion`.
Pre-deposit records show exact component totals and always show the blocked
status and named missing authority. The Income Tax view shows the missing
governed-corpus limitation and never substitutes the other Act's provisions.

### 3. Evidence-bound draft generation extensions

- Added template `gst_show_cause_reply` (16 templates total).
- Added `financial_reconciliation` to common sections. When a saved GST or
  Income Tax run exists, the section reproduces only scalar fields from that
  saved result and states that correctness is not certified. With no saved
  run, the section states that no reconciliation figure is asserted.
- Blocked paragraphs carry an explicit `[UNRESOLVED]` marker and keep their
  server-side approval blockers. No missing fact, evidence or authority is
  filled with invented text. Generation stays deterministic; no language model
  writes draft paragraphs.

### 4. Draft editor connections and point-wise review

`frontend/src/DraftingWorkspace.tsx` now uses the workspace routes for
paragraph edits (new immutable revision), section lock/unlock, section
regeneration, revision comparison and paragraph review. The revision decision
list includes `returned_to_staff`. Server authorization still controls every
action; hidden buttons are not the security boundary.

New table `draft_paragraph_reviews` (migration `20261219_0027`) stores a review
bound to `paragraph_state_sha256` (paragraph text plus finding, evidence and
authority links) and `revision_content_sha256`. Reviews become `stale` when the
paragraph state changes, the revision is invalidated, or a newer revision
exists. A current `changes_requested` or `rejected` paragraph review adds
`paragraph_review_<decision>:<paragraph_id>` to the independent verifier's
approval blockers, so whole-revision approval is refused. A paragraph approval
does not replace whole-revision approval.

### 5. Financial consistency hardening

`draft_consistency.py` (engine `draft_consistency_v2`) extracts financial
references from currency-prefixed forms (`₹`, `Rs.`, `INR`), `5,64,000/-`
suffix forms, two-decimal amounts and financial-keyword contexts. It excludes
dates (for example `12.03.2024`), section/rule numbers, invoice identifiers,
page numbers and ordinary integers. Saved reconciliation JSON scalar strings
and numeric values are accepted as structured record figures. Differences are
reported as blockers, never as admitted liability.

### 6. Source access recheck and TaxOS contract synchronization

A HEAD-only access recheck on 2026-12-19 was recorded in
`data/legal_sources/acquisition_research_2026-12-18.json`. Official Income Tax
hosts returned HTTP 403, the recorded Gazette URL returned 404, two hostnames
timed out, and the AWS Open Data registry page returned 200. No document was
downloaded or ingested and no access control was bypassed. The TaxOS
integration contract now reflects paragraph reviews, `returned_to_staff`, the
new template/section, and blocked appeal records; no TaxOS code or endpoints
were changed.

## Consequences and limits

- Backend, migration and frontend component tests verify the new contracts.
- Browser verification of the full three-matter workflow (upload through
  export, desktop and mobile, separate role accounts) was not performed in
  this slice; it remains required before claiming workspace completion.
- Borderline unprefixed amounts without a financial keyword or format marker
  are intentionally not treated as money; structured reconciliation references
  are preferred.
- GST/Income Tax governed statutes and official judgments remain pending
  lawful acquisition and professional review. Pre-deposit and limitation stay
  blocked.
- Drafting remains deterministic evidence-bound generation, not client-ready
  generative drafting.
