# ADR 0005 — Redis-compatible cache layer that never holds authority

Date: 2026-12-12
Status: accepted

## Context

Uploads and future background document processing need short-lived shared state: rate
counters, job status and cached lookups. A cache that can change an authorization decision is
a security risk, and a cache keyed without care cannot move to Redis Cluster later.

## Decision

1. PostgreSQL stays authoritative for users, sessions, matters, documents, versions, approvals,
   pages and audit events. The cache holds no legal record and no permission.
2. `KeyValueStore` has two implementations today: `NullStore` (Redis disabled) and
   `RedisStore`. The Redis client is imported lazily, so the production install does not need
   the `redis` package unless the cache is enabled.
3. Deployment modes are configured, not hardcoded: `disabled`, `standalone`, `cluster`,
   `sentinel`. Cluster and sentinel construct real clients from `redis_url`.
4. Keys are cluster-ready: `prefix:{scope}:name`. The scope (user or matter id) is the hash tag,
   so all keys for one scope land in the same slot and multi-key work stays possible.
5. Rate limiting is fixed-window (`incr` + `expire` on first hit). If the store fails, the
   request is allowed, because a cache outage must not block authorised work. Authorization is
   still enforced by the database-backed permission checks on the same request.

## Consequences

- A Redis outage degrades throttling and caching, never access control.
- `NullStore` makes the default development setup work with no Redis server.
- Full Redis Cluster is deferred until measurements justify it; the key design and client
  factory already support it.
- Rate limits are per user per matter and are not a replacement for edge-level abuse controls.
