# ADR 0030 — Integrated report workspace, governed drafting and annexure engine

## Status

Accepted — 16 December 2026.

## Context

The previous checkpoint added only backend report and drafting-readiness
foundations. The legal intelligence directive requires traceable report review,
Papa's professional drafting sequence, governed versioned drafting, an
evidence-backed chronology/annexure engine, expanded governed learning,
precedent topic coverage and NIM retrieval evaluation readiness without live
inference.

## Decision

### Integrated investigation report

- The report returns `report_sha256`, exact GST and Income Tax run ids plus
  result hashes, a traceability index (evidence by finding with exact document
  version and page, governed authority links with passage verification and
  assessment roles/facts, and document anchors), and point-wise reviews.
- Staff record preliminary findings; only a member with professional authority
  records advocate point-wise review. Every review is bound to the report hash
  read at submission; a material record change makes earlier reviews stale and
  a stale hash is rejected with 409.
- The Report workspace (`ReportWorkspace.tsx`) exposes all 15 sections, role
  gates, review forms and finding-to-evidence navigation.

### Governed drafting workspace

- The deterministic generator in `drafting.py` never fabricates legal text.
  Reviewed facts, evidence, legal issues, verified statutory/judicial passages
  (with professional approval), adverse-authority assessments and remedies feed
  every paragraph. Missing inputs or adverse-authority analysis create explicit
  blockers.
- Primary templates: GST notice reply, GST first appeal, Income Tax scrutiny
  reply, Income Tax first appeal, preliminary objections, statement of facts,
  grounds of appeal, written submissions, annexure index, prayer. Additional
  templates (rectification, condonation, stay, early fixation, additional
  submissions) stay blocked by default until jurisdiction-specific conditions
  are verified.
- Every ground follows FACT → EVIDENCE → LEGAL_ISSUE → STATUTORY_PROVISION →
  VERIFIED_AUTHORITY → APPLICATION_TO_FACTS → COUNTERARGUMENT → REMEDY.
- Revisions are append-only with a content hash and source snapshot hash.
  Advocate approval requires professional authority, the exact content hash,
  no blockers, current sources and applies only to that revision. Staff comments
  and advocate corrections are append-only. A material change (for example a
  new annexure item or financial run) invalidates approved draft revisions.
  Nothing is filed or sent.

### Annexure and chronology engine

- Evidence bundles carry a stable `ANN-<REGIME>-<hash>` reference, item
  authority levels, missing documents, contradictions and a professional
  reviewer decision. Items are ordered only by recorded transaction date and
  preserve exact document version and page. Adding an item or changing the
  reviewer decision broad-invalidates dependent approvals.

### Legal knowledge, NIM readiness and learning

- Judgment topic/host coverage is expanded for the advocate-identified research
  categories (notice validity, reassessment, ex parte assessment, unexplained
  banking, rectification, penalty distinctions, recovery/stay/hardship, ITC
  mismatch) and official ITAT/Income Tax hosts. No judgment or citation is
  invented.
- `nim_live_evaluation.json` covers embeddings, semantic/FTS/hybrid RRF
  retrieval, reranking, claim-to-passage verification, selective answering and
  adversarial/misleading-authority cases with abstention and forbidden
  conclusion/citation checks. Live inference remains disabled without an
  authorized server-side key and approved model.
- Learning examples capture staff preliminary findings, advocate corrections,
  rejected arguments, missing evidentiary links, structure improvements,
  citation errors, reasoning improvements, preferences and counterarguments,
  with anonymization and version. Training eligibility needs both authorization
  and anonymization; automatic training remains off.

## Consequences

Report, drafting and annexure workflows are usable in the frontend with role
gating, blockers, hashes, review notes and invalidation banners. Methodology
verification remains queued pending authoritative evidence and reviewer
approval; no live model is enabled.
