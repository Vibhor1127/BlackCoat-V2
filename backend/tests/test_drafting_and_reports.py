"""Integrated report reviews, governed drafting, annexures and learning governance."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    AuthorityAssessment,
    Base,
    Document,
    DocumentVersion,
    FindingEvidence,
    InvestigationFinding,
    LegalAuthorityLink,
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
SETTINGS = Settings(environment="test")
PASSWORD = "drafting-test-password"  # noqa: S105
BASE = "/api/v1"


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


def seed() -> dict[str, str]:
    with TestingSession() as db:
        people = {
            role: User(
                email=f"{role}-draft@example.test",
                display_name=role.title(),
                password_hash=hash_password(PASSWORD),
                role="staff",
            )
            for role in ("owner", "staff", "viewer", "outsider")
        }
        matter = Matter(reference="DR-1", title="Drafting matter", jurisdiction="India")
        other = Matter(reference="DR-2", title="Other matter", jurisdiction="India")
        db.add_all([*people.values(), matter, other])
        db.flush()
        for role, matter_role, authority in (
            ("owner", "owner", True),
            ("staff", "contributor", False),
            ("viewer", "viewer", False),
        ):
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=people[role].id,
                    matter_role=matter_role,
                    professional_authority=authority,
                )
            )
        db.add(
            MatterMembership(
                matter_id=other.id,
                user_id=people["outsider"].id,
                matter_role="owner",
                professional_authority=True,
            )
        )
        document = Document(
            matter_id=matter.id,
            title="Tax invoice INV-1",
            created_by_id=people["owner"].id,
        )
        db.add(document)
        db.flush()
        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            original_filename="invoice.pdf",
            media_type="application/pdf",
            size_bytes=100,
            sha256="a" * 64,
            storage_key="synthetic/drafting/invoice",
            processing_state="available",
            uploaded_by_id=people["owner"].id,
        )
        db.add(version)
        db.commit()
        return {
            "matter": matter.id,
            "other": other.id,
            "owner": people["owner"].id,
            "staff": people["staff"].id,
            "viewer": people["viewer"].id,
            "document": document.id,
            "version": version.id,
        }


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def add_governed_sources(ids: dict[str, str]) -> dict[str, str]:
    with TestingSession() as db:
        statute = LegalSource(
            source_key="synthetic-cgst-section-16",
            source_type="statute",
            title="Synthetic CGST Act excerpt",
            issuing_authority="Parliament of India",
            jurisdiction="India",
            citation="Section 16, CGST Act (synthetic excerpt)",
            citation_key="synthetic-cgst-16",
        )
        judgment = LegalSource(
            source_key="synthetic-judgment-support",
            source_type="judgment",
            title="Synthetic support judgment",
            issuing_authority="High Court",
            jurisdiction="India",
            citation="Synthetic Support v. State (2024) SYN 1",
            citation_key="synthetic-support-1",
        )
        adverse_source = LegalSource(
            source_key="synthetic-judgment-adverse",
            source_type="judgment",
            title="Synthetic adverse judgment",
            issuing_authority="High Court",
            jurisdiction="India",
            citation="Synthetic Adverse v. State (2023) SYN 2",
            citation_key="synthetic-adverse-2",
        )
        db.add_all([statute, judgment, adverse_source])
        db.flush()
        versions = {}
        for key, source in (
            ("statute", statute),
            ("judgment", judgment),
            ("adverse", adverse_source),
        ):
            version = LegalSourceVersion(
                source_id=source.id,
                version_label="v1",
                sha256=(key[0] * 64)[:64],
                verification_state="source_authenticated",
                professional_review_state="approved",
                version_status="current",
            )
            db.add(version)
            db.flush()
            versions[key] = (source.id, version.id)
        passages = {}
        for key, (_source_id, version_id) in versions.items():
            passage = LegalPassage(
                source_version_id=version_id,
                page_number=1,
                paragraph_number=1,
                anchor=f"para-{key}",
                citation=f"Synthetic passage {key}",
                text=f"Synthetic verified passage for {key}.",
                text_sha256=f"{key[0] * 64}"[:64],
                source_verified=True,
                source_authenticated=True,
                review_state="reviewed",
                professional_reviewed=True,
            )
            db.add(passage)
            db.flush()
            passages[key] = passage.id
        finding = InvestigationFinding(
            matter_id=ids["matter"],
            kind="legal_issue",
            text="Whether the notice satisfies the statutory condition.",
            authority="client_statement",
            review_state="reviewed",
            created_by_id=ids["owner"],
        )
        db.add(finding)
        db.flush()
        links = {}
        for key, authority_type in (
            ("statute", "statute"),
            ("judgment", "judgment"),
            ("adverse", "judgment"),
        ):
            source_id, version_id = versions[key]
            link = LegalAuthorityLink(
                matter_id=ids["matter"],
                subject_type="finding",
                subject_id=finding.id,
                source_id=source_id,
                source_version_id=version_id,
                passage_id=passages[key],
                citation=key,
                authority_type=authority_type,
                verification_state="professionally_verified",
                professional_review_state="professionally_verified",
                link_role="adverse" if key == "adverse" else "supports",
                created_by_id=ids["owner"],
            )
            db.add(link)
            db.flush()
            links[key] = link.id
        db.add_all(
            [
                AuthorityAssessment(
                    authority_link_id=links["statute"],
                    matter_id=ids["matter"],
                    role="supporting",
                    passage_supports=True,
                    created_by_id=ids["owner"],
                ),
                AuthorityAssessment(
                    authority_link_id=links["judgment"],
                    matter_id=ids["matter"],
                    role="supporting",
                    passage_supports=True,
                    created_by_id=ids["owner"],
                ),
                AuthorityAssessment(
                    authority_link_id=links["adverse"],
                    matter_id=ids["matter"],
                    role="adverse",
                    treatment_known=True,
                    passage_supports=False,
                    differing_facts="Synthetic adverse case involved no invoice or payment proof.",
                    created_by_id=ids["owner"],
                ),
            ]
        )
        db.commit()
        return {
            "issue": finding.id,
            "statute": links["statute"],
            "judgment": links["judgment"],
            "adverse": links["adverse"],
        }


def add_reviewed_record(ids: dict[str, str]) -> dict[str, str]:
    sources = add_governed_sources(ids)
    with TestingSession() as db:
        fact = InvestigationFinding(
            matter_id=ids["matter"],
            kind="reviewed_fact",
            text="The invoice, bank payment and goods receipt are on record.",
            authority="client_statement",
            review_state="reviewed",
            created_by_id=ids["owner"],
        )
        ground = InvestigationFinding(
            matter_id=ids["matter"],
            kind="potential_ground",
            text="The demand is not supported by the recorded transaction documents.",
            authority="client_statement",
            review_state="reviewed",
            created_by_id=ids["owner"],
        )
        remedy = InvestigationFinding(
            matter_id=ids["matter"],
            kind="remedy",
            text="Set aside the demand and grant a personal hearing.",
            authority="client_statement",
            review_state="reviewed",
            created_by_id=ids["owner"],
        )
        db.add_all([fact, ground, remedy])
        db.flush()
        db.add(
            FindingEvidence(
                finding_id=fact.id,
                document_id=ids["document"],
                document_version_id=ids["version"],
                page_number=1,
                relevance="supports",
                note="Invoice page one.",
                added_by_id=ids["owner"],
            )
        )
        db.commit()
        return {"fact": fact.id, "ground": ground.id, "remedy": remedy.id, **sources}


def test_blocked_draft_needs_reviewed_sources_and_cannot_be_approved() -> None:
    ids = seed()
    owner, headers = session("owner-draft@example.test")
    staff, staff_headers = session("staff-draft@example.test")
    viewer, viewer_headers = session("viewer-draft@example.test")
    outsider, outsider_headers = session("outsider-draft@example.test")
    base = f"{BASE}/matters/{ids['matter']}/drafting"

    templates = owner.get(f"{base}/templates", headers=headers)
    assert templates.status_code == 200
    assert len(templates.json()["templates"]) == 16
    assert templates.json()["required_chain"] == [
        "FACT",
        "EVIDENCE",
        "LEGAL_ISSUE",
        "STATUTORY_PROVISION",
        "VERIFIED_AUTHORITY",
        "APPLICATION_TO_FACTS",
        "COUNTERARGUMENT",
        "REMEDY",
    ]
    assert (
        viewer.post(
            f"{base}/drafts", json={"draft_type": "gst_notice_reply"}, headers=viewer_headers
        ).status_code
        == 403
    )
    assert (
        staff.post(
            f"{base}/drafts", json={"draft_type": "unknown"}, headers=staff_headers
        ).status_code
        == 422
    )
    created = staff.post(
        f"{base}/drafts", json={"draft_type": "gst_notice_reply"}, headers=staff_headers
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["status"] == "preliminary_skeleton"
    assert draft["filing_permitted"] is False
    assert draft["filing_ready"] is False
    revision = draft["revisions"][0]
    assert revision["blockers"]
    assert any("No professionally reviewed facts" in row for row in revision["blockers"])
    assert all(paragraph["blocked"] for paragraph in revision["paragraphs"])
    assert outsider.get(f"{base}/drafts/{draft['id']}", headers=outsider_headers).status_code == 404
    # Staff cannot approve; even the advocate cannot approve blocked text.
    blocked_review = owner.post(
        f"{base}/drafts/{draft['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Attempted approval of blocked skeleton.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert blocked_review.status_code == 409
    assert "blocked" in blocked_review.json()["detail"]


def test_draft_traceability_approval_and_source_invalidation() -> None:
    ids = seed()
    record = add_reviewed_record(ids)
    owner, headers = session("owner-draft@example.test")
    staff, staff_headers = session("staff-draft@example.test")
    base = f"{BASE}/matters/{ids['matter']}"
    bundle = owner.post(
        f"{base}/investigation/bundles",
        json={
            "title": "Disputed purchase",
            "regime": "gst",
            "missing_documents": ["Supplier confirmation"],
            "contradictions": ["Ledger date differs from invoice date"],
        },
        headers=headers,
    )
    assert bundle.status_code == 201, bundle.text
    bundle_id = bundle.json()["id"]
    reference = bundle.json()["annexure_reference"]
    assert reference.startswith("ANN-GST-")
    added = owner.post(
        f"{base}/investigation/bundles/{bundle_id}/items",
        json={
            "document_id": ids["document"],
            "document_version_id": ids["version"],
            "page_number": 1,
            "item_type": "supplier_invoice",
            "occurred_on": datetime(2022, 3, 5, tzinfo=UTC).isoformat(),
            "authority_level": "party_record",
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    assert added.json()["items"][0]["authority_level"] == "party_record"
    reviewed_bundle = owner.post(
        f"{base}/investigation/bundles/{bundle_id}/review",
        json={
            "decision": "accepted",
            "note": "Annexure items checked against original invoice.",
            "missing_documents": ["Supplier confirmation"],
            "contradictions": ["Ledger date differs from invoice date"],
        },
        headers=headers,
    )
    assert reviewed_bundle.status_code == 200, reviewed_bundle.text
    assert reviewed_bundle.json()["reviewer_decision"] == "accepted"

    created = staff.post(
        f"{base}/drafting/drafts",
        json={"draft_type": "gst_first_appeal", "title": "First appeal skeleton"},
        headers=staff_headers,
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    revision = draft["revisions"][0]
    assert revision["blockers"] == []
    assert any("missing documents" in row for row in revision["warnings"])
    steps = {paragraph["chain_step"] for paragraph in revision["paragraphs"]}
    assert {
        "FACT",
        "EVIDENCE",
        "LEGAL_ISSUE",
        "STATUTORY_PROVISION",
        "VERIFIED_AUTHORITY",
        "APPLICATION_TO_FACTS",
        "COUNTERARGUMENT",
        "REMEDY",
    } <= steps
    ground_paragraphs = [
        row for row in revision["paragraphs"] if row["section_key"] == "grounds_of_appeal"
    ]
    assert any(row["evidence_links"] for row in ground_paragraphs)
    assert any(record["statute"] in row["authority_link_ids"] for row in ground_paragraphs)
    assert any(record["judgment"] in row["authority_link_ids"] for row in ground_paragraphs)
    annexure = [row for row in revision["paragraphs"] if row["section_key"] == "annexure_index"]
    assert annexure and reference in annexure[0]["heading"]

    # Staff can comment but not approve or record advocate corrections.
    comment = staff.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/comments",
        json={"kind": "staff_comment", "text": "Please confirm the ledger date."},
        headers=staff_headers,
    )
    assert comment.status_code == 201
    correction_forbidden = staff.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/comments",
        json={"kind": "advocate_correction", "text": "Advocate wording change."},
        headers=staff_headers,
    )
    assert correction_forbidden.status_code == 403
    correction = owner.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/comments",
        json={
            "kind": "advocate_correction",
            "paragraph_id": revision["paragraphs"][0]["id"],
            "text": "Keep the invoice and payment dates separate.",
        },
        headers=headers,
    )
    assert correction.status_code == 201
    staff_approval = staff.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Staff cannot approve.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=staff_headers,
    )
    assert staff_approval.status_code == 403
    wrong_hash = owner.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Hash does not match.",
            "expected_content_sha256": "0" * 64,
        },
        headers=headers,
    )
    assert wrong_hash.status_code == 409
    approved = owner.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Reviewed paragraph by paragraph.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    approved_draft = approved.json()
    assert approved_draft["status"] == "advocate_approved"
    assert approved_draft["filing_permitted"] is False
    assert len(approved_draft["revisions"][0]["comments"]) == 2

    # A new annexure item is a material change: approved draft revisions are invalidated.
    with TestingSession() as db:
        second_document = Document(
            matter_id=ids["matter"],
            title="Bank payment advice",
            created_by_id=ids["owner"],
        )
        db.add(second_document)
        db.flush()
        second_version = DocumentVersion(
            document_id=second_document.id,
            version_number=1,
            original_filename="bank-advice.pdf",
            media_type="application/pdf",
            size_bytes=100,
            sha256="b" * 64,
            storage_key="synthetic/drafting/bank-advice",
            processing_state="available",
            uploaded_by_id=ids["owner"],
        )
        db.add(second_version)
        db.commit()
        second_id = second_document.id
        second_version_id = second_version.id
    changed = owner.post(
        f"{base}/investigation/bundles/{bundle_id}/items",
        json={
            "document_id": second_id,
            "document_version_id": second_version_id,
            "page_number": 2,
            "item_type": "bank_payment",
            "occurred_on": datetime(2022, 4, 2, tzinfo=UTC).isoformat(),
            "authority_level": "bank_record",
        },
        headers=headers,
    )
    assert changed.status_code == 201, changed.text
    after_change = owner.get(f"{base}/drafting/drafts/{draft['id']}", headers=headers).json()
    assert after_change["revisions"][0]["status"] == "invalidated"
    assert after_change["revisions"][0]["source_current"] is False
    assert after_change["status"] == "invalidated"
    new_revision = staff.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions", headers=staff_headers
    )
    assert new_revision.status_code == 201, new_revision.text
    latest = new_revision.json()["revisions"][-1]
    assert latest["revision_number"] == 2
    assert latest["status"] == "preliminary_skeleton"
    assert latest["source_current"] is True


def test_jurisdiction_template_stays_blocked_until_conditions_are_verified() -> None:
    ids = seed()
    add_reviewed_record(ids)
    owner, headers = session("owner-draft@example.test")
    base = f"{BASE}/matters/{ids['matter']}/drafting"
    created = owner.post(f"{base}/drafts", json={"draft_type": "condonation"}, headers=headers)
    assert created.status_code == 201, created.text
    revision = created.json()["revisions"][0]
    assert revision["blockers"]
    assert any(
        "Jurisdiction-specific legal conclusion is blocked" in row for row in revision["blockers"]
    )
    assert any(
        row["section_key"] == "jurisdiction_template" and row["blocked"]
        for row in revision["paragraphs"]
    )
    review = owner.post(
        f"{base}/drafts/{created.json()['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Cannot approve unresolved jurisdiction conclusion.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert review.status_code == 409


def test_report_reviews_are_point_wise_and_stale_after_record_change() -> None:
    ids = seed()
    record = add_reviewed_record(ids)
    owner, headers = session("owner-draft@example.test")
    staff, staff_headers = session("staff-draft@example.test")
    viewer, viewer_headers = session("viewer-draft@example.test")
    base = f"{BASE}/matters/{ids['matter']}"

    report = owner.get(f"{base}/investigation-report", headers=headers)
    assert report.status_code == 200, report.text
    data = report.json()
    assert len(data["report_sha256"]) == 64
    assert data["traceability"]["evidence_by_finding"][record["fact"]][0]["page_number"] == 1
    authority = {row["link_id"]: row for row in data["traceability"]["authority_links"]}
    assert authority[record["statute"]]["passage_verified"] is True
    assert authority[record["adverse"]]["assessments"][0]["differing_facts"]
    assert data["review_state"]["stale_reviews"] == 0

    staff_prepared = staff.post(
        f"{base}/investigation-report/reviews",
        json={
            "expected_report_sha256": data["report_sha256"],
            "kind": "staff_preliminary",
            "section_key": "5_verified_and_unverified_facts",
            "finding_id": record["fact"],
            "decision": "prepared",
            "note": "Preliminary note prepared from invoice page one.",
        },
        headers=staff_headers,
    )
    assert staff_prepared.status_code == 201, staff_prepared.text
    staff_advocate = staff.post(
        f"{base}/investigation-report/reviews",
        json={
            "expected_report_sha256": data["report_sha256"],
            "kind": "advocate_point_review",
            "section_key": "5_verified_and_unverified_facts",
            "decision": "approved_point",
            "note": "Staff cannot record an advocate point review.",
        },
        headers=staff_headers,
    )
    assert staff_advocate.status_code == 403
    assert viewer.post(
        f"{base}/investigation-report/reviews",
        json={
            "expected_report_sha256": data["report_sha256"],
            "kind": "staff_preliminary",
            "section_key": "5_verified_and_unverified_facts",
            "decision": "prepared",
            "note": "Viewer cannot prepare a report review.",
        },
        headers=viewer_headers,
    ).status_code in {401, 403}
    advocate = owner.post(
        f"{base}/investigation-report/reviews",
        json={
            "expected_report_sha256": data["report_sha256"],
            "kind": "advocate_point_review",
            "section_key": "5_verified_and_unverified_facts",
            "finding_id": record["fact"],
            "decision": "approved_point",
            "note": "Fact is supported by the exact invoice version and page.",
        },
        headers=headers,
    )
    assert advocate.status_code == 201, advocate.text
    stale_attempt = owner.post(
        f"{base}/investigation-report/reviews",
        json={
            "expected_report_sha256": "0" * 64,
            "kind": "staff_preliminary",
            "section_key": "5_verified_and_unverified_facts",
            "decision": "prepared",
            "note": "Old report hash must be rejected.",
        },
        headers=headers,
    )
    assert stale_attempt.status_code == 409

    with TestingSession() as db:
        db.add(
            InvestigationFinding(
                matter_id=ids["matter"],
                kind="candidate_fact",
                text="New unreviewed bank entry.",
                authority="client_statement",
                review_state="unverified",
                created_by_id=ids["owner"],
            )
        )
        db.commit()
    changed_report = owner.get(f"{base}/investigation-report", headers=headers).json()
    assert changed_report["report_sha256"] != data["report_sha256"]
    assert changed_report["review_state"]["stale_reviews"] == 2
    assert all(row["stale"] for row in changed_report["reviews"])
    assert (
        owner.post(
            f"{base}/investigation-report/reviews",
            json={
                "expected_report_sha256": data["report_sha256"],
                "kind": "staff_preliminary",
                "section_key": "5_verified_and_unverified_facts",
                "decision": "prepared",
                "note": "Stale report hash after material change.",
            },
            headers=headers,
        ).status_code
        == 409
    )


def _add_accepted_bundle(
    owner: TestClient, headers: dict[str, str], base: str, ids: dict[str, str]
) -> None:
    bundle = owner.post(
        f"{base}/investigation/bundles",
        json={"title": "Disputed purchase", "regime": "gst"},
        headers=headers,
    )
    assert bundle.status_code == 201, bundle.text
    bundle_id = bundle.json()["id"]
    added = owner.post(
        f"{base}/investigation/bundles/{bundle_id}/items",
        json={
            "document_id": ids["document"],
            "document_version_id": ids["version"],
            "page_number": 1,
            "item_type": "supplier_invoice",
            "occurred_on": datetime(2022, 3, 5, tzinfo=UTC).isoformat(),
            "authority_level": "party_record",
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    reviewed = owner.post(
        f"{base}/investigation/bundles/{bundle_id}/review",
        json={"decision": "accepted", "note": "Checked against original invoice."},
        headers=headers,
    )
    assert reviewed.status_code == 200, reviewed.text


def test_unresolved_authority_claim_blocks_approval_and_approved_export() -> None:
    ids = seed()
    record = add_reviewed_record(ids)
    owner, headers = session("owner-draft@example.test")
    base = f"{BASE}/matters/{ids['matter']}"
    _add_accepted_bundle(owner, headers, base, ids)
    # The linked passage is no longer professionally reviewed. The draft still
    # exists, but approval must be blocked by independent verification.
    with TestingSession() as db:
        link = db.get(LegalAuthorityLink, record["statute"])
        assert link is not None and link.passage_id is not None
        passage = db.get(LegalPassage, link.passage_id)
        assert passage is not None
        passage.review_state = "pending"
        passage.professional_reviewed = False
        db.commit()
    created = owner.post(
        f"{base}/drafting/drafts",
        json={"draft_type": "gst_notice_reply", "title": "Verification bypass check"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    revision = draft["revisions"][0]
    blocked = owner.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Unresolved authority must block approval.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert blocked.status_code == 409, blocked.text
    assert "Independent verification blocks approval" in blocked.text
    assert "professional_review_pending" in blocked.text
    export_blocked = owner.post(
        f"{base}/exports/draft",
        json={
            "draft_id": draft["id"],
            "revision_id": revision["id"],
            "format": "docx",
            "status": "approved",
        },
        headers=headers,
    )
    assert export_blocked.status_code == 409


def test_source_change_invalidates_approved_export_through_verification() -> None:
    ids = seed()
    record = add_reviewed_record(ids)
    owner, headers = session("owner-draft@example.test")
    base = f"{BASE}/matters/{ids['matter']}"
    _add_accepted_bundle(owner, headers, base, ids)
    created = owner.post(
        f"{base}/drafting/drafts",
        json={"draft_type": "gst_notice_reply", "title": "Approved export check"},
        headers=headers,
    )
    draft = created.json()
    revision = draft["revisions"][0]
    approved = owner.post(
        f"{base}/drafting/drafts/{draft['id']}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "All authorities independently verified.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["independent_verification"]["approval_blocked"] is False
    exported = owner.post(
        f"{base}/exports/draft",
        json={
            "draft_id": draft["id"],
            "revision_id": revision["id"],
            "format": "docx",
            "status": "approved",
        },
        headers=headers,
    )
    assert exported.status_code == 200, exported.text
    with TestingSession() as db:
        link = db.get(LegalAuthorityLink, record["statute"])
        assert link is not None
        version = db.get(LegalSourceVersion, link.source_version_id)
        assert version is not None
        version.sha256 = "e" * 64
        db.commit()
    after_change = owner.post(
        f"{base}/exports/draft",
        json={
            "draft_id": draft["id"],
            "revision_id": revision["id"],
            "format": "docx",
            "status": "approved",
        },
        headers=headers,
    )
    assert after_change.status_code == 409
