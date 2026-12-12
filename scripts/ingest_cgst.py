"""Ingest the official CGST Act into the governed source registry.

Usage:
    BLACKCOAT_DATABASE_URL=sqlite:///./var/dev.db python scripts/ingest_cgst.py --pdf C:/tmp/legal/cgst-act-2017.pdf
    BLACKCOAT_DATABASE_URL=... python scripts/ingest_cgst.py --dry-run

The PDF hash must match the pinned manifest. The source version is immutable,
and the Act is marked source-authentic but not professionally reviewed.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import func, select

from blackcoat.citations import canonical_citation, citation_key
from blackcoat.config import get_settings
from blackcoat.database import get_session_factory
from blackcoat.legal_ingest import LegalIngestError, extract_statutory_passages
from blackcoat.models import LegalPassage, LegalSource, LegalSourceVersion, new_id
from blackcoat.storage import build_storage

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "legal_sources" / "cgst_act_2017.json"


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def load_source(manifest: dict, pdf_path: str | None) -> bytes:
    if pdf_path:
        data = Path(pdf_path).read_bytes()
    else:
        response = httpx.get(manifest["source_url"], timeout=60, follow_redirects=True)
        response.raise_for_status()
        data = response.content
    digest = hashlib.sha256(data).hexdigest()
    if digest != manifest["sha256"]:
        fail(f"source hash mismatch: got {digest}")
    return data


def ingest(db, manifest: dict, data: bytes) -> tuple[LegalSource, LegalSourceVersion, int]:
    digest = hashlib.sha256(data).hexdigest()
    source = db.scalar(select(LegalSource).where(LegalSource.source_key == manifest["source_key"]))
    if source is None:
        source = LegalSource(
            id=new_id(),
            source_key=manifest["source_key"],
            source_type=manifest["source_type"],
            title=manifest["title"],
            short_title=manifest["short_title"],
            issuing_authority=manifest["issuing_authority"],
            jurisdiction=manifest["jurisdiction"],
            citation=manifest["citation"],
            citation_key=citation_key(manifest["citation"]),
            canonical_url=manifest["canonical_url"],
            license_status=manifest["license_status"],
            reuse_allowed=manifest["reuse_allowed"],
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
    elif source.citation_key != citation_key(manifest["citation"]):
        fail("source citation identity conflicts with the registered source")

    existing = db.scalar(
        select(LegalSourceVersion).where(
            LegalSourceVersion.source_id == source.id,
            LegalSourceVersion.sha256 == digest,
        )
    )
    if existing is not None:
        count = db.scalar(
            select(func.count())
            .select_from(LegalPassage)
            .where(LegalPassage.source_version_id == existing.id)
        )
        return source, existing, int(count or 0)

    version_id = new_id()
    key = f"legal-sources/{source.id}/{version_id}/source.pdf"
    storage = build_storage(get_settings())
    storage.put(key, data)
    latest = db.scalar(
        select(LegalSourceVersion)
        .where(LegalSourceVersion.source_id == source.id)
        .order_by(LegalSourceVersion.retrieved_at.desc())
        .limit(1)
    )
    version = LegalSourceVersion(
        id=version_id,
        source_id=source.id,
        version_label=manifest["version_label"],
        sha256=digest,
        storage_key=key,
        media_type="application/pdf",
        byte_size=len(data),
        source_url=manifest["source_url"],
        retrieved_at=datetime.fromisoformat(manifest["retrieved_at"]).replace(tzinfo=UTC),
        effective_from=datetime.fromisoformat(manifest["effective_from"]).replace(tzinfo=UTC),
        acquisition_method=manifest["acquisition_method"],
        verification_state="source_authentic",
        professional_review_state="pending",
        supersedes_id=latest.id if latest else None,
    )
    db.add(version)
    db.flush()

    passages = extract_statutory_passages(data, act_label=manifest["act_label"])
    for item in passages:
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=item.page_number,
                paragraph_number=item.paragraph_number,
                anchor=item.anchor,
                citation=item.citation,
                text=item.text,
                char_count=len(item.text),
                text_sha256=item.text_sha256,
                source_verified=True,
            )
        )
    source.verification_state = "source_authentic"
    db.commit()
    return source, version, len(passages)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", help="local path to the official PDF")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    data = load_source(manifest, args.pdf)
    if args.dry_run:
        passages = extract_statutory_passages(data, act_label=manifest["act_label"])
        print(f"hash ok: {manifest['sha256']}")
        print(f"recognised passages: {len(passages)}")
        print(f"first: {passages[0].citation} page {passages[0].page_number}")
        print(f"sample: {passages[0].text[:300]!r}")
        return 0

    with get_session_factory()() as db:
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
