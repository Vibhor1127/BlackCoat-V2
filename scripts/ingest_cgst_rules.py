"""Ingest the CGST Rules, 2017 into the governed source registry.

Usage:
    BLACKCOAT_DATABASE_URL=... python scripts/ingest_cgst_rules.py \
        --pdf C:/tmp/legal/cgst-rules-2017.pdf
    python scripts/ingest_cgst_rules.py --pdf ... --dry-run

The PDF hash must match the pinned manifest. The CBIC consolidated text is a
convenience copy and has no legal force, so professional review stays pending.
"""

import argparse
import json
import sys
from pathlib import Path

from blackcoat.citations import canonical_citation
from blackcoat.database import get_session_factory
from blackcoat.legal_ingest import LegalIngestError
from ingest_cgst import _parse, fail, ingest, load_source, rebuild_passages

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data" / "legal_sources" / "cgst_rules_2017.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", help="local path to the official consolidated PDF")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="source manifest JSON")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--rebuild-passages", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    data = load_source(manifest, args.pdf)
    if args.dry_run:
        passages, report = _parse(data, manifest)
        print(f"hash ok: {manifest['sha256']}")
        print(f"recognised passages: {len(passages)}")
        print(f"rules: {len(report.sections)}; first: {passages[0].citation} page {passages[0].page_number}")
        print(f"sample: {passages[0].text[:300]!r}")
        return 0

    with get_session_factory()() as db:
        if args.rebuild_passages:
            rebuild_passages(db, manifest, data)
        else:
            source, version, count = ingest(db, manifest, data)
            print(f"source: {source.title}")
            print(f"canonical citation: {canonical_citation(manifest['citation'])}")
            print(f"version: {version.version_label} sha256={version.sha256}")
            print(f"passages: {count}")
    print("source authenticity: hash-verified; professional review: pending")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LegalIngestError as exc:
        fail(str(exc))

