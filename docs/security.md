# Security model

## Current controls

- Default-deny deterministic Guard.
- Explicit CORS origins and methods.
- No frontend credentials.
- Environment-only secret loading.
- Production disables development research and interactive API documentation.
- Synthetic source is visibly unverified.
- External communications and professional approvals are always denied to models.

## Required before confidential data

Authentication, MFA for privileged users, RBAC plus matter-level policy, PostgreSQL migrations, encrypted object storage, malware scanning, immutable audit records, secret management, backup restoration, rate limiting, provider privacy review and a documented incident process.
