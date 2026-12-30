"""Evidence-grounded answer boundary and notice understanding tests."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from blackcoat.answers import build_evidence_grounded_answer
from blackcoat.citations import citation_key
from blackcoat.models import Base, LegalPassage, LegalSource, LegalSourceVersion
from blackcoat.notice_intelligence import analyze_notice, classify_notice, compare_prior_submission
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine)()


def _seed_answer_corpus(db) -> str:
    source = LegalSource(
        source_key="in:test:grounded-answer",
        source_type="statute",
        title="The Central Goods and Services Tax Act, 2017",
        short_title="CGST Act, 2017",
        issuing_authority="Test",
        jurisdiction="Synthetic Union",
        citation="CGST Act, 2017",
        citation_key="",
        verification_state="source_authentic",
    )
    db.add(source)
    db.flush()
    source.citation_key = citation_key("CGST Act, 2017")
    version = LegalSourceVersion(
        source_id=source.id,
        version_label="Synthetic current",
        sha256="c" * 64,
        source_url="",
        retrieved_at=datetime(2026, 12, 17, tzinfo=UTC),
        effective_from=datetime(2026, 4, 1, tzinfo=UTC),
        version_status="current",
        verification_state="source_authentic",
        professional_review_state="pending",
    )
    db.add(version)
    db.flush()
    db.add(
        LegalPassage(
            source_version_id=version.id,
            page_number=1,
            paragraph_number=1,
            anchor="section:9",
            citation="CGST Act, 2017, s. 9",
            text="A registered person must keep records of input credit for six years.",
            char_count=67,
            text_sha256="d" * 64,
            source_verified=True,
            source_authenticated=True,
            kind="section",
            section_number="9",
            review_state="pending",
        )
    )
    db.commit()
    return version.id


def test_grounded_answer_has_exact_chain_and_no_invented_conclusion() -> None:
    engine, db = _session()
    _seed_answer_corpus(db)
    answer = build_evidence_grounded_answer(
        db, "records of input credit six years", jurisdiction="Synthetic Union"
    )
    assert answer.answer_state == "evidence_boundary"
    assert [step["step"] for step in answer.statutory_chain] == [
        "FACT",
        "EVIDENCE",
        "LEGAL_ISSUE",
        "STATUTORY_PROVISION",
        "VERIFIED_AUTHORITY",
        "APPLICATION_TO_FACTS",
        "COUNTERARGUMENT",
        "REMEDY",
    ]
    assert answer.statutory_chain[0]["state"] == "blocked"
    assert answer.established_facts == ()
    assert answer.disputed_facts == ()
    assert answer.adverse_authorities == ()
    assert answer.professional_review_required is True
    assert answer.citation_verified is True
    assert "NO_VERIFIED_JUDICIAL_AUTHORITY_LINKED" in answer.blockers
    assert "FACTS_NOT_ESTABLISHED_FOR_APPLICATION" in answer.blockers
    assert "PROFESSIONAL_REVIEW_INCOMPLETE" in answer.blockers
    assert answer.exact_passages[0]["exact_text"].startswith("A registered person")
    assert answer.exact_passages[0]["version_sha256"] == "c" * 64
    assert answer.applicable_legal_period["jurisdictions"] == ["Synthetic Union"]
    db.close()
    engine.dispose()


def test_grounded_answer_abstains_when_evidence_is_absent() -> None:
    engine, db = _session()
    _seed_answer_corpus(db)
    answer = build_evidence_grounded_answer(db, "criminal bail for a negotiable instrument offence")
    assert answer.answer_state == "abstained"
    assert answer.statutory_chain == ()
    assert answer.exact_passages == ()
    assert answer.blockers == ("INSUFFICIENT_GOVERNED_EVIDENCE",)
    db.close()
    engine.dispose()


def test_gst_notice_extraction_never_declares_invalidity_or_deadline() -> None:
    text = (
        "GST ASMT-10 scrutiny notice dated 12/08/2026 issued by Joint Commissioner, "
        "State of Maharashtra, Jurisdiction: Mumbai North. Tax period FY 2023-24. "
        "It is alleged that there is a discrepancy of Rs. 1,25,000 between GSTR-1 and "
        "GSTR-3B returns. Demand of CGST Rs. 62,500 and SGST Rs. 62,500 under section 61. "
        "This notice is served on 15/08/2026."
    )
    result = analyze_notice(text)
    assert result.regime == "gst"
    assert result.notice_type == "ASMT-10"
    assert "61" in result.statutory_sections
    assert result.issuing_authority == "Joint Commissioner"
    assert result.jurisdiction_hint == "Mumbai North"
    assert result.issue_date == "2026-08-12"
    assert result.service_date == "2026-08-15"
    assert "2023-24" in result.tax_periods
    amounts = {row["amount"] for row in result.demands}
    assert {"125000.00", "62500.00"} <= amounts
    assert result.allegations
    assert result.validity_concluded is False
    assert result.binding_deadline_calculated is False
    assert result.limitation_review["status"] == "not_concluded"
    assert result.professional_review_required is True


def test_income_tax_notice_and_prior_submission_comparison() -> None:
    notice = (
        "Notice under section 148A and notice under section 143(2) dated 2026-09-01 "
        "issued by Income Tax Officer, jurisdiction: Circle 4 Delhi, Assessment Year 2024-25. "
        "It is alleged that there is non-disclosure of interest income of Rs. 50,000. "
        "Served on 03/09/2026. Tax penalty of Rs. 10,000 is proposed."
    )
    prior = (
        "Reply to the notice for section 148A and 143(2). The interest income of 50,000 "
        "was disclosed in the return. The penalty of 10,000 is not justified."
    )
    result = analyze_notice(notice, prior_submission_text=prior)
    assert result.regime == "income_tax"
    assert result.notice_type == "143(2)"
    assert "148A" in result.statutory_sections
    assert result.issue_date == "2026-09-01"
    assert result.service_date == "2026-09-03"
    assert result.prior_comparison is not None
    assert result.prior_comparison["merits_concluded"] is False
    assert result.prior_comparison["amounts_only_in_notice"] == []

    expanded_notice = notice + " A further demand of Rs. 2,75,000 is raised under section 156."
    comparison = compare_prior_submission(expanded_notice, prior)
    assert "156" in comparison["new_sections_in_notice"]
    assert "275000.00" in comparison["amounts_only_in_notice"]
    assert comparison["clarification_required"]
    assert comparison["merits_concluded"] is False


def test_missing_service_date_blocks_limitation_review_comment() -> None:
    text = (
        "DRC-01 show cause notice dated 01-10-2026 issued by Deputy Commissioner "
        "under section 73. Tax period April 2022 to March 2023. "
        "It is alleged that excess input credit of Rs. 9,000 was claimed."
    )
    result = analyze_notice(text)
    assert any("Service evidence is missing" in item for item in result.procedural_observations)
    assert any("Service date" in item for item in result.missing_information)
    assert result.limitation_review["binding_deadline_calculated"] is False
    assert classify_notice("DRC-01 show cause notice")["notice_type"] == "DRC-01"
    assert Decimal(result.demands[0]["amount"]) == Decimal("9000.0")
