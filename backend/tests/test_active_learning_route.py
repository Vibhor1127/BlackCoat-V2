"""Operational active-learning queue and review route tests."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    DraftComment,
    DraftDocument,
    DraftRevision,
    EvidenceBundle,
    InvestigationFinding,
    LearningExample,
    LegalAuthorityLink,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterMembership,
    ProfessionalEvaluation,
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
PASSWORD = "learning-route-test-pass"  # noqa: S105


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as db:
        yield db


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> dict[str, str]:
    with TestingSession() as db:
        papa = User(
            email="papa-learning@example.test",
            display_name="Papa",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        staff = User(
            email="staff-learning@example.test",
            display_name="Staff",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        matter = Matter(
            reference="LEARN-1", title="Learning matter", jurisdiction="India (Central)"
        )
        db.add_all([papa, staff, matter])
        db.flush()
        db.add(
            MatterMembership(
                matter_id=matter.id,
                user_id=papa.id,
                matter_role="owner",
                professional_authority=True,
            )
        )
        db.add(
            MatterMembership(
                matter_id=matter.id,
                user_id=staff.id,
                matter_role="contributor",
                professional_authority=False,
            )
        )
        finding = InvestigationFinding(
            matter_id=matter.id,
            kind="contradiction",
            text="Purchase date conflicts with the bank statement.",
            authority="staff_observation",
            review_state="unverified",
            created_by_id=staff.id,
        )
        ground = InvestigationFinding(
            matter_id=matter.id,
            kind="potential_ground",
            text="Credit may have been denied without considering payment proof.",
            authority="staff_observation",
            review_state="unverified",
            created_by_id=staff.id,
        )
        source = LegalSource(
            source_key="learning-source",
            source_type="statute",
            title="Learning Act",
            short_title="Learning Act",
            issuing_authority="Test",
            jurisdiction="India (Central)",
            citation="Learning Act s. 1",
            citation_key="learning-source-key",
        )
        db.add_all([finding, ground, source])
        db.flush()
        version = LegalSourceVersion(
            source_id=source.id,
            version_label="v1",
            sha256="a" * 64,
            verification_state="source_unverified",
        )
        db.add(version)
        db.flush()
        passage = LegalPassage(
            source_version_id=version.id,
            page_number=1,
            paragraph_number=1,
            anchor="section:1",
            citation="Learning Act s. 1",
            text="A synthetic rule for active learning.",
            text_sha256="b" * 64,
        )
        db.add(passage)
        db.flush()
        link = LegalAuthorityLink(
            matter_id=matter.id,
            subject_type="finding",
            subject_id=finding.id,
            source_id=source.id,
            source_version_id=version.id,
            passage_id=passage.id,
            citation="Learning Act s. 1",
            authority_type="statute",
            verification_state="source_unverified",
            professional_review_state="pending",
            link_role="adverse",
            created_by_id=staff.id,
        )
        bundle = EvidenceBundle(
            matter_id=matter.id,
            title="Purchase bundle",
            contradictions_json='["Invoice and ledger disagree"]',
            created_by_id=staff.id,
        )
        draft = DraftDocument(
            matter_id=matter.id,
            draft_type="gst_notice_reply",
            title="Reply",
            created_by_id=staff.id,
        )
        db.add_all([link, bundle, draft])
        db.flush()
        revision = DraftRevision(
            draft_id=draft.id,
            matter_id=matter.id,
            revision_number=1,
            template_key="gst_notice_reply",
            content_sha256="c" * 64,
            created_by_id=papa.id,
        )
        db.add(revision)
        db.flush()
        comment = DraftComment(
            draft_id=draft.id,
            revision_id=revision.id,
            matter_id=matter.id,
            kind="advocate_correction",
            text="Separate the invoice date from the payment date.",
            author_user_id=papa.id,
        )
        evaluation = ProfessionalEvaluation(
            matter_id=matter.id,
            scenario_id="gst-001",
            reviewer_user_id=papa.id,
            critical_failures_json='["citation_authenticity_and_support:score_below_7"]',
            point_corrections_json=(
                '[{"criterion":"financial_accuracy","point":"tax amount",'
                '"correction":"Use the approved reconciliation amount.","explanation":"checked"}]'
            ),
            explanation="Correct the classification.",
            training_triggered=False,
        )
        db.add_all([comment, evaluation])
        db.commit()
        return {
            "matter": matter.id,
            "papa": papa.id,
            "staff": staff.id,
            "finding": finding.id,
            "link": link.id,
            "passage": passage.id,
            "evaluation": evaluation.id,
        }


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def test_queue_is_built_from_governed_matter_records() -> None:
    ids = seed()
    papa, _headers = session("papa-learning@example.test")
    response = papa.get(f"/api/v1/matters/{ids['matter']}/learning/review-queue")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["training_enabled"] is False
    assert body["training_triggered"] is False
    categories = {item["category"] for item in body["items"]}
    assert {
        "contradictory_evidence",
        "missing_legal_arguments",
        "incorrectly_retrieved_authority",
        "drafting_correction",
        "classification_error",
        "unsupported_conclusion",
    } <= categories
    priority = [item["priority"] for item in body["items"]]
    assert priority == sorted(priority, reverse=True)
    assert all(item["training_eligible"] is False for item in body["items"])


def test_staff_without_professional_authority_cannot_review() -> None:
    ids = seed()
    staff, headers = session("staff-learning@example.test")
    response = staff.post(
        f"/api/v1/matters/{ids['matter']}/learning/reviews",
        json={
            "example_id": f"finding:{ids['finding']}",
            "category": "contradictory_evidence",
            "decision": "corrected",
            "reviewer_note": "Staff attempt.",
            "correction": "A correction.",
            "provenance": "investigation_finding:test",
        },
        headers=headers,
    )
    assert response.status_code == 403


def test_papa_review_records_provenance_consent_and_never_trains_or_changes_law() -> None:
    ids = seed()
    papa, headers = session("papa-learning@example.test")
    base = f"/api/v1/matters/{ids['matter']}/learning/reviews"
    recorded = papa.post(
        base,
        json={
            "example_id": f"finding:{ids['finding']}",
            "category": "contradictory_evidence",
            "decision": "corrected",
            "reviewer_note": "The bank statement is the controlling date source.",
            "correction": "Record the payment date from the bank statement.",
            "consent": True,
            "anonymized": True,
            "provenance": f"investigation_finding:{ids['finding']}",
            "mark_training_eligible": True,
            "owner_approved": False,
        },
        headers=headers,
    )
    assert recorded.status_code == 201, recorded.text
    body = recorded.json()
    assert body["decision"] == "corrected"
    assert body["consent"] is True
    assert body["anonymized"] is True
    assert body["training_eligible"] is False
    assert "owner_approval_missing" in body["training_blockers"]
    assert body["training_triggered"] is False
    assert body["authority_effect"] == "none_professional_feedback_is_not_authoritative_law"
    assert body["provenance"] == f"investigation_finding:{ids['finding']}"
    listed = papa.get(f"/api/v1/matters/{ids['matter']}/learning/reviews")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    with TestingSession() as db:
        examples = db.query(LearningExample).all()
        assert len(examples) == 1
        assert examples[0].data_authorization is True
        assert examples[0].training_eligible is False
        audit = db.query(AuditEvent).filter_by(event_type="active_learning.review_recorded").all()
        assert len(audit) == 1
        assert db.get(LegalPassage, ids["passage"]).review_state == "pending"
        assert db.query(LegalAuthorityLink).count() == 1
    # Eligible only with explicit owner approval, and still never auto-trains.
    eligible = papa.post(
        base,
        json={
            "example_id": f"finding:{ids['finding']}",
            "category": "contradictory_evidence",
            "decision": "reviewed_verified",
            "reviewer_note": "Owner approved this anonymized example for future review.",
            "consent": True,
            "anonymized": True,
            "provenance": f"investigation_finding:{ids['finding']}",
            "mark_training_eligible": True,
            "owner_approved": True,
        },
        headers=headers,
    )
    assert eligible.status_code == 201, eligible.text
    assert eligible.json()["training_eligible"] is True
    assert eligible.json()["training_triggered"] is False
