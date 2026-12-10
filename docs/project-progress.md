# BlackCoat V2 project progress

Updated: 2026-12-10
Branch: `feat/m1-application-foundation`

## Completed and verified

- Milestone 0 remote CI proof: 16 passing tests, controlled failure observed, correction verified.
- Application CI is valid on `main` and uses SHA-pinned Node 24 actions, minimal permissions and checkout without persisted credentials.
- Genuine package-manager-generated lockfiles are committed:
  - `requirements-dev.lock` is hash-locked and installed with `pip --require-hashes`.
  - `frontend/package.json` uses exact direct-dependency versions and matches `frontend/package-lock.json`.
- Application CI run `48577669595` passed against feature-branch commit `06ea4af35d1bb4a39134f1716c67c1af8bd7a52c`:
  - Python 3.12.16 installation, Ruff formatting and lint all passed.
  - 22 backend tests passed with 94.49% coverage (85% gate preserved).
  - Node 24 installation and `npm ci` passed; npm reported zero vulnerabilities in its audit output.
  - Frontend lint, TypeScript type-check, 3 Vitest tests and Vite production build passed.
- FastAPI backend and React/TypeScript frontend are wired through the typed research API client.
- Authentication primitives, opaque hash-stored sessions, Admin/Staff roles and matter-level access are implemented and tested.
- The disabled-by-default NVIDIA NIM adapter has mocked contract tests; no real provider call or credential has been used.
- The temporary lockfile bootstrap workflow is removed from the feature branch.

## Implemented after the verified CI baseline (awaiting fresh CI)

- Alembic environment supports settings-driven CLI execution and caller-supplied test connections.
- Initial identity/session/matter migration has been corrected to match SQLAlchemy model uniqueness declarations.
- Migration test upgrades an isolated SQLite database to `head`, checks model/schema drift, downgrades to `base` and checks cleanup.

## Current architecture decisions

- Modular monolith for the initial application.
- FastAPI backend, React/TypeScript frontend and PostgreSQL as the intended transactional source of truth.
- SQLite is limited to local development and isolated tests; it is not the production database decision.
- AI output cannot approve professional work or perform external communications.
- Synthetic evidence remains explicitly labelled until governed legal sources are introduced.
- NVIDIA NIM remains isolated behind a provider adapter and BlackCoat Guard and is disabled without explicit configuration.
- Authentication failures are generic; unauthorised matter access returns 404 to avoid disclosing whether another matter exists.

## Outstanding bugs and security work

- The new migration test has not yet been executed in CI.
- PostgreSQL migration execution is not yet exercised by CI; SQLite cannot verify PostgreSQL-specific type behaviour.
- Session authentication still needs CSRF protection for state-changing cookie-authenticated requests, login rate limiting, session rotation and MFA for Admin.
- No production secret manager, object storage, malware scanning or immutable audit ledger exists yet.
- The development-only synthetic research header must remain unavailable in production.
- Do not send confidential client data to external inference by default.
- Do not commit credentials or real legal/client documents.

## Pending milestones

1. Run fresh Application CI for commit `08bc9332e3bef3dab7c3e6ac96e33e57b468449d` (plus this documentation commit) and fix real migration failures without lowering coverage.
2. Add PostgreSQL-backed CI migration validation once a reviewed CI change is authorised for `main`.
3. Add CSRF protection, login throttling/session lifecycle controls and corresponding tests.
4. Add versioned source/evidence entities with provenance and exact passage identifiers.
5. Bind research requests to authorised matters instead of the temporary standalone development route.
6. Add deterministic citation identity/support checks before any governed legal corpus is accepted.
7. Extend the professional frontend with authenticated session and matter selection flows.

## Exact next engineering task

Execute Application CI against the feature branch, inspect both job logs, correct any migration-test failure, and preserve the 85% backend coverage gate. No merge or deployment is authorised.
