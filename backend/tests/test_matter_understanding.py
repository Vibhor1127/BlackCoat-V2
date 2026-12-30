"""Page-level processing manifest, matter understanding and progressive case brief."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.matter_understanding import (
    build_case_brief,
    build_matter_understanding,
    build_page_manifest,
)
from blackcoat.models import (
    Base,
    Document,
    DocumentPage,
    DocumentVersion,
    InterviewSession,
    InterviewStatement,
    Matter,
    MatterAllegation,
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
SETTINGS = Settings(environment="test")
SECRET = "understanding-test-password"  # noqa: S105
API = "/api/v1"


@pytest.fixture(autouse=True)
def isolated() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


def seed() -> dict[str, str]:
    with TestingSession() as db:
        owner = User(
            email="owner@understanding.test",
            display_name="Owner",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        outsider = User(
            email="outsider@understanding.test",
            display_name="Outsider",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        matter = Matter(reference="UN-1", title="Notice matter", jurisdiction="UP GST")
        db.add_all([owner, outsider, matter])
        db.flush()
        db.add(
            MatterMembership(
                matter_id=matter.id,
                user_id=owner.id,
                matter_role="owner",
                professional_authority=True,
            )
        )
        document = Document(matter_id=matter.id, title="ASMT-10 notice", created_by_id=owner.id)
        db.add(document)
        db.flush()
        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            original_filename="asmt10.pdf",
            media_type="application/pdf",
            size_bytes=100,
            sha256="a" * 64,
            storage_key="synthetic/understanding/asmt10",
            processing_state="available",
            uploaded_by_id=owner.id,
        )
        db.add(version)
        db.flush()
        notice_text = (
            "FORM ASMT-10\nGovernment of Uttar Pradesh\n"
            "Name of Taxpayer: Synthetic Traders\n"
            "GSTIN: 09ABCDE1234F1Z5\nPAN: ABCDE1234F\n"
            "Issued by Assistant Commissioner of State Tax\n"
            "Issued on 01-04-2024\nServed on 05-04-2024\n"
            "FY 2023-24\n"
            "Section 61 of the CGST Act, 2017.\n"
            "The registered person allegedly claimed excess input tax credit of Rs 50,000.00 "
            "and there is a mismatch in GSTR-3B."
        )
        db.add_all(
            [
                DocumentPage(
                    version_id=version.id,
                    page_number=1,
                    text=notice_text,
                    char_count=len(notice_text),
                    extractor="pdfplumber",
                    extraction_method="pdf_text",
                ),
                DocumentPage(
                    version_id=version.id,
                    page_number=2,
                    text="",
                    char_count=0,
                    extractor="tesseract",
                    extraction_method="ocr",
                    ocr_confidence=0.42,
                    uncertain=True,
                    verified=False,
                ),
            ]
        )
        # A second version that is available but has no extracted page rows.
        empty_version = DocumentVersion(
            document_id=document.id,
            version_number=2,
            original_filename="asmt10-annexure.pdf",
            media_type="application/pdf",
            size_bytes=100,
            sha256="b" * 64,
            storage_key="synthetic/understanding/asmt10-annexure",
            processing_state="available",
            uploaded_by_id=owner.id,
        )
        db.add(empty_version)
        db.add(
            MatterAllegation(
                matter_id=matter.id,
                reference="ALG-1",
                text="Excess input tax credit of Rs 50,000.00 alleged.",
                provision="s. 61",
                amount=50000.0,
                tax_period="FY 2023-24",
                authority="departmental_allegation",
                created_by_id=owner.id,
            )
        )
        interview = InterviewSession(
            matter_id=matter.id,
            regime="gst",
            title="Synthetic understanding interview",
            status="in_progress",
            created_by_id=owner.id,
        )
        db.add(interview)
        db.flush()
        db.add_all(
            [
                InterviewStatement(
                    session_id=interview.id,
                    matter_id=matter.id,
                    thread_id="t-1",
                    version=1,
                    kind="client_explanation",
                    authority="client_reported_fact",
                    text="The client says the purchase was genuine and invoices are available.",
                    recorded_by_id=owner.id,
                ),
                InterviewStatement(
                    session_id=interview.id,
                    matter_id=matter.id,
                    thread_id="t-2",
                    version=1,
                    kind="missing_document",
                    authority="unresolved_question",
                    text="Purchase register for the disputed period is missing.",
                    recorded_by_id=owner.id,
                ),
                InterviewStatement(
                    session_id=interview.id,
                    matter_id=matter.id,
                    thread_id="t-3",
                    version=1,
                    kind="client_explanation",
                    authority="client_reported_fact",
                    text="The client says supplier was registered.",
                    contradicts_thread_id="t-1",
                    recorded_by_id=owner.id,
                ),
            ]
        )
        db.commit()
        return {"matter": matter.id, "owner": owner.id}


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    client.app.dependency_overrides[get_settings] = lambda: SETTINGS

    def override_db() -> Generator[Session, None, None]:
        with TestingSession() as db:
            yield db

    client.app.dependency_overrides[get_db] = override_db
    response = client.post("/api/v1/auth/login", json={"email": email, "password": SECRET})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def test_every_page_is_manifested_and_unreadable_pages_are_flagged() -> None:
    ids = seed()
    with TestingSession() as db:
        manifest = build_page_manifest(db, ids["matter"])
    assert manifest["never_silently_ignore_page"] is True
    rows = manifest["documents"]
    page1 = next(row for row in rows if row["page_number"] == 1)
    assert page1["processing_status"] == "extracted"
    assert page1["extraction_method"] == "pdf_text"
    assert page1["extraction_confidence"] is None
    page2 = next(row for row in rows if row["page_number"] == 2)
    assert page2["processing_status"] == "unreadable"
    assert page2["extraction_confidence"] == 0.42
    assert set(page2["unresolved_problems"]) >= {"empty_text", "ocr_uncertain", "ocr_not_verified"}
    missing = next(row for row in rows if row["page_number"] is None)
    assert missing["version_number"] == 2
    assert "version_available_without_pages" in missing["unresolved_problems"]
    assert manifest["summary"]["pages_needing_review"] == 2


def test_matter_understanding_extracts_record_without_legal_conclusions() -> None:
    ids = seed()
    with TestingSession() as db:
        result = build_matter_understanding(db, ids["matter"])
    assert result["local_processing_only"] is True
    assert result["external_model_used"] is False
    assert result["legal_conclusions_made"] is False
    assert result["human_review_required"] is True
    taxpayer = result["identities"]["taxpayer"]
    assert "09ABCDE1234F1Z5" in taxpayer["gstins"]
    assert "ABCDE1234F" in taxpayer["pans"]
    assert "Synthetic Traders" in taxpayer["names"]
    assert taxpayer["extraction_state"] == "unverified_extraction"
    assert result["identities"]["department"]["authorities"]
    assert any("2023-24" in value for value in result["periods"]["recorded_periods"])
    assert result["proceedings"]
    proceeding = result["proceedings"][0]
    assert proceeding["regime"] == "gst"
    assert proceeding["notice_type"] == "ASMT-10"
    assert proceeding["validity_concluded"] is False
    assert proceeding["binding_deadline_calculated"] is False
    assert any(row["reference"] == "ALG-1" for row in result["departmental_allegations"])
    assert result["demand_breakup"]["liability_admitted"] is False
    assert result["demand_breakup"]["total_recorded_allegation_amount"] == 50000.0
    assert result["contradictions"]
    assert any("Purchase register" in item for item in result["missing_information"])
    assert any("page 2" in item for item in result["missing_information"])
    # Chronology is sorted and preserves exact dates extracted from the notice.
    dates = [row["date"] for row in result["chronology"]]
    assert dates == sorted(dates)
    assert "2024-04-01" in dates and "2024-04-05" in dates


def test_case_brief_has_twelve_progressive_items_and_provenance_labels() -> None:
    ids = seed()
    with TestingSession() as db:
        brief = build_case_brief(db, ids["matter"])
    assert brief["progressive_disclosure"] is True
    assert len(brief["overview"]) == 12
    assert brief["legal_conclusions_made"] is False
    assert brief["human_review_required"] is True
    assert set(brief["provenance_classes"]) == {
        "departmental_allegation",
        "client_reported_fact",
        "documentary_evidence",
        "verified_fact",
        "staff_observation",
        "ai_hypothesis",
        "advocate_approved_conclusion",
    }
    assert brief["overview"]["2_why_proceedings_started"]["provenance"] == (
        "departmental_allegation"
    )
    assert brief["overview"]["3_what_taxpayer_disputes"]["provenance"] == "client_reported_fact"
    assert brief["overview"]["4_amount_involved"]["liability_admitted"] is False
    assert "details" in brief
    assert brief["details"]["proceedings"]


def test_understanding_routes_enforce_matter_access() -> None:
    ids = seed()
    owner, headers = session("owner@understanding.test")
    outsider, outsider_headers = session("outsider@understanding.test")
    base = f"{API}/matters/{ids['matter']}"
    for path in ("/processing-manifest", "/understanding", "/case-brief"):
        allowed = owner.get(base + path, headers=headers)
        assert allowed.status_code == 200, (path, allowed.text)
        denied = outsider.get(base + path, headers=outsider_headers)
        assert denied.status_code == 404, (path, denied.text)
