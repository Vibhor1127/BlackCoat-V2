# BlackCoat V2 project progress

Updated: 2026-12-12
Branch: `feat/m1-application-foundation`
Remote base: `a0f871c` (pushed; document screens and approvals). This batch is committed on top.

## Completed and verified (earlier batches)

- Milestone 0 remote CI proof; valid Application CI on `main` with SHA-pinned actions.
- Hash-locked `requirements-dev.lock` (pip-compile, hashes) and exact `frontend/package.json`.
- CI run `48605137816` passed against `be12f21` (Python, Ruff, tests, coverage gate, Alembic
  upgrade/drift/downgrade, Node lint/typecheck/tests/build).
- Opaque hash-stored sessions, CSRF, login lockout, matter-level authorization, immutable
  document versions, audit ledger, disabled-by-default NVIDIA NIM adapter.
- `952789a`: action-level matter permissions and the document-scoped audit timeline.
- `a0f871c`: document screens (list, detail, versions, timeline) and exact-version approvals.

## This batch — secure ingestion, PostgreSQL proof, browser review

### Secure document ingestion

- `backend/blackcoat/storage.py`: `Storage` protocol, `LocalStorage` (atomic write, traversal
  rejection, app-generated keys), `S3Storage` fails closed, factory from settings.
- `backend/blackcoat/extract.py`: page-aware PDF text with pdfplumber (MIT), bounded pages and
  characters, explicit `ExtractionError`.
- `backend/blackcoat/uploads.py`:
  - `POST /matters/{id}/documents/upload` (multipart, title + PDF),
  - `POST /matters/{id}/documents/{doc_id}/versions/upload`,
  - `GET .../versions/{version_id}/content` (authorised download, audit event),
  - `GET .../versions/{version_id}/pages` (page text with page numbers).
  - Server-side SHA-256, declared MIME plus PDF header check, size limit, duplicate rejection,
    quarantine → available/rejected states, page rows, audit events, rate limit through cache.
  - Failed commit removes the stored file (`_commit_or_cleanup`).
- `models.py`: `DocumentPage`, new `quarantined` processing state. Migration
  `20261212_0005_document_pages`.
- Upload and approval writes now turn a database `IntegrityError` into a 409 instead of a 500
  (concurrent version or concurrent duplicate decision).

### Cache and rate limiting

- `backend/blackcoat/cache.py`: `KeyValueStore`, `NullStore`, `RedisStore`, cluster-safe
  `scoped_key` (`prefix:{scope}:name`), `build_store` for disabled/standalone/cluster/sentinel,
  `allow_request` fixed-window limiter that fails open only for throttling.
- `redis` and `psycopg` are optional extras; the lockfile was regenerated with pip-tools and
  hashes for dev + postgres.

### Frontend

- Document list with upload form, document detail with version table, per-version download link,
  extracted page list, professional review block, audit timeline, review controls and a
  "upload new version" form for owners/contributors.
- Defects found and fixed during the browser pass: stale empty-state text, review note never
  displayed, timeline not refreshed after a decision, duplicate detail request, cramped
  download link.

### PostgreSQL verification (real server, not SQLite)

- PostgreSQL 17.6 (portable binaries in the system temp folder) on `127.0.0.1:55432`.
- `scripts/verify_postgres_migrations.py` passed: upgrade to head with 9 tables and no metadata
  drift (`compare_type=True`), downgrade to base clean, second upgrade, unique constraints
  `uq_document_approval_reviewer` and `uq_document_page_number` present, indexes present,
  duplicate reviewer decision rejected, duplicate page number rejected, foreign key enforced.

## Test results (local)

Environment: Windows, Python 3.12.10, Node 24.19.0.

- Backend: ruff check and format clean; 55 tests pass; coverage 94.40% (85% gate).
- Alembic: upgrade/drift/downgrade on SQLite inside `test_migrations.py`, and the PostgreSQL run
  above.
- Frontend: lint, typecheck, 11 Vitest tests and production build pass.
- Browser (Freebuff local browser): login, matter dashboard, Documents tab, PDF upload with
  CSRF, hash display, 2-page extraction, download (200, `application/pdf`, 931 bytes, `%PDF-`
  header), reviewer approval with note, approval badge, timeline update, new version upload
  marking the earlier approval `APPROVED · SUPERSEDED`, dark and light themes, 1440x900 and
  390x844 widths with no horizontal overflow. No console errors.

## Not verified

- Remote GitHub Actions for this batch (no Actions access in this session).
- Malware scanning: quarantine is a state only; no engine is connected.
- Scanned PDFs without a text layer: extraction returns no text and the version is rejected.
- Real browser interaction on a physical mobile device (only emulated widths).
- Concurrent multi-process load: constraint behaviour is verified, but no parallel load test ran.

## Known limitations and outstanding risks

- Local storage only; S3/MinIO is a documented stub that fails closed.
- `migrations/` still carries minor Ruff findings; CI lint covers `backend/` only.
- Redis is disabled by default and no cluster was provisioned.
- Background processing is synchronous inside the request; large PDFs will need a worker.
- No OCR, no malware scanner, no encryption at rest, no immutable audit ledger.
- The development research endpoint must remain unavailable in production.

## Pending milestones

1. Background extraction worker with job state, plus Redis-backed job status.
2. Malware scanning integration and encryption at rest for uploaded originals.
3. OCR for scanned notices and orders.
4. Legal source registry, passages and evidence entities with provenance.
5. Deterministic citation identity and passage-support checks before a governed corpus.
6. PostgreSQL job in CI (the script exists; the workflow change needs review).
7. Admin MFA and session-management screens.

## Exact next engineering task

Move extraction out of the request: add a job table plus a worker entry point, keep the
quarantine state until extraction and scanning finish, and report job status to the frontend.
Keep PostgreSQL authoritative and the 85% coverage gate.
