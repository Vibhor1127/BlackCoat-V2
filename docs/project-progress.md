# BlackCoat V2 project progress

Updated: 2026-12-12
Branch: `feat/m1-application-foundation`
Remote base: `27be4fe` (pushed). This batch is committed on top.

## Completed and verified (earlier batches)

- Milestone 0 remote CI proof; valid Application CI on `main` with SHA-pinned actions.
- Hash-locked `requirements-dev.lock` and exact `frontend/package.json`.
- Opaque hash-stored sessions, CSRF, login lockout, matter-level authorization, immutable
  document versions, audit ledger, disabled-by-default NVIDIA NIM adapter.
- `952789a`: action-level matter permissions and the document-scoped audit timeline.
- `a0f871c`: document screens, version history and exact-version approvals.
- `27be4fe`: secure ingestion, page extraction, storage and cache abstraction, PostgreSQL
  migration verification and browser review.

## Current batch — durable processing and malware gate

### Durable jobs

- `backend/blackcoat/models.py`: `ProcessingJob` and `JobState`. One job per version and
  job type, with attempts, availability time, lease, worker id and last error.
- `backend/blackcoat/jobs.py`:
  - enqueue in the upload transaction,
  - `recover_expired_jobs` for crashed workers,
  - `claim_next_job` with `FOR UPDATE SKIP LOCKED`,
  - bounded retries with delay, terminal rejection after the attempt limit,
  - idempotent page writes,
  - audit events for clean scans, extraction and malware detection.
- Upload no longer parses or extracts. It stores the file, records the hash and leaves the
  version `quarantined`.
- `scripts/processing_worker.py` runs continuously or with `--once`.
- Migration `20261212_0006_processing_jobs`.

### Security gate

- `backend/blackcoat/scan.py`: `MalwareScanner` protocol, ClamAV INSTREAM client and a
  fail-closed default. Production settings are rejected unless ClamAV is selected.
- Downloads, extracted pages and approvals require `available`. A quarantined or rejected
  file cannot reach a viewer or reviewer.
- `GET .../versions/{id}/processing` exposes job state, attempts and last error.
- The document panel polls that endpoint while a version is pending or quarantined, then
  refreshes the document and pages.

## Test results (local)

Environment: Windows, Python 3.12.10, Node 24.19.0.

- Backend: ruff check and format clean; 72 tests pass; coverage 92.76% (85% gate).
- Frontend: lint, typecheck, 11 Vitest tests and production build pass.
- PostgreSQL 17.6 (portable, port 55432):
  `scripts/verify_postgres_migrations.py` passed. Upgrade to head with 10 tables and no
  drift, downgrade to base, second upgrade, unique constraints (including
  `uq_processing_job_version_type`), indexes, duplicate and foreign-key checks.
- Concurrent claim check on real PostgreSQL: two open transactions used
  `FOR UPDATE SKIP LOCKED` and received different jobs (`j1`, `j2`).
- Unit tests cover clean scan, infected file, scanner outage with retry, unreadable PDF,
  expired lease, access control, ClamAV clean/found replies and an unreachable daemon.
- Browser (local Chromium, 1440x900): a 890-byte two-page PDF was uploaded through the
  page's authenticated fetch (the automation could not set the native file input). The
  detail first showed `QUARANTINED` and "Processing attempt 0 of 5". A worker with a test
  scanner then processed it; the panel polled and changed to `AVAILABLE`, showed both
  extracted pages and the scan/extraction audit events. Download is hidden until the
  version is available.

## Not verified

- A live ClamAV daemon was not available. The socket client and the job boundary were
  tested with fakes and a development test scanner; no real malware sample was scanned.
- Remote GitHub Actions for this batch (no Actions access in this session).
- Submitting the upload form with a real mouse and file picker. The browser run used the
  page's authenticated fetch because the automation cannot fill a native file input.
- Parallel worker processes under sustained load. The atomic claim is verified; throughput
  and backpressure are not measured.

## Known limitations and outstanding risks

- Local storage only; S3/MinIO remains a fail-closed stub.
- No OCR for scanned PDFs; a file without a text layer is rejected after a clean scan.
- No encryption at rest, no immutable audit storage and no worker metrics yet.
- The development default scanner rejects documents after the retry limit. This is
  intentional; ClamAV must be installed and configured to publish documents.
- Redis remains optional and no cluster is provisioned.

## Pending milestones

1. OCR for scanned notices and orders, as a separate job type.
2. Encryption at rest, S3/MinIO adapter and malware-scanner deployment guidance.
3. Worker metrics, queue-depth alerting and a PostgreSQL job in CI.
4. Legal source registry, passages and evidence entities with provenance.
5. Deterministic citation identity and passage-support checks before a governed corpus.
6. NVIDIA NIM online intelligence behind the provider-independent gateway.
7. Admin MFA and session-management screens.

## Exact next engineering task

Add OCR as a bounded second processing step for pages with little or no text, keep the
provenance of each extractor, and extend the PostgreSQL verifier and worker metrics.
