"""Structured answer drafting and the independent citation-verification boundary."""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.answers import (
    AnswerClaim,
    StructuredAnswer,
    draft_answer,
    verify_answer,
)
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import Base, LegalPassage, LegalSource, LegalSourceVersion, User
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
PASSWORD = "answer-test-password"  # noqa: S105 - synthetic test fixture only


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: Settings(environment="test")
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> tuple[str, str]:
    with TestingSession() as db:
        source = LegalSource(
            source_key="in:parliament:cgst-act:2017",
            source_type="statute",
            title="The Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Parliament of India",
            jurisdiction="India (Central)",
            citation="CGST Act, 2017",
            citation_key="",
            canonical_url="https://www.indiacode.nic.in/",
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
        version = LegalSourceVersion(
            source_id=source.id,
            version_label="synthetic",
            sha256="a" * 64,
            source_url="",
            retrieved_at=datetime(2026, 12, 13, tzinfo=UTC),
            effective_from=datetime(2017, 7, 1, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(version)
        db.flush()
        passage = LegalPassage(
            source_version_id=version.id,
            page_number=10,
            paragraph_number=1,
            anchor="section:16",
            citation="CGST Act, 2017, s. 16",
            text="Every registered person shall be entitled to take credit of input tax charged.",
            char_count=76,
            text_sha256="b" * 64,
            source_verified=True,
            source_authenticated=True,
            kind="section",
            section_number="16",
            review_state="pending",
        )
        db.add(passage)
        from blackcoat.citations import citation_key

        source.citation_key = citation_key("CGST Act, 2017")
        db.commit()
        return version.id, passage.id


def sign_in() -> TestClient:
    with TestingSession() as db:
        db.add(
            User(
                email="answer.staff@example.test",
                display_name="answer staff",
                password_hash=hash_password(PASSWORD),
                role="staff",
            )
        )
        db.commit()
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "answer.staff@example.test", "password": PASSWORD},
    )
    assert response.status_code == 200
    return client


def test_draft_quotes_exact_text_and_verifies_each_citation() -> None:
    _, passage_id = seed()
    with TestingSession() as db:
        answer = draft_answer(db, "credit of input tax charged")
        assert answer.answer_state == "evidence_found"
        assert len(answer.claims) == 1
        assert answer.claims[0].passage_id == passage_id
        assert answer.claims[0].text.startswith("Every registered person")
        assert answer.claims[0].verified is True
        assert answer.citation_verified is True
        assert answer.professional_reviewed is False
        assert any("not legal advice" in line for line in answer.limitations)


def test_answer_abstains_when_no_exact_passage_matches() -> None:
    seed()
    with TestingSession() as db:
        answer = draft_answer(db, "GST rate for electric vehicles")
        assert answer.answer_state == "abstained"
        assert answer.claims == ()
        assert answer.citation_verified is False
        assert answer.reason == "no_sufficient_term_overlap"


def test_tampered_citation_fails_independent_verification() -> None:
    _, passage_id = seed()
    tampered = StructuredAnswer(
        question="q",
        answer_state="evidence_found",
        summary="",
        claims=(
            AnswerClaim(
                text="Every registered person shall be entitled to take credit.",
                citation="CGST Act, 2017, s. 17",
                passage_id=passage_id,
                version_sha256="a" * 64,
                verified=True,
                reason="caller says verified",
            ),
        ),
        sources=(),
        limitations=(),
        citation_verified=True,
        professional_reviewed=False,
        generated_by="caller",
        reason="caller supplied",
    )
    with TestingSession() as db:
        report = verify_answer(db, tampered)
        assert report.verified is False
        assert report.unsupported == ("CGST Act, 2017, s. 17",)
        assert report.claims[0].supported is False


def test_answer_api_drafts_and_rechecks_caller_claims() -> None:
    _, passage_id = seed()
    client = sign_in()
    response = client.get("/api/v1/legal/answers/draft", params={"q": "input tax credit"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["answer_state"] == "evidence_found"
    assert payload["claims"][0]["verified"] is True

    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    bad = client.post(
        "/api/v1/legal/answers/verify",
        headers={"X-CSRF-Token": csrf},
        json={"claims": [{"citation": "CGST Act, 2017, s. 99", "passage_id": passage_id}]},
    )
    assert bad.status_code == 200
    assert bad.json()["verified"] is False
    assert bad.json()["unsupported"] == ["CGST Act, 2017, s. 99"]

    good = client.post(
        "/api/v1/legal/answers/verify",
        headers={"X-CSRF-Token": csrf},
        json={"claims": [{"citation": "CGST Act 2017 s. 16", "passage_id": passage_id}]},
    )
    assert good.status_code == 200
    assert good.json()["verified"] is True
