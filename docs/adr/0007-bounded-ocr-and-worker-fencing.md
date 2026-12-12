# ADR 0007 — Bounded OCR, worker fencing and queue backpressure

Date: 2026-12-12
Status: accepted

## Context

Scanned notices have no text layer, so pdfplumber alone rejects them. A worker
whose lease expired could also resume after another worker reclaimed the same
job, and a full queue had no admission control or metrics.

## Decision

- Only pages below `ocr_min_chars` are rendered at a bounded DPI and passed to
  Tesseract. At most `ocr_max_pages_per_job` pages are OCRed, each with a hard
  timeout. Rendered images are capped by pixel count and deleted immediately.
- English and Hindi are requested through `eng+hin`. Missing engine or language
  data is a retryable configuration outage; the file stays quarantined.
- Every page stores `extraction_method` (`pdf_text` or `ocr`), engine,
  `ocr_confidence`, `uncertain` and `verified`. OCR text is always
  `uncertain` when confidence is below the threshold, and `verified` is always
  false. An uncertain page is never presented as a legal fact.
- Jobs carry a `fence` that increments on every claim. The processing
  transaction locks the job row and checks worker id, fence and lease before
  any write. A stale worker returns without changing the version or pages.
- Upload checks the number of pending and running jobs. At the configured
  limit it returns 503 with `Retry-After` instead of growing without bound.
- The worker serves Prometheus text metrics on a loopback-only port: counters,
  bounded duration quantiles and authoritative queue depth from PostgreSQL.

## Consequences

- A scanned document can be published with visible OCR uncertainty; a page
  with no recognised text does not silently become a verified passage.
- Tesseract is an operational dependency, like ClamAV. Its absence blocks
  image-only documents but not text PDFs.
- Fencing closes the stale-worker write race without adding a broker.
- Backpressure is approximate under extreme concurrency, because the count and
  insert are not in one serializable transaction. It bounds growth and can be
  tightened later if measurements justify it.
