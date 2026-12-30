"""Positive, negative and bypass regression tests for verifier integration."""

from __future__ import annotations

from datetime import UTC, date, datetime

from blackcoat.answers import AnswerClaim, StructuredAnswer, verify_answer
from blackcoat.citations import citation_key
from blackcoat.models import Base, LegalPassage, LegalSource, LegalSourceVersion
from blackcoat.verification_integration import verify_grounded_passages
from blackcoat.verifier import AuthorityReference, VerifiedPassage, verify_authorities
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

SHA = "a" * 64


def _session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _seed_passage(
    db,
    *,
    reviewed: bool,
    version_status: str = "current",
    jurisdiction: str = "India (Central)",
    effective_from: datetime | None = None,
):
    source = LegalSource(
        source_key="in:test:verification",
        source_type="statute",
        title="The Central Goods and Services Tax Act, 2017",
        short_title="CGST Act, 2017",
        issuing_authority="Test",
        jurisdiction=jurisdiction,
        citation="CGST Act, 2017",
        citation_key="",
        verification_state="source_authentic",
    )
    db.add(source)
    db.flush()
    source.citation_key = citation_key(source.citation)
    version = LegalSourceVersion(
        source_id=source.id,
        version_label="v1",
        sha256=SHA,
        source_url="",
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        effective_from=effective_from or datetime(2026, 1, 1, tzinfo=UTC),
        version_status=version_status,
        verification_state="source_authentic",
        professional_review_state="approved" if reviewed else "pending",
    )
    db.add(version)
    db.flush()
    text = "A synthetic registered person must keep a synthetic tax record."
    passage = LegalPassage(
        source_version_id=version.id,
        page_number=1,
        paragraph_number=1,
        anchor="section:16",
        citation="CGST Act, 2017, s. 16",
        text=text,
        char_count=len(text),
        text_sha256=__import__("hashlib").sha256(text.encode()).hexdigest(),
        source_verified=True,
        source_authenticated=True,
        kind="section",
        section_number="16",
        review_state="accepted" if reviewed else "pending",
        professional_reviewed=reviewed,
    )
    db.add(passage)
    db.commit()
    return source, version, passage


def _row(passage, version) -> dict[str, object]:
    return {
        "passage_id": passage.id,
        "citation": passage.citation,
        "version_sha256": version.sha256,
        "exact_text": passage.text,
        "arguably_inapplicable": False,
        "adverse_authority": False,
    }


def test_fully_verified_passage_is_approved_and_bound_to_exact_evidence() -> None:
    db = _session()
    _source, version, passage = _seed_passage(db, reviewed=True)
    result = verify_grounded_passages(
        db, [_row(passage, version)], question="synthetic record", as_of=date(2026, 6, 1)
    )
    assert result["claims"][0]["status"] == "approved"
    assert result["withheld_claim_ids"] == []
    assert result["approval_blocked"] is False
    assert result["dimensions"]["citation_authenticity"]["state"] == "verified"
    assert result["dimensions"]["legal_applicability"]["state"] == "checked"
    assert result["dimensions"]["professional_approval"]["state"] == "ready"
    binding = result["binding_sha256"]
    again = verify_grounded_passages(
        db, [_row(passage, version)], question="synthetic record", as_of=date(2026, 6, 1)
    )
    assert again["binding_sha256"] == binding


def test_quote_citation_and_hash_tampering_are_withheld_without_display() -> None:
    db = _session()
    _source, version, passage = _seed_passage(db, reviewed=True)
    forged = _row(passage, version)
    forged["exact_text"] = "The law always allows a refund."
    forged["citation"] = "CGST Act, 2017, s. 99"
    forged["version_sha256"] = "b" * 64
    result = verify_grounded_passages(db, [forged], question="synthetic record")
    codes = {issue["code"] for issue in result["claims"][0]["issues"]}
    assert {"quote_not_in_passage", "citation_identity_mismatch", "version_hash_mismatch"} <= codes
    assert result["displayable_passage_ids"] == []
    assert result["approval_blocked"] is True
    assert result["dimensions"]["citation_authenticity"]["state"] == "failed"


