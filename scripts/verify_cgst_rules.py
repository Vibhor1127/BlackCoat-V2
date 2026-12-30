"""Check the parsed CGST Rules corpus against the pinned official document.

Usage:
    BLACKCOAT_DATABASE_URL=postgresql+psycopg://.../blackcoat_bench \
        python scripts/verify_cgst_rules.py

Read-only. It checks counts, anchors, page provenance, the annexure skip and
citation resolution. It does not claim professional review.
"""

import sys

from blackcoat.citations import verify_citation
from blackcoat.database import get_session_factory
from blackcoat.models import LegalPassage, LegalSource, LegalSourceVersion
from sqlalchemy import func, select

EXPECTED_HASH = "9b617a6503706f98bf3e560b5f0e64c45c68df5c6221c1f8b73ba94bfe782aee"
EXPECTED_PASSAGES = 774
EXPECTED_BASE_RULES = 161
EXPECTED_RULE_ANCHORS = 187  # 161 base rules plus 26 inserted rules such as 31A and 142A
INSERTED_RULES = {
    "rule:10A",
    "rule:10B",
    "rule:31A",
    "rule:61A",
    "rule:107A",
    "rule:138A",
    "rule:142A",
    "rule:144A",
    "rule:96B",
}
SKIPPED_PAGES = range(155, 162)
TITLE_CHECKS = {
    "36": "Documentary requirements",
    "46": "Tax invoice",
    "107": "Certification of copies",
    "138": "Information to be furnished prior to commencement of movement",
    "139": "Inspection, search and seizure",
    "142": "Notice and order for demand",
    "154": "Disposal of proceeds",
    "162": "Procedure for compounding",
}


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def main() -> int:
    manifest_hash = EXPECTED_HASH

    with get_session_factory()() as db:
        source = db.scalar(select(LegalSource).where(LegalSource.source_key == "in:cbic:cgst-rules:2017"))
        if source is None:
            fail("the CGST Rules source is not registered")
        version = db.scalar(
            select(LegalSourceVersion).where(
                LegalSourceVersion.source_id == source.id,
                LegalSourceVersion.sha256 == manifest_hash,
            )
        )
        if version is None:
            fail("the pinned CGST Rules version is missing")
        if version.amended_at is None or version.amended_at.date().isoformat() != "2022-01-01":
            fail("the amended date is not recorded")
        if version.professional_review_state != "pending":
            fail("professional review must stay pending until a reviewer decides")

        count = db.scalar(
            select(func.count())
            .select_from(LegalPassage)
            .where(LegalPassage.source_version_id == version.id)
        )
        if count != EXPECTED_PASSAGES:
            fail(f"expected {EXPECTED_PASSAGES} passages, found {count}")
        rules = db.scalar(
            select(func.count(func.distinct(LegalPassage.anchor))).where(
                LegalPassage.source_version_id == version.id
            )
        )
        if rules != EXPECTED_RULE_ANCHORS:
            fail(f"expected {EXPECTED_RULE_ANCHORS} rule anchors, found {rules}")
        base_rules = db.scalar(
            select(func.count(func.distinct(LegalPassage.anchor))).where(
                LegalPassage.source_version_id == version.id,
                LegalPassage.anchor.op("~")(r"^rule:\d+$"),
            )
        )
        if base_rules != EXPECTED_BASE_RULES:
            fail(f"expected {EXPECTED_BASE_RULES} base rules, found {base_rules}")
        present = set(
            db.scalars(
                select(LegalPassage.anchor).where(
                    LegalPassage.source_version_id == version.id,
                    LegalPassage.anchor.in_(tuple(INSERTED_RULES)),
                )
            )
        )
        if present != INSERTED_RULES:
            fail(f"inserted rule anchors missing: {sorted(INSERTED_RULES - present)}")

        if db.scalar(
            select(func.count()).where(
                LegalPassage.source_version_id == version.id,
                LegalPassage.anchor == "rule:80",
            )
        ):
            fail("rule 80 was declared omitted but was extracted")

        for number, phrase in TITLE_CHECKS.items():
            text = db.scalar(
                select(LegalPassage.text)
                .where(
                    LegalPassage.source_version_id == version.id,
                    LegalPassage.anchor == f"rule:{number}",
                )
                .order_by(LegalPassage.page_number, LegalPassage.paragraph_number)
                .limit(1)
            )
            if text is None or phrase not in text:
                fail(f"rule {number} does not start with the expected title")

        skipped = db.scalar(
            select(func.count()).where(
                LegalPassage.source_version_id == version.id,
                LegalPassage.page_number.in_(tuple(SKIPPED_PAGES)),
            )
        )
        if skipped:
            fail(f"{skipped} passages come from skipped annexure pages")
        min_page, max_page = db.execute(
            select(func.min(LegalPassage.page_number), func.max(LegalPassage.page_number)).where(
                LegalPassage.source_version_id == version.id
            )
        ).one()
        if (min_page, max_page) != (4, 174):
            fail(f"page provenance is {min_page}-{max_page}, expected 4-174")

        for citation in ("CGST Rules 2017 r. 36", "Rule 139 of the CGST Rules, 2017"):
            found = verify_citation(db, citation)
            if found.status != "source_authenticated":
                fail(f"{citation} resolved to {found.status}")
            if not found.anchor or not found.anchor.startswith("rule:"):
                fail(f"{citation} did not resolve to a rule anchor")
        missing = verify_citation(db, "CGST Rules 2017 r. 999")
        if missing.status != "citation_not_found_in_source":
            fail(f"a missing rule resolved to {missing.status}")

        print(
            f"CGST Rules ok: {count} passages, {rules} rules, pages {min_page}-{max_page}, "
            f"hash {version.sha256[:12]}..., professional review pending"
        )
    print("CGST RULES VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
