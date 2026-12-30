"""Report the actual governed legal corpus from the configured database.

Usage:
    BLACKCOAT_DATABASE_URL=sqlite:///var/dev.db python scripts/inventory_legal_corpus.py --output data/legal_sources/corpus_inventory.json

The report records counts, hashes, review state and whether a stored original
exists. It does not approve sources or infer legal authority.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from blackcoat.config import get_settings
from blackcoat.database import get_session_factory
from blackcoat.models import (
    JudicialDecision,
    LegalPassage,
    LegalPassageReview,
    LegalSource,
    LegalSourceVersion,
    LegalVersionReview,
)
from sqlalchemy import func, select


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", help="write the inventory JSON to this path")
    args = parser.parse_args()
    settings = get_settings()
    with get_session_factory()() as db:
        sources = list(db.scalars(select(LegalSource).order_by(LegalSource.title)).all())
        rows = []
        for source in sources:
            versions = list(
                db.scalars(
                    select(LegalSourceVersion)
                    .where(LegalSourceVersion.source_id == source.id)
                    .order_by(LegalSourceVersion.effective_from.asc().nullsfirst())
                ).all()
            )
            version_rows = []
            for version in versions:
                passage_count = db.scalar(
                    select(func.count())
                    .select_from(LegalPassage)
                    .where(LegalPassage.source_version_id == version.id)
                )
                pending = db.scalar(
                    select(func.count())
                    .select_from(LegalPassage)
                    .where(
                        LegalPassage.source_version_id == version.id,
                        LegalPassage.review_state == "pending",
                    )
                )
                version_reviews = db.scalar(
                    select(func.count())
                    .select_from(LegalVersionReview)
                    .where(LegalVersionReview.source_version_id == version.id)
                )
                passage_reviews = db.scalar(
                    select(func.count())
                    .select_from(LegalPassageReview)
                    .join(LegalPassage, LegalPassage.id == LegalPassageReview.passage_id)
                    .where(LegalPassage.source_version_id == version.id)
                )
                storage_key = getattr(version, "storage_key", None)
                original_present = bool(storage_key) and (
                    Path(settings.storage_local_root) / storage_key
                ).is_file()
                version_rows.append(
                    {
                        "version_id": version.id,
                        "version_label": version.version_label,
                        "sha256": version.sha256,
                        "source_url": version.source_url,
                        "effective_from": version.effective_from.isoformat()
                        if version.effective_from
                        else None,
                        "effective_to": version.effective_to.isoformat()
                        if version.effective_to
                        else None,
                        "version_status": version.version_status,
                        "verification_state": version.verification_state,
                        "professional_review_state": version.professional_review_state,
                        "passages": int(passage_count or 0),
                        "pending_passage_reviews": int(pending or 0),
                        "version_review_records": int(version_reviews or 0),
                        "passage_review_records": int(passage_reviews or 0),
                        "original_file_present": original_present,
                    }
                )
            rows.append(
                {
                    "source_key": source.source_key,
                    "source_type": source.source_type,
                    "title": source.title,
                    "jurisdiction": source.jurisdiction,
                    "verification_state": source.verification_state,
                    "canonical_url": source.canonical_url,
                    "license_status": source.license_status,
                    "reuse_allowed": source.reuse_allowed,
                    "versions": version_rows,
                }
            )
        judicial_count = db.scalar(select(func.count()).select_from(JudicialDecision))
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "database_url_scheme": settings.database_url.split(":", 1)[0],
        "sources": rows,
        "totals": {
            "sources": len(rows),
            "source_versions": sum(len(row["versions"]) for row in rows),
            "passages": sum(
                version["passages"] for row in rows for version in row["versions"]
            ),
            "version_review_records": sum(
                version["version_review_records"]
                for row in rows
                for version in row["versions"]
            ),
            "passage_review_records": sum(
                version["passage_review_records"]
                for row in rows
                for version in row["versions"]
            ),
            "judicial_decisions": int(judicial_count or 0),
        },
        "reconciliation_note": (
            "Ingested originals with matching hashes are not professionally reviewed. "
            "Professional review records remain zero until a qualified reviewer approves "
            "the source and passage. Unlisted sources remain acquisition work, not implied coverage."
        ),
    }
    text = json.dumps(report, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
