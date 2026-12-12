"""Object storage abstraction with a safe local development backend.

The application always generates storage keys itself. Keys supplied by a client are
never accepted, and a key that escapes the storage root is rejected.
"""

import re
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from .config import Settings, get_settings

KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9/_.-]{0,300}$")


class StorageError(RuntimeError):
    pass


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    """Filesystem storage for development and single-node deployment."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not KEY_PATTERN.match(key) or ".." in key:
            raise StorageError("Invalid storage key")
        path = (self._root / key).resolve()
        if path != self._root and self._root not in path.parents:
            raise StorageError("Storage key escapes the storage root")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".part")
        temporary.write_bytes(data)
        temporary.replace(path)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Storage:
    """Placeholder for S3/MinIO. It fails closed until a reviewed adapter exists."""

    def __init__(self) -> None:
        raise StorageError(
            "The S3 storage backend is not implemented; use the local backend for now"
        )


def build_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "local":
        return LocalStorage(settings.storage_local_root)
    raise StorageError(f"Unsupported storage backend: {settings.storage_backend}")


@lru_cache
def get_storage() -> Storage:
    return build_storage(get_settings())
