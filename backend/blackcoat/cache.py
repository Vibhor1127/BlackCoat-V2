"""Redis-compatible cache and rate-limit abstraction.

PostgreSQL remains the authoritative store for records, permissions, approvals and
audit events. This layer only holds short-lived data, so a Redis failure degrades
performance but never changes an authorization decision.

Keys are built cluster-ready: related keys share one hash tag, so a future Redis
Cluster keeps them in the same slot.
"""

from functools import lru_cache
from typing import Protocol

from .config import Settings, get_settings


class KeyValueStore(Protocol):
    enabled: bool

    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
    def delete(self, key: str) -> None: ...
    def incr(self, key: str, ttl_seconds: int) -> int: ...


class NullStore:
    """Used when Redis is disabled. Never stores anything."""

    enabled = False

    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        return None

    def delete(self, key: str) -> None:
        return None

    def incr(self, key: str, ttl_seconds: int) -> int:
        return 0


class RedisStore:
    def __init__(self, client: object) -> None:
        self.enabled = True
        self._client = client

    def get(self, key: str) -> str | None:
        value = self._client.get(key)  # type: ignore[attr-defined]
        return value.decode() if isinstance(value, bytes) else value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._client.set(key, value, ex=ttl_seconds)  # type: ignore[attr-defined]

    def delete(self, key: str) -> None:
        self._client.delete(key)  # type: ignore[attr-defined]

    def incr(self, key: str, ttl_seconds: int) -> int:
        count = int(self._client.incr(key))  # type: ignore[attr-defined]
        if count == 1:
            self._client.expire(key, ttl_seconds)  # type: ignore[attr-defined]
        return count


def scoped_key(prefix: str, scope: str, name: str) -> str:
    """Build a cluster-safe key: `{scope}` is the hash tag shared by related keys."""
    return f"{prefix}:{{{scope}}}:{name}"


def build_store(settings: Settings) -> KeyValueStore:
    if settings.redis_mode == "disabled":
        return NullStore()
    try:
        import redis  # noqa: PLC0415 - optional dependency, imported only when enabled
    except ImportError:
        return NullStore()
    if settings.redis_mode == "cluster":
        client = redis.RedisCluster.from_url(settings.redis_url)
    elif settings.redis_mode == "sentinel":
        sentinel = redis.Sentinel.from_url(settings.redis_url)
        client = sentinel.master_for(settings.redis_sentinel_master)
    else:
        client = redis.Redis.from_url(
            settings.redis_url, socket_timeout=settings.redis_timeout_seconds
        )
    return RedisStore(client)


@lru_cache
def get_store() -> KeyValueStore:
    return build_store(get_settings())


def allow_request(
    store: KeyValueStore,
    key: str,
    limit: int,
    window_seconds: int,
) -> bool:
    """Fixed-window limit. A store failure allows the request: authorization is unaffected."""
    if limit <= 0:
        return True
    if not store.enabled:
        return True
    try:
        return store.incr(key, window_seconds) <= limit
    except Exception:
        return True
