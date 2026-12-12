# BlackCoat V2 project progress

Updated: 2026-12-12
Branch: `feat/m1-application-foundation`
Base commit: `952789acbadb759aef053ade810182e3e442ac3e` (last remote commit; remote CI not
observed from this session).

## Completed and verified (earlier batches)

- Milestone 0 remote CI proof and valid Application CI on `main`.
- Genuine lockfiles: hash-locked `requirements-dev.lock`, exact `frontend/package.json` with
  `package-lock.json`.
- Application CI run `48605137816` passed against `be12f21` (Python, Ruff, tests, coverage gate,
  Alembic upgrade/drift/downgrade, Node lint/typecheck/tests/build).
- FastAPI backend, React/TypeScript frontend, opaque hash-stored sessions, CSRF, lockout,
  matter-level authorization, immutable document versions, audit ledger.
- Disabled-by-default NVIDIA NIM adapter with mocked contract tests.
- Batch `952789a`: action-level matter permissions (`document.read`, `document.write`,
  `audit.read`) and the document-scoped audit timeline endpoint.

## This batch — document screens and exact-version approvals (locally verified)

Frontend document management (Priority A):

- `frontend/src/DocumentPanel.tsx` and `frontend/src/documents.css`: matter document list,
  document detail, immutable version table, audit timeline, error/empty/loading states and
  keyboard-focusable controls.
- `frontend/src/api.ts`: typed `listDocuments`, `getDocument`, `documentTimeline`,
  `recordApproval` and the document/approval view types.
- `frontend/src/App.tsx`: side navigation switches between Research and Documents for the
  selected matter; crumb shows the active section.
- A viewer-role response to the timeline endpoint (403) shows a restricted notice instead of an
  error. The server stays authoritative.

Exact-version approvals (Priority B):

- `backend/blackcoat/models.py`: `DocumentApproval` and `ApprovalDecision`.
- `backend/blackcoat/permissions.py`: new `document.approve` action. Contributors no longer hold
  every action; owners and reviewers can approve.
- `backend/blackcoat/documents.py`:
  - `GET /matters/{id}/documents/{document_id}/approvals`
  - `POST /matters/{id}/documents/{document_id}/versions/{version_id}/approvals`
  - Latest-version-only review, no self-approval, one decision per approver per version,
    `superseded` flag for earlier-version approvals, `approval_state` on the document view.
  - Audit events `document.version_approved` / `document.version_rejected`.
- `backend/blackcoat/matters.py`: matter views now include the caller's `matter_role`.
- Migration `20261212_0004_document_approvals`.
- ADR `docs/adr/0003-exact-version-approvals.md` explains the decision.
- Reviewer UI: approve/reject with an optional note, shown only when the server-reported role
  allows approval and the latest version was uploaded by another user.

## Test results (local, this batch)

Environment: Windows, Python 3.12.10 (venv), Node 24.19.0.

- Backend: `ruff check backend` passed; `ruff format --check backend` passed.
- Backend: 42 tests passed, coverage 96.51% (85% gate enforced).
- Alembic: upgrade to head, model/schema drift check and downgrade to base passed inside
  `test_migrations.py`.
- Frontend: `npm run lint`, `npm run typecheck`, 8 Vitest tests and `npm run build` passed.
- Runtime smoke: uvicorn health returned `{"status":"ok","ai_enabled":false}`; unauthenticated
  document request returned 401; Vite dev server served the app (HTTP 200).

## Not verified

- Remote GitHub Actions run for this batch (no Actions access in this session).
- PostgreSQL execution of migration `20261212_0004` (SQLite only locally).
- The new document and approval screens were not opened in a real browser or checked for visual
  regression. Only jsdom tests and a dev-server HTTP check were run.
- Upload, binary storage, extraction and real legal sources remain unimplemented.

## Known limitations and outstanding risks

- Approvals are metadata only; there is no approval inbox, no notification and no admin UI.
- `migrations/` still has minor Ruff findings and CI lint covers `backend/` only.
- No object storage, malware scanning or immutable audit ledger exists yet.
- The development research endpoint must stay unavailable in production.
- `document_approvals` has no PostgreSQL-specific index or constraint validation yet.

## Pending milestones

1. PostgreSQL-backed migration and integration validation through a reviewed CI change.
2. Secure multipart upload with a storage abstraction, MIME validation, size limits, hashing on
   the server and quarantine states.
3. Legal source, passage and evidence entities with provenance and content hashes.
4. Deterministic citation identity and passage-support checks before a governed corpus.
5. Redis abstraction for rate limiting and caching (standalone first, cluster-ready keys).
6. Admin MFA and session-management screens.

## Exact next engineering task

Priority C: secure document ingestion. Add a storage abstraction (local dev backend first),
multipart upload with server-side SHA-256, media-type and size validation, quarantine state
before `available`, authorized download, and page-aware PDF extraction with source-page
provenance. Keep the 85% coverage gate and do not enable external inference.
