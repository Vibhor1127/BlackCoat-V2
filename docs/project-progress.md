# BlackCoat V2 project progress

Updated: 2026-12-10
Branch: `feat/m1-application-foundation`
Current verified commit: `be12f21c1823c44e368b2f1d05dadfcddb6253cc`

## Completed and verified

- Milestone 0 remote CI proof: 16 passing tests, controlled failure observed, correction verified.
- Application CI is valid on `main` and uses SHA-pinned Node 24 actions, minimal permissions and checkout without persisted credentials.
- Genuine package-manager-generated lockfiles are committed:
  - `requirements-dev.lock` is hash-locked and installed with `pip --require-hashes`.
  - `frontend/package.json` uses exact direct-dependency versions and matches `frontend/package-lock.json`.
- Application CI run `48605137816` passed against feature-branch commit `be12f21c1823c44e368b2f1d05dadfcddb6253cc`:
  - Python 3.12.16 installation, Ruff formatting and lint passed.
  - 26 backend tests passed with 95.08% coverage; the 85% gate remains enforced.
  - Alembic upgrade/schema-drift/downgrade validation passed on isolated SQLite.
  - Node 24.22.3 and npm 11.19.1 ran `npm ci`; npm reported zero vulnerabilities.
  - Frontend lint, TypeScript type-check, 4 Vitest tests and the Vite production build passed.
- FastAPI backend and React/TypeScript frontend are wired through the typed research API client.
- Authentication uses opaque hash-stored sessions, idle expiry, CSRF validation and login lockout controls.
- Negative security tests cover unauthenticated access, invalid credentials, lockout, CSRF rejection, invalid sessions and idle expiry.
- Admin/Staff roles and server-enforced matter-level access are implemented and tested.
- The frontend restores sessions, provides login/logout, lists server-authorised matters, supports matter selection and displays the synthetic research workspace.
- The disabled-by-default NVIDIA NIM adapter has mocked contract tests; no real provider call or credential has been used.
- The temporary lockfile bootstrap workflow is removed from the feature branch.

## Current architecture decisions

- Modular monolith for the initial application.
- FastAPI backend, React/TypeScript frontend and PostgreSQL as the intended transactional source of truth.
- SQLite is limited to local development and isolated tests; it is not the production database decision.
- AI output cannot approve professional work or perform external communications.
- Synthetic evidence remains explicitly labelled until governed legal sources are introduced.
- NVIDIA NIM remains isolated behind a provider adapter and BlackCoat Guard and is disabled without explicit configuration.
- Authentication failures are generic; unauthorised matter access returns 404 to avoid disclosing whether another matter exists.
- Frontend tests scope controls by semantic region where repeated labels are intentional.

## Outstanding bugs and security work

- PostgreSQL migration execution is not yet exercised by CI; SQLite cannot verify PostgreSQL-specific type behaviour.
- Admin MFA, session-management screens, production rate limiting and production cookie/deployment validation remain outstanding.
- No production secret manager, object storage, malware scanning or immutable audit ledger exists yet.
- Document upload, versioning and extraction/classification pipelines are not implemented.
- Legal evidence, source provenance and citation-verification entities are not implemented.
- The development-only synthetic research path must remain unavailable in production.
- Do not send confidential client data to external inference by default.
- Do not commit credentials or real legal/client documents.

## Pending milestones

1. Add PostgreSQL-backed migration/integration validation through a reviewed CI change when authorised.
2. Implement append-only audit events for authentication, matter access and future document actions.
3. Implement document metadata, immutable versions and processing-state models before object-storage integration.
4. Add legal source, passage and evidence entities with provenance and content hashes.
5. Bind research requests to an authorised matter and recorded evidence set.
6. Add deterministic citation identity and passage-support checks before accepting a governed corpus.
7. Add Admin MFA and session-management controls.
8. Expand the professional frontend for documents, evidence inspection and audit visibility.

## Exact next engineering task

Implement the audit-ledger and document-versioning data foundation with Alembic migration coverage, matter-level authorization tests and no external storage dependency. Preserve the 85% backend coverage gate. No merge or deployment is authorised.
