"""Complete synthetic GST workflow: notice to independent review, then invalidation.

This is an end-to-end integration test over the real HTTP routes and the
document processing worker. It uses only synthetic data, local storage and a
fake clean malware scanner. No external inference is called.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.jobs import claim_next_job, process_claimed_job
from blackcoat.main import app
from blackcoat.models import (
    Base,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterMembership,
    User,
)
from blackcoat.scan import ScanResult
from blackcoat.security import hash_password
from blackcoat.storage import LocalStorage, get_storage
from fastapi.testclient import TestClient
from pdf_fixture import build_pdf
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SECRET = "full-workflow-test-password"  # noqa: S105 - synthetic test fixture only
API = "/api/v1"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


class CleanScanner:
    name = "fake-clean"

    def scan(self, data: bytes) -> ScanResult:
        return ScanResult(clean=True, engine=self.name)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        storage_local_root=str(tmp_path / "objects"),
        ocr_enabled=False,
    )


@pytest.fixture(autouse=True)
def isolated(settings: Settings) -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_storage] = lambda: LocalStorage(settings.storage_local_root)
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)
    app.dependency_overrides.pop(get_storage, None)


def seed() -> dict[str, str]:
    with TestingSession() as db:
        people = {
            role: User(
                email=f"{role}@full-workflow.test",
                display_name=role.title(),
                password_hash=hash_password(SECRET),
                role="staff",
            )
            for role in ("owner", "staff", "reviewer", "viewer")
        }
        matter = Matter(
            reference="GST-FULL-1", title="Synthetic full GST workflow", jurisdiction="UP GST"
        )
        db.add_all([*people.values(), matter])
        db.flush()
        for role, matter_role, authority in (
            ("owner", "owner", True),
            ("staff", "contributor", False),
            ("reviewer", "reviewer", True),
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
        statute = LegalSource(
            source_key="synthetic-full-statute",
            source_type="statute",
            title="Synthetic Central Tax Code, 2026",
            short_title="Synthetic Central Tax Code",
            issuing_authority="Synthetic Authority",
            jurisdiction="India",
            citation="CGST Act, 2017, s. 11",
            citation_key="cgst act 2017",
            verification_state="source_authentic",
        )
        supporting = LegalSource(
            source_key="synthetic-full-judgment-support",
            source_type="judgment",
            title="Synthetic Support v. State (2026)",
            short_title="Synthetic Support",
            issuing_authority="Synthetic High Court",
            jurisdiction="India",
            citation="Synthetic Support v. State (2026) SYN 1",
            citation_key="synthetic-full-support",
            verification_state="source_authenticated",
        )
        adverse = LegalSource(
            source_key="synthetic-full-judgment-adverse",
            source_type="judgment",
            title="Synthetic Adverse v. State (2025)",
            short_title="Synthetic Adverse",
            issuing_authority="Synthetic High Court",
            jurisdiction="India",
            citation="Synthetic Adverse v. State (2025) SYN 2",
            citation_key="synthetic-full-adverse",
            verification_state="source_authenticated",
        )
        db.add_all([statute, supporting, adverse])
        db.flush()
        passages: dict[str, str] = {}
        for key, source, text in (
            (
                "statute",
                statute,
                "A registered recipient may claim input credit only when they hold a valid "
                "tax invoice, have received the goods or services, the supplier has "
                "reported the supply, and the tax has been paid.",
            ),
            (
                "support",
                supporting,
                "Synthetic appellate holding supports input credit where delivery and "
                "payment are shown.",
            ),
            (
                "adverse",
                adverse,
                "Synthetic adverse holding denies input credit where receipt cannot be proved.",
            ),
        ):
            version = LegalSourceVersion(
                source_id=source.id,
                version_label="current",
                sha256=(key[0] * 64)[:64],
                verification_state="source_authentic"
                if key == "statute"
                else "source_authenticated",
                professional_review_state="approved"
                if key == "statute"
                else "professionally_verified",
                version_status="current",
                effective_from=datetime(2026, 4, 1, tzinfo=UTC),
            )
            db.add(version)
            db.flush()
            passage = LegalPassage(
                source_version_id=version.id,
                page_number=1,
                paragraph_number=1,
                anchor="section:11" if key == "statute" else f"holding:{key}",
                citation=source.citation,
                text=("CGST Act, 2017, s. 11. " if key == "statute" else "") + text,
                char_count=len(text),
                text_sha256="e" * 64
                if key == "statute"
                else ("f" * 64 if key == "support" else "9" * 64),
                source_verified=True,
                source_authenticated=True,
                kind="section" if key == "statute" else "holding",
                section_number="11" if key == "statute" else None,
                review_state="accepted",
                professional_reviewed=True,
            )
            db.add(passage)
            db.flush()
            passages[key] = passage.id
        db.commit()
        return {
            "matter": matter.id,
            "owner": people["owner"].id,
            "staff": people["staff"].id,
            "reviewer": people["reviewer"].id,
            "statute_passage": passages["statute"],
            "support_passage": passages["support"],
            "adverse_passage": passages["adverse"],
        }


def login(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post(f"{API}/auth/login", json={"email": email, "password": SECRET})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def upload_pdf(client, headers, matter_id: str, title: str, text: str, settings: Settings) -> dict:
    response = client.post(
        f"{API}/matters/{matter_id}/documents/upload",
        data={"title": title},
        files={"file": ("document.pdf", build_pdf([text]), "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    document = response.json()
    with TestingSession() as db:
        job = claim_next_job(db, settings, "workflow-worker")
        assert job is not None
        process_claimed_job(
            db,
            job,
            LocalStorage(settings.storage_local_root),
            CleanScanner(),
            settings,
        )
    refreshed = client.get(f"{API}/matters/{matter_id}/documents/{document['id']}", headers=headers)
    assert refreshed.status_code == 200, refreshed.text
    document = refreshed.json()
    assert document["versions"][0]["processing_state"] == "available"
    pages = client.get(
        f"{API}/matters/{matter_id}/documents/{document['id']}/versions/"
        f"{document['versions'][0]['id']}/pages",
        headers=headers,
    )
    assert pages.status_code == 200 and pages.json()
    return {
        "document": document["id"],
        "version": document["versions"][0]["id"],
        "text": pages.json()[0]["text"],
        "document_obj": document,
    }


def test_complete_synthetic_gst_workflow_and_downstream_staleness(settings: Settings) -> None:
    ids = seed()
    matter_id = ids["matter"]
    owner, owner_headers = login("owner@full-workflow.test")
    staff, staff_headers = login("staff@full-workflow.test")
    reviewer, reviewer_headers = login("reviewer@full-workflow.test")
    viewer, viewer_headers = login("viewer@full-workflow.test")

    # 1. Notice upload and document processing.
    notice = upload_pdf(
        staff,
        staff_headers,
        matter_id,
        "Synthetic DRC-01 notice denying input tax credit of INR 1000 for the tax period 2026-07",
        "Synthetic DRC-01 notice denying input tax credit of INR 1000 for the tax period 2026-07.",
        settings,
    )
    assert "DRC-01" in notice["text"]

    # 2. Departmental allegations against the exact document version and page.
    allegation = staff.post(
        f"{API}/matters/{matter_id}/investigation/allegations",
        json={
            "reference": "Para 3",
            "text": "The notice denies input tax credit of INR 1000 for the tax period 2026-07.",
            "provision": "Synthetic Central Tax Code, 2026, s. 11",
            "amount": 1000,
            "tax_period": "2026-07",
            "document_id": notice["document"],
            "document_version_id": notice["version"],
            "page_number": 1,
        },
        headers=staff_headers,
    )
    assert allegation.status_code == 201, allegation.text
    allegation_id = allegation.json()["id"]

    # 3. Client interview with an immutable statement.
    interview = staff.post(
        f"{API}/matters/{matter_id}/interviews",
        json={"title": "Synthetic client interview", "regime": "gst"},
        headers=staff_headers,
    )
    assert interview.status_code == 201, interview.text
    session_id = interview.json()["session"]["id"]
    statement = staff.post(
        f"{API}/matters/{matter_id}/interviews/{session_id}/statements",
        json={
            "kind": "client_explanation",
            "text": "The goods were received and the supplier reported the invoice and paid tax.",
            "supplied_by": "client",
        },
        headers=staff_headers,
    )
    assert statement.status_code == 201, statement.text
    statement_id = statement.json()["id"]

    # 4. Financial reconciliation run.
    reconciliation = staff.post(
        f"{API}/matters/{matter_id}/reconciliation/runs",
        json={
            "tax_period": "2026-07",
            "records": [
                {
                    "record_id": "GST1-1",
                    "source_type": "gstr1",
                    "tax_period": "2026-07",
                    "invoice_no": "INV-1",
                    "taxable_value": "10000",
                    "cgst": "900",
                },
                {
                    "record_id": "GSTR3B-1",
                    "source_type": "gstr3b",
                    "tax_period": "2026-07",
                    "invoice_no": "INV-1",
                    "taxable_value": "10000",
                    "cgst": "900",
                },
            ],
            "demand": {"reference": "DRC-01", "amount": 1800},
        },
        headers=staff_headers,
    )
    assert reconciliation.status_code == 201, reconciliation.text
    assert reconciliation.json()["result"]["summary"]["liability_admitted"] is False

    # 5. Legal research through the protected grounded-answer route.
    research = staff.post(
        f"{API}/legal/answers/grounded",
        json={
            "question": (
                "May a registered recipient claim input credit only when they hold a valid "
                "tax invoice, have received the goods or services, the supplier has "
                "reported the supply, and the tax has been paid?"
            )
        },
        headers=staff_headers,
    )
    research_body = research.json()
    assert research.status_code == 200, research.text
    assert research_body["answer_state"] == "evidence_boundary"
    assert research_body["exact_passages"][0]["passage_id"] == ids["statute_passage"]
    assert (
        all(row["citation_identity_verified"] for row in research_body["exact_passages"])
        or research_body["exact_passages"][0]["applicability_state"] == "current"
    )
    assert research_body["exact_passages"][0]["applicability_label"] in {
        "eligible",
        "professional_review_pending",
    }

    # 6. Investigation findings: candidate fact, legal issue, ground, remedy, evidence.
    issue = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings",
        json={
            "kind": "candidate_fact",
            "allegation_id": allegation_id,
            "text": "The goods were received and the supplier reported the invoice and paid tax.",
        },
        headers=owner_headers,
    )
    assert issue.status_code == 201, issue.text
    issue_id = issue.json()["id"]
    fact_evidence = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings/{issue_id}/evidence",
        json={
            "document_id": notice["document"],
            "document_version_id": notice["version"],
            "page_number": 1,
            "relevance": "supports",
            "note": "Synthetic notice page one.",
        },
        headers=owner_headers,
    )
    assert fact_evidence.status_code == 201, fact_evidence.text
    fact_review = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings/{issue_id}/reviews",
        json={
            "decision": "accept",
            "note": "Accepted candidate fact from the synthetic notice and client statement.",
        },
        headers=owner_headers,
    )
    assert fact_review.status_code == 201, fact_review.text
    explanation = staff.post(
        f"{API}/matters/{matter_id}/investigation/findings",
        json={
            "kind": "client_explanation",
            "allegation_id": allegation_id,
            "statement_id": statement_id,
        },
        headers=staff_headers,
    )
    assert explanation.status_code == 201, explanation.text
    legal_issue = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings",
        json={
            "kind": "legal_issue",
            "allegation_id": allegation_id,
            "parent_id": issue_id,
            "text": (
                "Whether the denial is unsupported when delivery and tax payment are recorded."
            ),
        },
        headers=owner_headers,
    )
    assert legal_issue.status_code == 201, legal_issue.text
    legal_issue_id = legal_issue.json()["id"]
    legal_issue_review = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings/{legal_issue_id}/reviews",
        json={
            "decision": "accept",
            "note": "Accepted synthetic legal issue for professional drafting.",
        },
        headers=owner_headers,
    )
    assert legal_issue_review.status_code == 201, legal_issue_review.text
    ground = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings",
        json={
            "kind": "potential_ground",
            "allegation_id": allegation_id,
            "parent_id": legal_issue_id,
            "text": (
                "The denial of input credit is unsupported because delivery and tax "
                "payment are recorded."
            ),
        },
        headers=owner_headers,
    )
    assert ground.status_code == 201, ground.text
    ground_id = ground.json()["id"]
    ground_evidence = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings/{ground_id}/evidence",
        json={
            "document_id": notice["document"],
            "document_version_id": notice["version"],
            "page_number": 1,
            "relevance": "supports",
            "note": "Synthetic supporting record.",
        },
        headers=owner_headers,
    )
    assert ground_evidence.status_code == 201, ground_evidence.text
    ground_review = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings/{ground_id}/reviews",
        json={
            "decision": "accept",
            "note": "Accepted synthetic potential ground for professional drafting.",
        },
        headers=owner_headers,
    )
    assert ground_review.status_code == 201, ground_review.text
    remedy = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings",
        json={
            "kind": "remedy",
            "allegation_id": allegation_id,
            "parent_id": ground_id,
            "text": "Set aside the demand and allow the input tax credit.",
        },
        headers=owner_headers,
    )
    assert remedy.status_code == 201, remedy.text
    remedy_id = remedy.json()["id"]
    remedy_review = owner.post(
        f"{API}/matters/{matter_id}/investigation/findings/{remedy_id}/reviews",
        json={
            "decision": "accept",
            "note": "Accepted synthetic remedy for the prayer.",
        },
        headers=owner_headers,
    )
    assert remedy_review.status_code == 201, remedy_review.text

    bundle = owner.post(
        f"{API}/matters/{matter_id}/investigation/bundles",
        json={
            "title": "Supporting annexure index",
            "regime": "gst",
            "transaction_reference": "INV-1",
            "missing_documents": [],
            "contradictions": [],
        },
        headers=owner_headers,
    )
    assert bundle.status_code == 201, bundle.text
    bundle_id = bundle.json()["id"]
    bundle_item = owner.post(
        f"{API}/matters/{matter_id}/investigation/bundles/{bundle_id}/items",
        json={
            "document_id": notice["document"],
            "document_version_id": notice["version"],
            "page_number": 1,
            "item_type": "supplier_invoice",
            "occurred_on": datetime(2026, 7, 15, tzinfo=UTC).isoformat(),
            "authority_level": "statutory_filing",
        },
        headers=owner_headers,
    )
    assert bundle_item.status_code == 201, bundle_item.text
    bundle_review = owner.post(
        f"{API}/matters/{matter_id}/investigation/bundles/{bundle_id}/review",
        json={
            "decision": "accepted",
            "note": "Synthetic annexure checked.",
            "missing_documents": [],
            "contradictions": [],
        },
        headers=owner_headers,
    )
    assert bundle_review.status_code == 200, bundle_review.text

    statute_link = staff.post(
        f"{API}/matters/{matter_id}/investigation/authorities",
        json={
            "subject_type": "finding",
            "subject_id": ground_id,
            "passage_id": ids["statute_passage"],
        },
        headers=staff_headers,
    )
    assert statute_link.status_code == 201, statute_link.text
    support_link = staff.post(
        f"{API}/matters/{matter_id}/investigation/authorities",
        json={
            "subject_type": "finding",
            "subject_id": ground_id,
            "passage_id": ids["support_passage"],
        },
        headers=staff_headers,
    )
    assert support_link.status_code == 201, support_link.text
    adverse_link = staff.post(
        f"{API}/matters/{matter_id}/investigation/authorities",
        json={
            "subject_type": "finding",
            "subject_id": ground_id,
            "passage_id": ids["adverse_passage"],
        },
        headers=staff_headers,
    )
    assert adverse_link.status_code == 201, adverse_link.text
    supported = owner.post(
        f"{API}/matters/{matter_id}/investigation/authorities/"
        f"{support_link.json()['id']}/assessments",
        json={
            "role": "supporting",
            "binding_state": "persuasive",
            "passage_supports": True,
            "similar_facts": "Delivery and payment proved.",
            "treatment_known": True,
            "confirm": True,
            "note": "Synthetic supporting authority reviewed.",
        },
        headers=owner_headers,
    )
    assert supported.status_code == 201, supported.text
    adverse_assessment = owner.post(
        f"{API}/matters/{matter_id}/investigation/authorities/"
        f"{adverse_link.json()['id']}/assessments",
        json={
            "role": "adverse",
            "binding_state": "persuasive",
            "differing_facts": "Receipt is proved by the bank receipt recorded in this matter.",
            "treatment_known": True,
            "confirm": True,
            "note": "Synthetic adverse authority distinguished on material facts.",
        },
        headers=owner_headers,
    )
    assert adverse_assessment.status_code == 201, adverse_assessment.text

    # 7. Integrated investigation report and point-wise advocate review.
    report = owner.get(f"{API}/matters/{matter_id}/investigation-report", headers=owner_headers)
    assert report.status_code == 200, report.text
    report_data = report.json()
    staff_review = staff.post(
        f"{API}/matters/{matter_id}/investigation-report/reviews",
        json={
            "expected_report_sha256": report_data["report_sha256"],
            "kind": "staff_preliminary",
            "section_key": "9_statutory_provisions",
            "finding_id": legal_issue_id,
            "decision": "prepared",
            "note": "Synthetic staff preliminary review of the statutory provisions point.",
        },
        headers=staff_headers,
    )
    assert staff_review.status_code == 201, staff_review.text
    advocate_review = owner.post(
        f"{API}/matters/{matter_id}/investigation-report/reviews",
        json={
            "expected_report_sha256": report_data["report_sha256"],
            "kind": "advocate_point_review",
            "section_key": "9_statutory_provisions",
            "finding_id": legal_issue_id,
            "decision": "approved_point",
            "note": "Synthetic advocate approves the point against the exact report.",
        },
        headers=owner_headers,
    )
    assert advocate_review.status_code == 201, advocate_review.text

    # 8. Complete the checklist and move to the strategy approval stage.
    workflow = owner.get(f"{API}/matters/{matter_id}/workflow", headers=owner_headers).json()
    for item in workflow["checklist"]:
        updated = owner.put(
            f"{API}/matters/{matter_id}/workflow/checklist/{item['item_id']}",
            json={
                "status": "done",
                "evidence": f"Synthetic evidence recorded for {item['item_id']}.",
                "expected_version": item["version"],
            },
            headers=owner_headers,
        )
        assert updated.status_code == 200, updated.text
    moved = owner.post(
        f"{API}/matters/{matter_id}/workflow/transition",
        json={
            "to_stage": "strategy_approval",
            "reason": "Synthetic full workflow exercises the approved strategy stage.",
        },
        headers=owner_headers,
    )
    assert moved.status_code == 201, moved.text

    # 9. Governed drafting: create the draft, approve the current revision,
    # then make a later revision so the earlier revision is stale for export.
    draft = staff.post(
        f"{API}/matters/{matter_id}/drafting/drafts",
        json={"draft_type": "gst_first_appeal", "title": "Synthetic first appeal"},
        headers=staff_headers,
    )
    assert draft.status_code == 201, draft.text
    draft_body = draft.json()
    revision = draft_body["revisions"][0]
    assert revision["blockers"] == [], revision["blockers"]
    approved_draft = owner.post(
        f"{API}/matters/{matter_id}/drafting/drafts/{draft_body['id']}/revisions/"
        f"{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Synthetic advocate approved the draft revision paragraph by paragraph.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=owner_headers,
    )
    assert approved_draft.status_code == 200, approved_draft.text
    newer = staff.post(
        f"{API}/matters/{matter_id}/drafting/drafts/{draft_body['id']}/revisions",
        json={},
        headers=staff_headers,
    )
    assert newer.status_code == 201, newer.text
    newer_revision = newer.json()["revisions"][-1]
    stale_export = owner.post(
        f"{API}/matters/{matter_id}/exports/draft",
        json={
            "draft_id": draft_body["id"],
            "revision_id": revision["id"],
            "format": "docx",
            "status": "approved",
        },
        headers=owner_headers,
    )
    assert stale_export.status_code == 409, stale_export.text
    current_export = owner.post(
        f"{API}/matters/{matter_id}/exports/draft",
        json={
            "draft_id": draft_body["id"],
            "revision_id": newer_revision["id"],
            "format": "docx",
            "status": "preview",
        },
        headers=owner_headers,
    )
    assert current_export.status_code == 200, current_export.text

    # 10. Late evidence: a document added after approval must invalidate the
    # approvals that depended on it and leave previews available.
    later = upload_pdf(
        staff,
        staff_headers,
        matter_id,
        "Synthetic bank receipt proving payment of invoice tax of INR 1000.",
        "Synthetic bank receipt proving payment of invoice tax of INR 1000.",
        settings,
    )
    evidence_change = staff.post(
        f"{API}/matters/{matter_id}/investigation/findings/{ground_id}/evidence",
        json={
            "document_id": later["document"],
            "document_version_id": later["version"],
            "page_number": 1,
            "relevance": "supports",
            "note": "Late bank receipt added after all approvals.",
        },
        headers=staff_headers,
    )
    assert evidence_change.status_code == 201, evidence_change.text

    draft_after = owner.get(
        f"{API}/matters/{matter_id}/drafting/drafts/{draft_body['id']}", headers=owner_headers
    ).json()
    assert draft_after["revisions"][0]["status"] == "invalidated"
    assert draft_after["revisions"][0]["source_current"] is False

    report_after = owner.get(
        f"{API}/matters/{matter_id}/investigation-report", headers=owner_headers
    ).json()
    assert report_after["review_state"]["stale_reviews"] >= 2
    stale_reviews = [row for row in report_after["reviews"] if row["stale"]]
    assert stale_reviews, report_after["reviews"][0]

    late_approved_export = owner.post(
        f"{API}/matters/{matter_id}/exports/draft",
        json={
            "draft_id": draft_body["id"],
            "revision_id": revision["id"],
            "format": "pdf",
            "status": "approved",
        },
        headers=owner_headers,
    )
    assert late_approved_export.status_code == 409
    late_preview = owner.post(
        f"{API}/matters/{matter_id}/exports/draft",
        json={
            "draft_id": draft_body["id"],
            "revision_id": revision["id"],
            "format": "pdf",
            "status": "preview",
        },
        headers=owner_headers,
    )
    assert late_preview.status_code == 200
    assert b"UNAPPROVED INTERNAL PREVIEW" in late_preview.content

    # 11. Independent review stage and recorded independent review.
    to_review = owner.post(
        f"{API}/matters/{matter_id}/workflow/transition",
        json={
            "to_stage": "independent_review",
            "reason": "Synthetic matter proceeds to independent review after drafting.",
        },
        headers=owner_headers,
    )
    assert to_review.status_code == 201, to_review.text
    current_report = owner.get(
        f"{API}/matters/{matter_id}/investigation-report", headers=owner_headers
    ).json()
    independent = reviewer.post(
        f"{API}/matters/{matter_id}/investigation-report/reviews",
        json={
            "expected_report_sha256": current_report["report_sha256"],
            "kind": "advocate_point_review",
            "section_key": "11_adverse_judicial_authorities",
            "decision": "approved_point",
            "note": "Independent synthetic review confirms the adverse authority is distinguished.",
        },
        headers=reviewer_headers,
    )
    assert independent.status_code == 201, independent.text

    # A read-only viewer can inspect the workflow but cannot change the stage.
    readable = viewer.get(f"{API}/matters/{matter_id}/workflow", headers=viewer_headers)
    assert readable.status_code == 200, readable.text
    denied = viewer.post(
        f"{API}/matters/{matter_id}/workflow/transition",
        json={"to_stage": "notice_received", "reason": "Viewer must not change the stage."},
        headers=viewer_headers,
    )
    assert denied.status_code == 403
