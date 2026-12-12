# BlackCoat V2 project progress

Updated: 2026-12-12
Branch: `feat/m1-application-foundation`
Remote base: `215cab2` (pushed). This batch is committed on top.

## Completed and verified (earlier batches)

- Milestone 0 remote CI proof; valid Application CI on `main` with SHA-pinned actions.
- Hash-locked `requirements-dev.lock` and exact `frontend/package.json`.
- Opaque hash-stored sessions, CSRF, login lockout, matter-level authorization, immutable
  document versions, audit ledger, disabled-by-default NVIDIA NIM adapter.
- `952789a`: action-level matter permissions and the document-scoped audit timeline.
- `a0f871c`: document screens, version history and exact-version approvals.
- `27be4fe`: secure ingestion, page extraction, storage and cache abstraction, PostgreSQL
  migration verification and browser review.
- `215cab2`: durable PostgreSQL jobs, ClamAV gate, fail-closed processing and polling UI.

## Current batch — bounded infrastructure and governed GST sources

### OCR

- `backend/blackcoat/ocr.py`: Tesseract TSV parsing, bounded DPI and pixel count, per-page
  timeout, `eng+hin`, page-level confidence.
- Only pages under `ocr_min_chars` are OCRed; at most `ocr_max_pages_per_job` per document.
- Pages record `extraction_method`, engine, confidence, `uncertain` and `verified`. OCR text
  is never written as verified. A page is uncertain when confidence is below the threshold
  or OCR fails.
- Missing Tesseract or language data is a retryable configuration error; the file stays
  quarantined.
- Real Tesseract 5.5.3 at `C:/tmp/Tesseract-OCR` verified with `eng`, `hin` and `osd`;
  `scripts/verify_ocr.py` returned confidence 95.93 on a synthetic Hindi and English image.

### Worker safety and observability

- Jobs carry a monotonic `fence`. The worker locks the job and checks worker id, fence and
  lease before every write. A stale worker cannot overwrite a newer lease.
- Expired leases are recovered; the concurrent claim test still uses
  `FOR UPDATE SKIP LOCKED`.
- Upload applies backpressure from the authoritative pending/running count
  (`max_pending_jobs`, default 1000) and returns 503 with `Retry-After`.
- `backend/blackcoat/metrics.py` exposes Prometheus text metrics on a loopback-only port:
  claimed/completed/failed counters, bounded duration quantiles and queue gauges.
- `scripts/processing_worker.py --metrics-port 9101` passed `/healthz` and `/metrics`
  against the real database.

### Real ClamAV and Redis verification

- ClamAV 1.5.5 portable daemon on `127.0.0.1:3310` with a custom EICAR signature.
  `scripts/verify_clamav.py` passed both a clean payload and the EICAR fixture; the fixture
  was identified as `Eicar-Test-Signature.UNOFFICIAL`.
- Unit and integration tests cover scanner outage (retry, file stays quarantined), daemon
  detection failure (fail closed), malware (terminal rejection), and rejected files never
  becoming downloadable.
- Redis 5.0.14.1 on `127.0.0.1:6380`. `scripts/verify_redis.py` passed TTL expiry, explicit
  invalidation, 500 concurrent atomic increments, matter/user key isolation and outage
  behaviour (throttling fails open only; authorization never depends on Redis).
- Redis Cluster readiness is retained in the key design and configuration; no cluster is
  provisioned.

### Governed legal sources (Priority 2)

- `LegalSource`, `LegalSourceVersion` and `LegalPassage` with migration
  `20261212_0008_legal_sources`.
- Immutable versions record SHA-256, storage key, retrieval and effective dates,
  acquisition method, supersession, source verification and separate professional review.
- `backend/blackcoat/citations.py`: deterministic canonical citation identity and section
  resolution. A verified Act source resolves `s. 9` to the `section:9` passage. A missing
  section returns `citation_not_found_in_source`; a missing or unverified source returns
  `not_found` or `source_unverified`.
- `backend/blackcoat/retrieval.py`: PostgreSQL English FTS with a GIN index and rank
  ordering; SQLite fallback for development. Only source-verified, non-rejected versions
  are searchable.
- `backend/blackcoat/legal_sources.py`: list, detail, passage search and citation verify
  endpoints under `/api/v1/legal`.
