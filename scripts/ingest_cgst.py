"""Ingest the official CGST Act into the governed source registry.

Usage:
    BLACKCOAT_DATABASE_URL=... python scripts/ingest_cgst.py --pdf C:/tmp/legal/cgst-act-2017.pdf
    python scripts/ingest_cgst.py --dry-run
    python scripts/ingest_cgst.py --rebuild-passages

The PDF hash must match the pinned manifest. A source version is immutable.
Rebuilding extracted passages is allowed only before any professional review.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
from blackcoat.citations import canonical_citation, citation_key
from blackcoat.config import get_settings
from blackcoat.database import get_session_factory
from blackcoat.legal_ingest import (
    LegalIngestError,
    extract_rule_passages,
    extract_statutory_passages,
    validate_statutory_structure,
)
from blackcoat.models import (
    LegalPassage,
    LegalPassageReview,
    LegalSource,
    LegalSourceVersion,
    LegalVersionReview,
    new_id,
)
from blackcoat.storage import build_storage
from sqlalchemy import delete, func, select

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data" / "legal_sources" / "cgst_act_2017.json"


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


def _parse(data: bytes, manifest: dict):
    expected = manifest.get("expected_sections", 174)
    if manifest.get("unit") == "rule":
        passages = extract_rule_passages(
            data,
            rules_label=manifest["act_label"],
            expected_rules=expected,
            explicit_rules=tuple(manifest.get("explicit_rules", ())),
            omitted_rules=tuple(manifest.get("omitted_rules", ())),
            skip_pages=tuple(
                (int(start), int(end)) for start, end in manifest.get("skip_pages", ())
            ),
        )
    else:
        passages = extract_statutory_passages(
            data,
            act_label=manifest["act_label"],
            expected_sections=expected,
            required_schedules=tuple(manifest.get("required_schedules", ("I", "II", "III"))),
        )
    report = validate_statutory_structure(
        passages,
        expected_sections=expected,
        required_schedules=tuple(manifest.get("required_schedules", ())),
        omitted=tuple(manifest.get("omitted_rules", ())),
    )
    return passages, report


def _insert_passages(db, version: LegalSourceVersion, passages) -> int:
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
                source_authenticated=True,
                extraction_state=item.extraction_state,
                kind=item.kind,
                section_number=item.section_number,
                subsection_label=item.subsection_label,
                schedule_label=item.schedule_label,
                review_state="pending",
                professional_reviewed=False,
            )
        )
    return len(passages)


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

    passages, report = _parse(data, manifest)
    version_id = new_id()
    key = f"legal-sources/{source.id}/{version_id}/source.pdf"
    build_storage(get_settings()).put(key, data)
    latest = db.scalar(
        select(LegalSourceVersion)
        .where(LegalSourceVersion.source_id == source.id)
        .order_by(LegalSourceVersion.effective_from.desc().nullslast())
        .limit(1)
    )
    effective_from = datetime.fromisoformat(manifest["effective_from"]).replace(tzinfo=UTC)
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
        published_at=datetime.fromisoformat(manifest["published_at"]).replace(tzinfo=UTC),
        effective_from=effective_from,
        amended_at=datetime.fromisoformat(manifest["amended_at"]).replace(tzinfo=UTC)
        if manifest.get("amended_at")
        else None,
        acquisition_method=manifest["acquisition_method"],
        verification_state="source_authentic",
        professional_review_state="pending",
        version_status="current",
        supersedes_id=latest.id if latest else None,
    )
    db.add(version)
    db.flush()
    for previous in db.scalars(
        select(LegalSourceVersion).where(
            LegalSourceVersion.source_id == source.id,
            LegalSourceVersion.id != version.id,
            LegalSourceVersion.version_status == "current",
        )
    ).all():
        previous.version_status = "superseded"
        previous.superseded_by_id = version.id
        if previous.effective_to is None:
            previous.effective_to = effective_from
    count = _insert_passages(db, version, passages)
    source.verification_state = "source_authentic"
    db.commit()
    print(
        f"structure: {report.passage_count} passages, {len(report.sections)} sections, "
        f"{len(report.schedules)} schedules, {report.subsections} subsections, "
        f"{report.provisos} provisos, {report.explanations} explanations, "
        f"pages {report.first_page}-{report.last_page}"
    )
    if report.warnings:
        print("warnings: " + "; ".join(report.warnings))
    return source, version, count


def rebuild_passages(db, manifest: dict, data: bytes) -> int:
    digest = hashlib.sha256(data).hexdigest()
    version = db.scalar(select(LegalSourceVersion).where(LegalSourceVersion.sha256 == digest))
    if version is None:
        fail("no ingested version with this hash exists")
    reviews = db.scalar(
        select(func.count())
        .select_from(LegalVersionReview)
        .where(LegalVersionReview.source_version_id == version.id)
    )
    passage_reviews = db.scalar(
        select(func.count())
        .select_from(LegalPassageReview)
        .join(LegalPassage, LegalPassageReview.passage_id == LegalPassage.id)
        .where(LegalPassage.source_version_id == version.id)
    )
    if reviews or passage_reviews:
        fail("cannot rebuild passages after a professional review exists")
    passages, report = _parse(data, manifest)
    db.execute(delete(LegalPassage).where(LegalPassage.source_version_id == version.id))
    count = _insert_passages(db, version, passages)
    db.commit()
    print(
        f"rebuilt {count} passages; {len(report.sections)} sections, "
        f"{len(report.schedules)} schedules, pages {report.first_page}-{report.last_page}"
    )
    return count


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", help="local path to the official PDF")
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
        print(f"sections: {len(report.sections)}; schedules: {report.schedules}")
        print(f"first: {passages[0].citation} page {passages[0].page_number}")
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
