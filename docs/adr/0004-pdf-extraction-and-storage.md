# ADR 0004 — PDF extraction library, storage abstraction and upload states

Date: 2026-12-12
Status: accepted

## Context

Page-aware PDF text is the first real document intelligence capability, and it must keep a
stable link from text back to an exact page of an exact file version. Two choices needed a
decision: the parser library and the storage boundary.

## Decision

1. **Parser: pdfplumber (MIT), not PyMuPDF.** PyMuPDF is AGPL-3.0. BlackCoat is a commercial
   professional product, so AGPL creates a licensing risk. pdfplumber builds on pdfminer.six
   (MIT) and extracts text per page, which is enough for page-level provenance now.
2. **Bounded extraction.** Page count and characters per page are capped by settings, so one
   file cannot use unbounded CPU or memory.
3. **Storage abstraction.** A small `Storage` protocol has a local filesystem backend now and
   an S3/MinIO backend later. The S3 class fails closed instead of pretending to work.
   Keys are always application-generated; the storage root is enforced against traversal.
4. **Processing states.** `quarantined` → `available` on successful extraction, else
   `rejected`. The original file is never changed or deleted on extraction failure, so an
   authorised user can still download exactly what was submitted.
5. **Provenance.** Each extracted page is a `document_pages` row tied to one `version_id`, with
   the extractor name and character count. Audit events record receipt, extraction outcome and
   each download.

## Consequences

- Text extraction quality depends on the PDF. Scanned documents return empty page text and are
  marked `rejected` until OCR exists; the UI states this plainly.
- Swapping to a stronger layout model or OCR engine is a contained change behind
  `extract_pdf_pages`.
- Malware scanning is still absent. Quarantine is a state, not a guarantee, and the code and
  documentation must not claim otherwise.