- Official India Code CGST Act, 2017 PDF (1.21 MB, 131 pages) pinned by SHA-256
  `c4dbd51f0355360e63d8a25560547f9e7e00b3af349d8666265ab60b4610cf24`.
  `scripts/ingest_cgst.py` verifies the hash, stores the original, and ingests **757
  passages covering all 174 sections**. The running API returned `verified` for
  `CGST Act 2017 s. 9` with page and passage provenance.
- Licence status is `official_publication_review_pending`, `reuse_allowed` false, and
  professional review is `pending`. Source authenticity is not legal applicability.

### Documentation

- ADR 0007: bounded OCR, worker fencing and backpressure.
- ADR 0008: encrypted storage and backup/restore evaluation (not implemented).
- ADR 0009: governed source registry, versioning and PostgreSQL FTS.

## Test results (local)

Environment: Windows, Python 3.12.10, Node 24.19.0, Tesseract 5.5.3, ClamAV 1.5.5,
Redis 5.0.14.1, PostgreSQL 17.6 (portable, port 55432).

- Backend: 90 tests pass; coverage 91% (85% gate); ruff check and format clean.
- Frontend: lint, typecheck, 11 Vitest tests and production build pass.
- PostgreSQL verifier passed: 13 tables, no schema drift, downgrade to base, second
  upgrade, all constraints/indexes, OCR and fence columns, duplicate/FK checks, concurrent
  claims (`j1`, `j2`), FTS query returning the seeded passage and the GIN index present.
- SQLite migration test passes from base through 0008.

## Not verified

- Full ClamAV production signature database. The live daemon used only the custom EICAR
  signature, which proves the protocol and fail-closed path, not production malware recall.
- Sustained parallel worker throughput and real queue saturation. Atomic claims, fencing
  and backpressure returns are tested; load is not benchmarked.
- Redis Cluster failover; only a standalone instance is provisioned.
- Encrypted storage, backup and restoration drills. ADR 0008 defines the plan only.
- Browser review of OCR pages and the legal APIs. The API was exercised with authenticated
  requests; no new legal UI was added.
- Remote GitHub Actions for this batch (no Actions access in this session).

## Known limitations and outstanding risks

- Local unencrypted storage only; S3/MinIO remains a fail-closed stub.
- Legal source is hash-verified but professionally unreviewed. Answers must not present it
  as legal advice or a verified interpretation.
- Only one source (CGST Act) is ingested. IGST, SGST, rules, circulars and judgments remain.
- PostgreSQL FTS is lexical; no embeddings or semantic ranking yet.
- Redis is a Windows port for verification, not a production deployment.

## Pending milestones

1. Professional review workflow for source versions and passage-level legal acceptance.
2. Citation-to-answer support checks and retrieval UX over governed passages.
3. Additional authoritative GST sources (IGST, SGST, rules, circulars) with versioning.
4. Encryption at rest, tested backups and a reviewed S3/MinIO adapter.
5. Admin MFA, session management and immutable audit storage.
6. NVIDIA NIM online intelligence behind the provider-independent gateway, with benchmarks.

## Checkpoint — legal integrity, review and research UI

- Source versions now record publication, effective, acquisition and amendment dates, a
  version status, supersession links and exact review metadata. Current search excludes
  superseded versions unless a historical date is requested.
- Version review and passage acceptance use separate `legal_reviewer`/admin permission,
  exact SHA-256 checks, append-only review records, notes, correction reasons and audit
  events. Rejected passages never enter search results.
- Passage extraction now records section, subsection, proviso, explanation and schedule
  units. The CGST rebuild produced 746 passages across all 174 sections and Schedules I–III.
- The official India Code IGST Act, 2017 was added as a second source: SHA-256
  `a4bf7a7a…`, 113 passages, 25 sections, 63 subsections, 8 provisos and 9 explanations.
- A legal research interface was added with full-text and section search, source and review
  filters, `as_on` dates, historical-version control, page references, original-source
  links, citation verification and reviewer controls.
- Backend: 93 tests pass, 91% coverage, ruff clean. Frontend: lint, typecheck, 11 tests and
  production build pass.

## Exact next engineering task

Run the legal APIs and migration 0009 against real PostgreSQL. Then add retrieval evaluation
fixtures and the lexical benchmark (Recall@K, Precision@K, MRR, nDCG), followed by the
selected structured legal-answer boundary with NVIDIA NIM disabled.
