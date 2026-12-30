# ADR 0023 — Governed judgment acquisition and manual import

Status: Accepted (2026-12-15)

## Context

The judgment corpus is empty. Repeated attempts to fetch official websites
failed, and an empty corpus is not evidence that no adverse authority exists.
The system needs a repeatable path for official downloads and for a developer
to supply a lawfully obtained PDF without scraping or paywall bypass.

## Decision

1. `judgments.py` exposes `POST /api/v1/legal/judgments/import` for a reviewer
   or admin to upload an official judgment PDF with case name, court, bench,
   date, citation, jurisdiction, source URL and acquisition method.
2. The original PDF is stored by the storage abstraction. SHA-256 of the exact
   bytes is computed, checked against existing versions and stored with the
   version. Duplicate PDFs and duplicate case/court records return 409.
3. `POST /api/v1/legal/judgments/fetch-official` accepts only HTTPS URLs on an
   explicit official-host allowlist. Redirect targets are checked again. The
   download has a timeout, bounded retries, a byte limit and a PDF check. A
   failed download returns 502 and leaves manual import available.
4. Extraction is deterministic and page-anchored. Text is split into
   paragraphs, each with `para:page:number`, exact text and SHA-256. Citation,
   date and bench are suggestions only. Statutory provision and topic
   candidates are keyword candidates, not legal conclusions.
5. A `JudicialDecision` is recorded against the exact `LegalSourceVersion`.
   `verification_state` is `source_authentic`; professional review stays
   `pending`. Passages are `pending` and not professionally reviewed. No import
   approves authority.
6. `GET /api/v1/legal/judgments/review-queue` lists pending decisions with
   source hash, acquisition method, source URL, paragraph count, suggested
   provisions and topic candidates. Existing precedent review requires an
   administrator and refuses synthetic decisions.

## Consequences

- A reviewer can supply documents independently when a court host is
  unreachable. No judgment is fabricated.
- Image-only PDFs are rejected with an OCR-required message; the pipeline does
  not silently invent text.
- Subsequent treatment continues through the existing append-only
  `DecisionTreatment` route.
