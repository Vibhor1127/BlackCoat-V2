# ADR 0006 — Durable document processing and fail-closed scanning

Date: 2026-12-12
Status: accepted

## Context

Extraction ran inside the upload request. A large PDF held the request open, a crash could
leave a half-processed version, and the `quarantined` state did not stop a download. No
malware engine was connected.

## Decision

- One `processing_jobs` row exists per document version (`job_type = document.process`).
  PostgreSQL is authoritative for job state.
- The upload request only stores the original, records the version as `quarantined` and
  enqueues the job in the same transaction. It does no scanning or extraction.
- A separate worker claims one job with `FOR UPDATE SKIP LOCKED`, holds a lease, and
  increments `attempts`. Expired leases return to the queue. Retries are bounded and
  delayed. A job that reaches the attempt limit rejects the version.
- Processing order is malware scan, then page extraction. A failed scan, an unreadable
  PDF, or a scanner outage never publishes the file. Scanner outages are retried; malware
  and extraction failures are terminal.
- Originals are not deleted on rejection, so a professional can inspect the record. They
  stay inaccessible through the API.
- Downloads and page reads require `processing_state = available`. Approvals require the
  same state, so a quarantined version cannot be professionally approved.
- Scanning uses ClamAV INSTREAM over a local socket (`clamav` backend). The default
  backend is `unavailable`, which fails closed. Production configuration is rejected
  unless the ClamAV backend is selected.
- `GET .../versions/{id}/processing` reports job state, attempts and the last error. The
  document panel polls it while a version is pending or quarantined.

## Consequences

- API latency no longer depends on PDF size or scanning time.
- Two workers cannot process the same version, and a crashed worker is recoverable.
- Operators must run and monitor a worker and a ClamAV daemon before documents can
  become available.
- The development default rejects every file after the retry limit. This is deliberate:
  there is no "pretend clean" mode.
- OCR, table extraction and classification can become new job types without changing the
  upload contract.
