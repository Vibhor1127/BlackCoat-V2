"""Route-level tests for the protected grounded-answer contract."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.citations import citation_key
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    Base,
    InvestigationFinding,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterMembership,
    User,
)
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(_env_file=None, environment="test")
PASSWORD = "grounded-route-test-pass"  # noqa: S105
URL = "/api/v1/legal/answers/grounded"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> None:
    with TestingSession() as db:
        user = User(
            email="grounded-route@example.test",
            display_name="Grounded route",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        source = LegalSource(
            source_key="in:test:grounded-route",
            source_type="statute",
            title="The Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Test",
            jurisdiction="Synthetic Union",
            citation="CGST Act, 2017",
            citation_key="",
            verification_state="source_authentic",
        )
        db.add_all([user, source])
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


def session() -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login", json={"email": "grounded-route@example.test", "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def test_grounded_question_is_not_accepted_in_get_url() -> None:
    seed()
    client, _ = session()
    response = client.get(URL, params={"q": "records of input credit six years"})
    assert response.status_code == 405


def test_grounded_route_requires_authentication_and_csrf() -> None:
    seed()
    unauthenticated = TestClient(app).post(
        URL, json={"question": "records of input credit six years"}
    )
    assert unauthenticated.status_code == 401
    client, headers = session()
    missing_csrf = client.post(URL, json={"question": "records of input credit six years"})
    assert missing_csrf.status_code == 403
    ok = client.post(
        URL,
        json={"question": "records of input credit six years"},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text


def test_grounded_route_returns_exact_chain_and_rejects_unsupported_propositions() -> None:
    seed()
    client, headers = session()
    citation = "CGST Act, 2017, s. 9"
    response = client.post(
        URL,
        headers=headers,
        json={
            "question": "records of input credit six years",
            "jurisdiction": "Synthetic Union",
            "propositions": [
                {
                    "text": "A registered person must keep records of input credit.",
                    "citation": citation,
                },
                {
                    "text": "A registered person must pay tax under section 17.",
                    "citation": citation,
                },
                {
                    "text": "A registered person must pay tax under section 9.",
                    "citation": "CGST Act, 2017, s. 99",
                },
            ],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer_state"] == "evidence_boundary"
    assert body["citation_verified"] is True
    assert body["professional_review_required"] is True
    assert body["propositions_verified"] is False
    assert len(body["unsupported_propositions"]) == 2
    assert body["proposition_checks"][0]["supported"] is True
    assert body["proposition_checks"][1]["reason"] == "proposition_adds_uncited_statutory_reference"
    assert body["proposition_checks"][2]["supported"] is False
    assert "UNSUPPORTED_PROPOSITION_REJECTED" in body["blockers"]
    assert body["exact_passages"][0]["citation"] == citation
    verification = body["independent_verification"]
    assert verification["engine"] == "independent_verifier_v2"
    assert verification["dimensions"]["citation_authenticity"]["state"] == "verified"
    assert verification["dimensions"]["professional_approval"]["state"] == "blocked"
    assert verification["claims"][0]["status"] == "withheld"
    assert "professional_review_pending" in {
        issue["code"] for issue in verification["claims"][0]["issues"]
    }
    assert body["approval_blocked"] is True
    assert "UNRESOLVED_LEGAL_CLAIM_BLOCKS_APPROVAL" in body["blockers"]


def test_grounded_route_abstains_and_rejects_propositions_without_evidence() -> None:
    seed()
    client, headers = session()
    response = client.post(
        URL,
        headers=headers,
        json={
            "question": "criminal bail for a negotiable instrument offence",
            "propositions": [
                {
                    "text": "Bail must be granted under section 9.",
                    "citation": "CGST Act, 2017, s. 9",
                }
            ],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer_state"] == "abstained"
    assert body["exact_passages"] == []
    assert body["propositions_verified"] is False
    assert body["unsupported_propositions"]
    assert body["blockers"] == ["INSUFFICIENT_GOVERNED_EVIDENCE"]


def test_citation_identity_handles_lettered_rules_and_schedules() -> None:
    from blackcoat.citations import canonical_citation, verify_citation

    seed()
    with TestingSession() as db:
        rules_source = LegalSource(
            source_key="in:test:cgst-rules",
            source_type="rules",
            title="Central Goods and Services Tax Rules, 2017",
            short_title="CGST Rules, 2017",
            issuing_authority="Test",
            jurisdiction="Synthetic Union",
            citation="CGST Rules, 2017",
            citation_key="",
            verification_state="source_authentic",
        )
        db.add(rules_source)
        db.flush()
        rules_source.citation_key = citation_key("CGST Rules, 2017")
        rules_version = LegalSourceVersion(
            source_id=rules_source.id,
            version_label="Synthetic current",
            sha256="e" * 64,
            source_url="",
            retrieved_at=datetime(2026, 12, 17, tzinfo=UTC),
            effective_from=datetime(2026, 4, 1, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(rules_version)
        db.flush()
        db.add(
            LegalPassage(
                source_version_id=rules_version.id,
                page_number=1,
                paragraph_number=1,
                anchor="rule:138D",
                citation="CGST Rules, 2017, r. 138D",
                text="Facility for uploading information regarding detention of vehicle.",
                char_count=64,
                text_sha256="f" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="rule",
                review_state="pending",
            )
        )
        act_source = db.query(LegalSource).filter_by(short_title="CGST Act, 2017").one()
        act_version = db.query(LegalSourceVersion).filter_by(source_id=act_source.id).one()
        db.add(
            LegalPassage(
                source_version_id=act_version.id,
                page_number=2,
                paragraph_number=1,
                anchor="schedule:III",
                citation="CGST Act, 2017, Schedule III",
                text="Activities treated neither as a supply of goods nor services.",
                char_count=59,
                text_sha256="a" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="schedule",
                review_state="pending",
            )
        )
        db.commit()
        rule_check = verify_citation(db, "CGST Rules, 2017, r. 138D")
        assert canonical_citation("CGST Rules, 2017, r. 138D") == "cgst rules 2017 rule 138D"
        assert rule_check.source_authenticated is True
        assert rule_check.anchor == "rule:138D"
        assert rule_check.passage_id is not None
        schedule_check = verify_citation(db, "CGST Act, 2017, Schedule III")
        assert canonical_citation("CGST Act, 2017, Schedule III") == "cgst act 2017 schedule III"
        assert schedule_check.source_authenticated is True
        assert schedule_check.anchor == "schedule:III"
        assert schedule_check.passage_id is not None


def test_grounded_route_reads_matter_context_only_after_access_check() -> None:
    seed()
    with TestingSession() as db:
        user = db.query(User).filter_by(email="grounded-route@example.test").one()
        matter = Matter(
            reference="SYN-GROUNDED-001",
            title="Synthetic grounded context matter",
            jurisdiction="Synthetic Union",
            data_classification="approved_synthetic",
        )
        other = Matter(
            reference="SYN-GROUNDED-002",
            title="Unassigned synthetic matter",
            jurisdiction="Synthetic Union",
            data_classification="approved_synthetic",
        )
        db.add_all([matter, other])
        db.flush()
        db.add(
            MatterMembership(
                matter_id=matter.id,
                user_id=user.id,
                matter_role="owner",
                professional_authority=False,
            )
        )
        db.add(
            InvestigationFinding(
                matter_id=matter.id,
                kind="reviewed_fact",
                text="Synthetic invoice INV-1 records tax of INR 1000.",
                authority="professionally_reviewed",
                review_state="reviewed",
                created_by_id=user.id,
            )
        )
        db.add(
            InvestigationFinding(
                matter_id=matter.id,
                kind="candidate_fact",
                text="Recipient may not have received the services.",
                authority="staff_observation",
                review_state="unverified",
                created_by_id=user.id,
            )
        )
        db.add(
            InvestigationFinding(
                matter_id=matter.id,
                kind="missing_document",
                text="Supplier invoice copy for July 2026.",
                authority="staff_observation",
                review_state="unverified",
                created_by_id=user.id,
            )
        )
        db.commit()
        matter_id, other_id = matter.id, other.id
    client, headers = session()
    ok = client.post(
        URL,
        headers=headers,
        json={
            "question": "records of input credit six years",
            "matter_id": matter_id,
        },
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["established_facts"] == ["Synthetic invoice INV-1 records tax of INR 1000."]
    assert body["disputed_facts"] == [
        "Unreviewed candidate fact: Recipient may not have received the services."
    ]
    assert "Supplier invoice copy for July 2026." in body["missing_information"]
    assert "MATTER_FACTS_PARTLY_UNREVIEWED" in body["blockers"]
    assert body["citation_verified"] is True
    denied = client.post(
        URL,
        headers=headers,
        json={
            "question": "records of input credit six years",
            "matter_id": other_id,
        },
    )
    assert denied.status_code == 404
