# ADR 0008 — Encryption at rest and backup evaluation

Date: 2026-12-12
Status: proposed, not implemented

## Context

Local storage is suitable for development and one office node, but originals,
database records and audit events need protection and a tested recovery path
before confidential client data is accepted. No paid cloud storage is approved.

## Options considered

- **AES-256-GCM envelope encryption per object.** A random data key encrypts
  each file; a master key wraps it. The file header carries the key version and
  nonce, never the key. This allows key rotation without re-encrypting every
  file and keeps the database free of raw keys.
- **Full-disk encryption only.** Simple, but does not protect backups or a
  copied database file. It is a complement, not a replacement.
- **PostgreSQL TDE or a managed KMS.** Not available on the approved local
  stack; would add a vendor dependency.

## Recommended implementation

1. Add an optional `EncryptedLocalStorage` adapter using `cryptography` AESGCM
   with a versioned header (`BCE1`, key id, 12-byte nonce, ciphertext, tag).
2. Load the master key from an environment secret or operating-system secret
   store. Refuse to start in production without it.
3. Store the key id with each object so rotation is possible. Never log keys or
   plaintext.
4. Keep storage keys unchanged, so existing authorization and audit records
   remain valid.

## Backups and restoration

- PostgreSQL: `pg_dump` custom format plus WAL archiving for point-in-time
  recovery. Test restore into a separate database, then run the migration and
  concurrency verifiers.
- SQLite development: use the SQLite backup API, not a copy of a live file.
- Objects: versioned snapshots with a manifest of key, size and SHA-256.
- Keep an encrypted off-machine copy with a defined retention period.
- Run a restore drill before the first confidential matter and then on a fixed
  schedule. A backup that has not been restored is not evidence of recovery.

## Decision

Continue local storage for this batch. Implement envelope encryption and a
tested restore drill before confidential client material. S3/MinIO remains a
fail-closed abstraction; no paid storage is purchased.
