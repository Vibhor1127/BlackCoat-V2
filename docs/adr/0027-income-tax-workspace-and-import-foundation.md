# ADR 0027 — Income Tax workspace and governed financial import

## Status

Accepted — 16 December 2026.

## Decision

- Matter-scoped `income_tax_runs` and append-only `income_tax_notes` store the
  full input and deterministic result together. Staff observations and advocate
  corrections/reviews are separated; professional authority is required for
  advocate actions.
- The Income Tax workspace supports assessment/financial-year selection,
  multiple accounts, normalized manual input, the synthetic Rs 50 lakh credit /
  Rs 8 lakh declared income scenario, day book with original and proposed
  narrations, candidate and verified classification, balance reconciliation,
  cash flow, unexplained credits, missing evidence, client questions,
  evidence-linked transaction inspection, staff observations, advocate
  corrections and CSV export. The Rs 42 lakh difference is displayed as an
  investigation lead, never as taxable income.
- Deterministic import supports CSV and XLSX bank statements and structured CSV
  adapters for GSTR-1, GSTR-3B, GSTR-9, GSTR-2A, GSTR-2B, AIS, TIS and
  Form 26AS. Bank statement PDFs are declared as a manual/OCR review adapter
  rather than parsed silently.
- Import requires explicit column mapping and date format. Every row is
  validated for dates, exact Decimal amounts and required identity. Rejected
  rows report reasons; duplicate rows are reported against the same file and
  already confirmed imports. The preview does not save anything.
- Confirmation re-uploads the same file with a matching SHA-256 and explicit
  confirmation flag. The original file is preserved in storage, the batch
  records mapping, preview, row lineage and audit events, and identical
  confirmed files are refused.
- XLSX parsing uses the standard library with bounded file size; no new
  dependency was added.

## Consequences

Import never guesses mappings, modifies originals or invents narrations.
Structured return adapters are candidate accounting data and remain subject to
professional review. OCR-derived PDF values are not accepted until reviewed.
