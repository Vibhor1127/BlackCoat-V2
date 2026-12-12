"""Verify the ClamAV scanner against a local daemon and the EICAR test file.

Usage:
    BLACKCOAT_CLAMAV_HOST=127.0.0.1 BLACKCOAT_CLAMAV_PORT=3310 \
        python scripts/verify_clamav.py

The EICAR string is harmless and is defined by the anti-virus industry for
testing detection. It is generated at runtime and not stored in the repository.
"""

import os
import sys

from blackcoat.scan import ClamAvScanner, ScannerUnavailableError

EICAR = (
    b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
)


def main() -> int:
    scanner = ClamAvScanner(
        host=os.environ.get("BLACKCOAT_CLAMAV_HOST", "127.0.0.1"),
        port=int(os.environ.get("BLACKCOAT_CLAMAV_PORT", "3310")),
        timeout_seconds=20,
    )
    try:
        clean = scanner.scan(b"%PDF-1.7\nsynthetic clean document\n")
        print(f"clean file: clean={clean.clean} engine={clean.engine}")
        if not clean.clean:
            print("FAIL: a clean file was reported infected")
            return 1

        # Embed EICAR in a PDF-like container, so the test also proves an
        # infected attachment inside an accepted file type is detected.
        infected = scanner.scan(b"%PDF-1.7\nstream\n" + EICAR + b"\nendstream\n")
        print(f"EICAR file: clean={infected.clean} signature={infected.signature}")
        if infected.clean or not infected.signature:
            print("FAIL: EICAR was not detected")
            return 1
    except ScannerUnavailableError as exc:
        print(f"FAIL: scanner unavailable: {exc}")
        return 1
    print("CLAMAV VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
