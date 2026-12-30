"""Storage-boundary and cache-abstraction tests."""

from pathlib import Path

import pytest
from blackcoat.cache import (
    NullStore,
    RedisStore,
    allow_request,
    build_store,
    scoped_key,
)
from blackcoat.config import Settings
from blackcoat.storage import LocalStorage, S3Storage, StorageError, build_storage


class FakeStore:
    enabled = True

    def __init__(self) -> None:
        self.counters: dict[str, int] = {}
        self.values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)

    def incr(self, key: str, ttl_seconds: int) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]


class BrokenStore(FakeStore):
    def incr(self, key: str, ttl_seconds: int) -> int:
        raise ConnectionError("redis unavailable")


def test_local_storage_round_trip_and_delete(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "objects")
    storage.put("matters/m1/documents/d1/original.pdf", b"%PDF-1.4 test")
    assert storage.exists("matters/m1/documents/d1/original.pdf")
    assert storage.get("matters/m1/documents/d1/original.pdf") == b"%PDF-1.4 test"
    storage.delete("matters/m1/documents/d1/original.pdf")
    assert not storage.exists("matters/m1/documents/d1/original.pdf")


@pytest.mark.parametrize(
    "key",
    ["../escape.pdf", "matters/../../escape.pdf", "/absolute.pdf", "Upper.pdf", "a" * 400],
)
def test_local_storage_rejects_unsafe_keys(tmp_path: Path, key: str) -> None:
    storage = LocalStorage(tmp_path / "objects")
    with pytest.raises(StorageError):
        storage.put(key, b"data")


def test_storage_factory_is_fail_closed(tmp_path: Path) -> None:
    local = build_storage(
        Settings(environment="test", storage_backend="local", storage_local_root=str(tmp_path))
    )
    assert isinstance(local, LocalStorage)
    with pytest.raises(StorageError):
        build_storage(Settings(environment="test", storage_backend="s3"))
    with pytest.raises(StorageError):
        S3Storage()


def test_scoped_key_keeps_related_keys_in_one_slot() -> None:
    upload = scoped_key("blackcoat", "user-1", "upload:m1")
    read = scoped_key("blackcoat", "user-1", "read:m1")
    assert upload == "blackcoat:{user-1}:upload:m1"
    assert upload.split("}")[0] == read.split("}")[0]
    assert scoped_key("bc", "matter-2", "x") != scoped_key("bc", "matter-3", "x")


def test_null_store_and_disabled_configuration_store_nothing() -> None:
    store = build_store(Settings(environment="test", redis_mode="disabled"))
    assert isinstance(store, NullStore)
    assert store.get("k") is None
    store.set("k", "v", 10)
    assert store.get("k") is None
    assert store.incr("k", 10) == 0
    assert allow_request(store, "k", 1, 60) is True


def test_rate_limit_counts_within_a_window() -> None:
    store = FakeStore()
    assert allow_request(store, "k", 2, 60) is True
    assert allow_request(store, "k", 2, 60) is True
    assert allow_request(store, "k", 2, 60) is False
    assert allow_request(store, "other", 2, 60) is True


def test_rate_limit_fails_open_but_never_for_authorization() -> None:
    assert allow_request(BrokenStore(), "k", 1, 60) is True
    assert allow_request(FakeStore(), "k", 0, 60) is True


def test_redis_store_uses_byte_safe_get_and_expiry() -> None:
    class Client:
        def __init__(self) -> None:
            self.store: dict[str, bytes] = {}
            self.expiries: dict[str, int] = {}

        def get(self, key: str) -> bytes | None:
            return self.store.get(key)

        def set(self, key: str, value: str, ex: int) -> None:
            self.store[key] = value.encode()
            self.expiries[key] = ex

        def delete(self, key: str) -> None:
            self.store.pop(key, None)

        def incr(self, key: str) -> int:
            self.store[key] = str(int(self.store.get(key, b"0")) + 1).encode()
            return int(self.store[key])

        def expire(self, key: str, ttl: int) -> None:
            self.expiries[key] = ttl

    store = RedisStore(Client())
    store.set("k", "v", 30)
    assert store.get("k") == "v"
    assert store.incr("counter", 60) == 1
    assert store.incr("counter", 60) == 2
    assert store.get("counter") == "2"
    store.delete("k")
    assert store.get("k") is None