def test_source_change_invalidates_previous_verification_binding() -> None:
    db = _session()
    _source, version, passage = _seed_passage(db, reviewed=True)
    first_row = _row(passage, version)
    first = verify_grounded_passages(db, [first_row], question="synthetic record")
    assert first["approval_blocked"] is False
    version.sha256 = "c" * 64
    db.commit()
    stale = verify_grounded_passages(db, [first_row], question="synthetic record")
    assert stale["binding_sha256"] != first["binding_sha256"]
    assert any(issue["code"] == "version_hash_mismatch" for issue in stale["claims"][0]["issues"])


def test_pending_review_keeps_source_visible_but_blocks_professional_approval() -> None:
    db = _session()
    _source, version, passage = _seed_passage(db, reviewed=False)
    result = verify_grounded_passages(db, [_row(passage, version)], question="synthetic record")
    assert result["claims"][0]["status"] == "withheld"
    assert "professional_review_pending" in {
        issue["code"] for issue in result["claims"][0]["issues"]
    }
    assert result["displayable_passage_ids"] == [passage.id]
    assert result["dimensions"]["citation_authenticity"]["state"] == "verified"
    assert result["dimensions"]["professional_approval"]["state"] == "blocked"
    assert result["approval_blocked"] is True


def test_jurisdiction_and_historical_version_are_checked() -> None:
    db = _session()
    _source, version, passage = _seed_passage(
        db,
        reviewed=True,
        jurisdiction="Synthetic State",
        effective_from=datetime(2027, 1, 1, tzinfo=UTC),
    )
    result = verify_grounded_passages(
        db,
        [_row(passage, version)],
        question="synthetic record",
        as_of=date(2026, 6, 1),
        jurisdiction="Other Country",
    )
    codes = {issue["code"] for issue in result["claims"][0]["issues"]}
    assert {"jurisdiction_mismatch", "version_inapplicable"} <= codes


def test_adverse_authority_is_preserved_even_when_other_claim_is_withheld() -> None:
    db = _session()
    _source, version, passage = _seed_passage(db, reviewed=True)
    result = verify_grounded_passages(
        db,
        [_row(passage, version)],
        question="synthetic record",
        adverse_passage_ids=["adverse-authority-1"],
    )
    assert result["adverse_authorities_preserved"] == ["adverse-authority-1"]


def test_verifier_authority_reference_requires_exact_version_and_review() -> None:
    passage = VerifiedPassage(
        passage_id="p1",
        citation="Synthetic Act s. 1",
        exact_text="A synthetic duty applies.",
        version_sha256=SHA,
        jurisdiction="India",
        professional_reviewed=True,
    )
    ok = verify_authorities(
        [
            AuthorityReference(
                authority_id="a1",
                citation="Synthetic Act s. 1",
                passage_id="p1",
                version_sha256=SHA,
                quoted_text="A synthetic duty applies.",
            )
        ],
        passages=[passage],
    )
    assert ok.claims[0].status == "approved"
    bad = verify_authorities(
        [
            AuthorityReference(
                authority_id="a1",
                citation="Synthetic Act s. 1",
                passage_id="p1",
                version_sha256="b" * 64,
            )
        ],
        passages=[passage],
    )
    assert bad.claims[0].status == "withheld"
    assert "version_hash_mismatch" in {issue.code for issue in bad.claims[0].issues}


def test_structured_answer_recheck_rejects_forged_quote_and_version_hash() -> None:
    db = _session()
    _source, version, passage = _seed_passage(db, reviewed=True)
    answer = StructuredAnswer(
        question="q",
        answer_state="evidence_found",
        summary="",
        claims=(
            AnswerClaim(
                text="A forged quotation of the statute.",
                citation=passage.citation,
                passage_id=passage.id,
                version_sha256=version.sha256,
                verified=False,
                reason="",
            ),
        ),
        sources=(),
        limitations=(),
        citation_verified=False,
        professional_reviewed=False,
        generated_by="test",
        reason="test",
    )
    report = verify_answer(db, answer)
    assert report.verified is False
    assert report.claims[0].reason == "quote_not_in_passage"

    wrong_version = StructuredAnswer(
        question="q",
        answer_state="evidence_found",
        summary="",
        claims=(
            AnswerClaim(
                text=passage.text,
                citation=passage.citation,
                passage_id=passage.id,
                version_sha256="f" * 64,
                verified=False,
                reason="",
            ),
        ),
        sources=(),
        limitations=(),
        citation_verified=False,
        professional_reviewed=False,
        generated_by="test",
        reason="test",
    )
    assert verify_answer(db, wrong_version).claims[0].reason == "version_hash_mismatch"
