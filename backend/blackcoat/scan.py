"""Malware scanning boundary for uploaded documents.

The scanner fails closed. If no scanner is configured, or the scanner cannot be
reached, the file stays quarantined and is never released to viewers.

ClamAV is used through its INSTREAM protocol over a local socket. For a daemon
on the same host this avoids writing quarantined files to a second location.
"""

import socket
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from .config import Settings, get_settings

CHUNK_SIZE = 64 * 1024


class ScannerUnavailableError(RuntimeError):
    """The scanner could not give a trustworthy answer; the file must stay closed."""


@dataclass(frozen=True)
class ScanResult:
    clean: bool
    engine: str
    signature: str | None = None


class MalwareScanner(Protocol):
    name: str

    def scan(self, data: bytes) -> ScanResult: ...


class UnavailableScanner:
    """No engine configured. Every file remains quarantined."""

    name = "unavailable"

    def scan(self, data: bytes) -> ScanResult:
        raise ScannerUnavailableError("No malware scanner is configured")


class ClamAvScanner:
    """Minimal ClamAV INSTREAM client with a bounded response."""

    name = "clamav"

    def __init__(self, host: str, port: int, timeout_seconds: float) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout_seconds

    def scan(self, data: bytes) -> ScanResult:
        try:
            with socket.create_connection(
                (self._host, self._port), timeout=self._timeout
            ) as connection:
                connection.settimeout(self._timeout)
                connection.sendall(b"zINSTREAM\0")
                for start in range(0, len(data), CHUNK_SIZE):
                    chunk = data[start : start + CHUNK_SIZE]
                    connection.sendall(len(chunk).to_bytes(4, "big") + chunk)
                connection.sendall(b"\x00\x00\x00\x00")
                response = self._read_response(connection)
        except (OSError, TimeoutError) as exc:
            raise ScannerUnavailableError("ClamAV is unreachable") from exc

        text = response.decode("utf-8", errors="replace").strip("\0").strip()
        if text.endswith("OK"):
            return ScanResult(clean=True, engine=self.name)
        if "FOUND" in text:
            signature = text.split(": ", 1)[-1].removesuffix(" FOUND").strip()
            return ScanResult(clean=False, engine=self.name, signature=signature or None)
        raise ScannerUnavailableError("ClamAV returned an unrecognised reply")

    def _read_response(self, connection: socket.socket) -> bytes:
        buffer = bytearray()
        while b"\0" not in buffer and len(buffer) < 4096:
            piece = connection.recv(1024)
            if not piece:
                break
            buffer.extend(piece)
        if not buffer:
            raise ScannerUnavailableError("ClamAV closed the connection without a reply")
        return bytes(buffer)


def build_scanner(settings: Settings) -> MalwareScanner:
    if settings.malware_scan_backend == "clamav":
        return ClamAvScanner(
            settings.clamav_host, settings.clamav_port, settings.clamav_timeout_seconds
        )
    return UnavailableScanner()


@lru_cache
def get_scanner() -> MalwareScanner:
    return build_scanner(get_settings())
