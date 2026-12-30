"""Verify Redis TTLs, atomic counters, invalidation, isolation and outage behaviour.

Usage:
    BLACKCOAT_REDIS_URL=redis://127.0.0.1:6380/15 python scripts/verify_redis.py

The script flushes only the selected database. Use a dedicated test instance.
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import redis

from blackcoat.cache import RedisStore, allow_request, scoped_key


def main() -> int:
    url = os.environ.get("BLACKCOAT_REDIS_URL", "redis://127.0.0.1:6380/15")
    client = redis.Redis.from_url(url, socket_timeout=2)
    if client.ping() is not True:
        print("FAIL: Redis did not answer PING")
        return 1
    client.flushdb()
    store = RedisStore(client)

    store.set("blackcoat:{test}:value", "one", 30)
    assert store.get("blackcoat:{test}:value") == "one"
    store.delete("blackcoat:{test}:value")
    assert store.get("blackcoat:{test}:value") is None
    print("set, get and invalidation ok")

    store.set("blackcoat:{test}:ttl", "short", 1)
    time.sleep(1.2)
    assert store.get("blackcoat:{test}:ttl") is None
    print("TTL expiry ok")

    key = "blackcoat:{test}:counter"

    def increment(_: int) -> int:
        return store.incr(key, 60)

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(increment, range(500)))
    assert max(results) == 500 and client.get(key) == b"500"
    print("atomic counter ok: 500 increments")

    first = scoped_key("blackcoat", "matter-a", "upload:x")
    second = scoped_key("blackcoat", "matter-b", "upload:x")
    assert first != second
    assert first.startswith("blackcoat:{matter-a}") and second.startswith("blackcoat:{matter-b}")
    print("matter isolation keys ok")

    outage = redis.Redis(host="127.0.0.1", port=6399, socket_connect_timeout=0.2)
    broken = RedisStore(outage)
    assert allow_request(broken, "key", 1, 60) is True
    try:
        broken.get("key")
    except Exception:
        print("outage fails open only for throttling; direct cache call raises")
    else:
        print("FAIL: an unreachable Redis did not raise on a direct call")
        return 1

    client.delete(key)
    client.close()
    print("REDIS VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
