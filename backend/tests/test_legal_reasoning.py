"""Governed authority, conditions, arguments, validity, grounds and reconciliation."""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.citations import citation_key
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.interview_intelligence import rules_version
from blackcoat.main import app
from blackcoat.models import (
    ApprovalDependency,
    Base,
    Document,
    DocumentVersion,
    InvestigationFinding,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterAllegation,
    MatterMembership,
    MatterWorkflowApproval,
    User,
)
from blackcoat.reasoning import validity_catalogue
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(environment="test")
SECRET = "reasoning-test-password"  # noqa: S105 - synthetic test fixture only
BASE = "/api/v1/matters"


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
        owner = User(
            email="owner-reason@example.test",
            display_name="Owner",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        staff = User(
            email="staff-reason@example.test",
            display_name="Staff",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        admin = User(
            email="admin-reason@example.test",
            display_name="Admin",
            password_hash=hash_password(SECRET),
            role="admin",
        )
        viewer = User(
            email="viewer-reason@example.test",
            display_name="Viewer",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        matter = Matter(reference="RSN-1", title="Reasoning matter", jurisdiction="UP GST")
        db.add_all([owner, staff, admin, viewer, matter])
        db.flush()
        for user, role, authority in (
            (owner, "owner", True),
            (staff, "contributor", False),
            (admin, "owner", True),
            (viewer, "viewer", False),
        ):
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=user.id,
                    matter_role=role,
                    professional_authority=authority,
                )
            )
        document = Document(matter_id=matter.id, title="Notice", created_by_id=owner.id)
        db.add(document)
        db.flush()
        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            original_filename="notice.pdf",
            media_type="application/pdf",
            size_bytes=1024,
            sha256="1" * 64,
            storage_key="synthetic/reasoning/1",
            processing_state="available",
            uploaded_by_id=owner.id,
        )
        db.add(version)
        db.flush()
        allegation = MatterAllegation(
            matter_id=matter.id,
            reference="Para 1",
            text="Input tax credit is denied for the period under scrutiny.",
            provision="CGST Act, 2017, s. 16",
            authority="departmental_allegation",
            created_by_id=owner.id,
        )
        db.add(allegation)
        db.flush()
        candidate = InvestigationFinding(
            matter_id=matter.id,
            allegation_id=allegation.id,
            kind="candidate_fact",
            text="The supplier reported the invoice and payment was made by bank.",
            authority="candidate_fact",
            created_by_id=owner.id,
        )
        issue = InvestigationFinding(
            matter_id=matter.id,
            allegation_id=allegation.id,
            parent_id=candidate.id,
            kind="legal_issue",
            text="Whether the conditions for credit were met in this period.",
            authority="unresolved_question",
            created_by_id=owner.id,
        )
        ground = InvestigationFinding(
            matter_id=matter.id,
            allegation_id=allegation.id,
            parent_id=issue.id,
            kind="potential_ground",
            text="The denial was made without checking the supplier return.",
            authority="staff_preliminary_conclusion",
            created_by_id=owner.id,
        )
        remedy = InvestigationFinding(
            matter_id=matter.id,
            allegation_id=allegation.id,
            parent_id=ground.id,
            kind="remedy",
            text="Seek correction through the appellate forum after limitation check.",
            authority="unresolved_question",
            created_by_id=owner.id,
        )
        db.add_all([candidate, issue, ground, remedy])
        db.flush()
        source = LegalSource(
            source_key="in:parliament:cgst-act:2017",
            source_type="statute",
            title="The Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Parliament of India",
            jurisdiction="India (Central)",
            citation="CGST Act, 2017",
            citation_key=citation_key("CGST Act, 2017"),
            canonical_url="https://www.indiacode.nic.in/",
            reuse_allowed=True,
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
        sversion = LegalSourceVersion(
            source_id=source.id,
            version_label="synthetic test version",
            sha256="a" * 64,
            retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
            effective_from=datetime(2017, 7, 1, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(sversion)
        db.flush()
        passage = LegalPassage(
            source_version_id=sversion.id,
            page_number=10,
            paragraph_number=1,
            anchor="section:9",
            citation="CGST Act, 2017, s. 9",
            text="There shall be levied a tax called the central tax.",
            char_count=51,
            text_sha256="b" * 64,
            source_verified=True,
            source_authenticated=True,
            kind="section",
            section_number="9",
        )
        judgment_source = LegalSource(
            source_key="in:test:judgment:1",
            source_type="judgment",
            title="Synthetic Tribunal Decision",
            short_title="Synthetic Decision",
            issuing_authority="Test Tribunal",
            jurisdiction="India",
            citation="Synthetic Decision 2026",
            citation_key=citation_key("Synthetic Decision 2026"),
            canonical_url="https://example.test/",
            reuse_allowed=True,
            verification_state="source_authentic",
        )
        db.add(judgment_source)
        db.flush()
        jversion = LegalSourceVersion(
            source_id=judgment_source.id,
            version_label="synthetic x1",
            sha256="c" * 64,
            retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add_all([passage, jversion])
        db.commit()
        return {
            "matter": matter.id,
            "owner": owner.id,
            "document": document.id,
            "version": version.id,
            "candidate": candidate.id,
            "issue": issue.id,
            "ground": ground.id,
            "remedy": remedy.id,
            "passage": passage.id,
            "judgment_source": judgment_source.id,
            "judgment_version": jversion.id,
        }


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": SECRET})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def owner_session() -> tuple[TestClient, dict[str, str]]:
    return session("owner-reason@example.test")


def created(response) -> dict:  # type: ignore[no-untyped-def]
    assert response.status_code == 201, response.text
    return response.json()


def link_authority(client, headers, ids, **overrides):  # type: ignore[no-untyped-def]
    body = {
        "subject_type": "finding",
        "subject_id": ids["issue"],
        "passage_id": ids["passage"],
        "link_role": "supports",
    }
    body.update(overrides)
    return client.post(
        f"{BASE}/{ids['matter']}/investigation/authorities", json=body, headers=headers
    )


def test_authority_link_snapshots_exact_passage_and_refuses_missing_passage() -> None:
    ids = seed()
    client, headers = owner_session()
    response = link_authority(client, headers, ids)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["passage_id"] == ids["passage"]
    assert row["page_number"] == 10
    assert row["anchor"] == "section:9"
    assert row["version_label"] == "synthetic test version"
    assert row["passage_exists"] is True
    assert "levied" in row["passage_text"]

    missing = link_authority(client, headers, ids, passage_id="missing-passage")
    assert missing.status_code == 404

    by_citation = link_authority(
        client, headers, ids, passage_id=None, citation="CGST Act, 2017, s. 9"
    )
    assert by_citation.status_code == 201, by_citation.text
    assert by_citation.json()["canonical_citation"] == "cgst act 2017 section 9"

    unknown = link_authority(
        client, headers, ids, passage_id=None, citation="CGST Act, 2017, s. 99"
    )
    assert unknown.status_code == 422


def test_assessment_needs_differing_facts_and_authority_to_confirm() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    link = created(link_authority(client, headers, ids))
    endpoint = f"{BASE}/{ids['matter']}/investigation/authorities/{link['id']}/assessments"

    bad = staff.post(endpoint, json={"role": "distinguishable"}, headers=staff_headers)
    assert bad.status_code == 422

    denied = staff.post(
        endpoint,
        json={"role": "adverse", "differing_facts": "No hearing was given.", "confirm": True},
        headers=staff_headers,
    )
    assert denied.status_code == 403

    ok = staff.post(
        endpoint,
        json={
            "role": "adverse",
            "binding_state": "binding",
            "differing_facts": "The notice was not served in that case.",
            "similar_facts": "Both matters concern the same period.",
        },
        headers=staff_headers,
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["confirmed_by_id"] is None

    confirmed = client.post(
        endpoint,
        json={
            "role": "supporting",
            "binding_state": "persuasive",
            "passage_supports": True,
            "confirm": True,
        },
        headers=headers,
    )
    assert confirmed.status_code == 201
    assert confirmed.json()["confirmed_by_id"] is not None


def test_conditions_require_support_and_reject_stale_versions() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"

    undecided = staff.post(
        f"{base}/conditions",
        json={
            "issue_finding_id": ids["issue"],
            "code": "s16.conditions",
            "statement": "The recipient satisfies the conditions for credit.",
            "status": "satisfied",
        },
        headers=staff_headers,
    )
    assert undecided.status_code == 422

    row = created(
        staff.post(
            f"{base}/conditions",
            json={
                "issue_finding_id": ids["issue"],
                "code": "s16.conditions",
                "statement": "The recipient satisfies the conditions for credit.",
                "evidence_finding_id": ids["candidate"],
            },
            headers=staff_headers,
        )
    )
    assert row["status"] == "unknown"
    assert row["version"] == 1

    updated = staff.post(
        f"{base}/conditions/{row['id']}",
        json={"status": "satisfied", "expected_version": 1},
        headers=staff_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2

    stale = staff.post(
        f"{base}/conditions/{row['id']}",
        json={"status": "unknown", "expected_version": 1},
        headers=staff_headers,
    )
    assert stale.status_code == 409

    denied = staff.post(
        f"{base}/conditions/{row['id']}/review",
        json={"note": "Reviewed against the record."},
        headers=staff_headers,
    )
    assert denied.status_code == 403
    reviewed = client.post(
        f"{base}/conditions/{row['id']}/review",
        json={"note": "Reviewed against the record."},
        headers=headers,
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["reviewed_by_id"] is not None


def test_argument_approval_needs_authority_and_professional_power() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"

    argument = created(
        staff.post(
            f"{base}/arguments",
            json={
                "ground_finding_id": ids["ground"],
                "text": "The denial ignores the supplier return on record.",
                "basis": "The return was filed before the notice.",
            },
            headers=staff_headers,
        )
    )
    assert argument["status"] == "potential"

    review = {
        "status": "advocate_approved",
        "note": "Approved after reading.",
        "adverse_authority_status": "none_found_documented",
        "adverse_authority_note": "Checked the scheme and found no adverse binding authority.",
    }
    early = client.post(f"{base}/arguments/{argument['id']}/review", json=review, headers=headers)
    assert early.status_code == 409

    denied = staff.post(
        f"{base}/arguments/{argument['id']}/review",
        json={**review, "status": "verified"},
        headers=staff_headers,
    )
    assert denied.status_code == 403

    link = created(
        link_authority(client, headers, ids, subject_type="argument", subject_id=argument["id"])
    )
    link_only = client.post(
        f"{base}/arguments/{argument['id']}/review", json=review, headers=headers
    )
    assert link_only.status_code == 409
    assert "proposition_support" in link_only.json()["detail"]

    created(
        client.post(
            f"{base}/authorities/{link['id']}/assessments",
            json={
                "role": "supporting",
                "binding_state": "persuasive",
                "similar_facts": (
                    "Both matters deny input credit without checking the supplier return."
                ),
                "passage_supports": True,
            },
            headers=headers,
        )
    )
    verification = client.get(f"{base}/arguments/{argument['id']}/verification", headers=headers)
    assert verification.status_code == 200
    dims = {row["key"]: row["state"] for row in verification.json()["dimensions"]}
    assert len(dims) == 9
    assert dims["citation_identity"] == "met"
    assert dims["passage_authenticity"] == "met"
    assert dims["proposition_support"] == "met"
    assert dims["professional_approval"] == "missing"

    approved = client.post(
        f"{base}/arguments/{argument['id']}/review", json=review, headers=headers
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "advocate_approved"
    assert approved.json()["authority_count"] == 1
    after = client.get(f"{base}/arguments/{argument['id']}/verification", headers=headers)
    assert after.json()["snapshot_current"] is True
    assert after.json()["ready_for_verification"] is True


def test_validity_framework_has_eleven_checks_and_never_declares_void() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"
    catalogue = validity_catalogue()
    assert len(catalogue) == 11
    assert {row["code"] for row in catalogue} >= {"limitation", "jurisdiction"}

    listed = client.get(f"{base}/validity", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 11
    assert all(row["status"] == "not_examined" for row in listed.json())

    thin = staff.post(
        f"{base}/validity/limitation",
        json={"status": "confirmed_defect", "finding": "short"},
        headers=staff_headers,
    )
    assert thin.status_code == 422

    no_anchor = staff.post(
        f"{base}/validity/limitation",
        json={
            "status": "confirmed_defect",
            "finding": "The notice was issued after the limitation period closed.",
        },
        headers=staff_headers,
    )
    assert no_anchor.status_code == 422

    denied = staff.post(
        f"{base}/validity/limitation",
        json={
            "status": "advocate_approved",
            "finding": "Examined the dates on the notice and the order.",
            "document_id": ids["document"],
            "document_version_id": ids["version"],
        },
        headers=staff_headers,
    )
    assert denied.status_code == 403

    recorded = staff.post(
        f"{base}/validity/limitation",
        json={
            "status": "potential_objection",
            "finding": "The notice date appears to fall after the period.",
            "document_id": ids["document"],
            "document_version_id": ids["version"],
            "page_number": 1,
        },
        headers=staff_headers,
    )
    assert recorded.status_code == 200, recorded.text
    assert recorded.json()["status"] == "potential_objection"
    assert recorded.json()["document_version_id"] == ids["version"]


def test_ground_details_remedies_and_reconciliation() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"

    detail = staff.post(
        f"{base}/grounds/{ids['ground']}/details",
        json={
            "material_facts": "Invoice, payment and receipt are on record.",
            "defect": "The order does not discuss the supplier return.",
            "missing_information": "The hearing record is still awaited.",
            "proposed_argument": "The denial lacks the required examination.",
        },
        headers=staff_headers,
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["defect"].startswith("The order")

    linked = staff.post(
        f"{base}/grounds/{ids['ground']}/remedies",
        json={"remedy_finding_id": ids["remedy"], "note": "Appeal after limitation check."},
        headers=staff_headers,
    )
    assert linked.status_code == 200, linked.text
    assert linked.json()["remedies"][0]["remedy_finding_id"] == ids["remedy"]

    first = created(
        staff.post(
            f"{base}/reconciliation",
            json={
                "tax_period": "2022-23",
                "tax_head": "IGST",
                "transaction_reference": "INV/1",
                "demand_amount": "100.10",
                "disputed_amount": "40.05",
                "discrepancy": "Return does not match the invoice register.",
            },
            headers=staff_headers,
        )
    )
    assert first["admitted_amount"] is None
    assert first["demand_amount"] == "100.10"

    created(
        staff.post(
            f"{base}/reconciliation",
            json={
                "tax_period": "2022-23",
                "tax_head": "CGST",
                "demand_amount": "0.20",
                "disputed_amount": "0.10",
            },
            headers=staff_headers,
        )
    )
    summary = client.get(f"{base}/reconciliation/summary", headers=headers)
    assert summary.status_code == 200
    period = summary.json()["periods"][0]
    assert period["demand_total"] == "100.30"
    assert period["disputed_total"] == "40.15"
    assert period["admitted_total"] == "0.00"
    assert "not an admitted" in summary.json()["notice"]


def test_narrow_invalidation_only_withdraws_the_dependent_approval() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"

    first = created(
        staff.post(
            f"{base}/conditions",
            json={
                "issue_finding_id": ids["issue"],
                "code": "cond.a",
                "statement": "First condition for the narrow withdrawal check.",
                "evidence_finding_id": ids["candidate"],
            },
            headers=staff_headers,
        )
    )
    second = created(
        staff.post(
            f"{base}/conditions",
            json={
                "issue_finding_id": ids["issue"],
                "code": "cond.b",
                "statement": "Second condition for the narrow withdrawal check.",
                "evidence_finding_id": ids["candidate"],
            },
            headers=staff_headers,
        )
    )
    with TestingSession() as db:
        approvals = []
        for condition_id in (first["id"], second["id"]):
            approval = MatterWorkflowApproval(
                matter_id=ids["matter"],
                stage="strategy_approval",
                decision="approved",
                checklist_sha256="a" * 64,
                methodology_version="1.0",
                approver_user_id=ids["owner"],
            )
            db.add(approval)
            db.flush()
            db.add(
                ApprovalDependency(
                    approval_id=approval.id,
                    matter_id=ids["matter"],
                    subject_type="condition",
                    subject_id=condition_id,
                )
            )
            approvals.append(approval.id)
        db.commit()

    updated = staff.post(
        f"{base}/conditions/{first['id']}",
        json={"status": "not_applicable", "expected_version": 1},
        headers=staff_headers,
    )
    assert updated.status_code == 200, updated.text

    with TestingSession() as db:
        rows = {row.id: row.invalidated_at for row in db.query(MatterWorkflowApproval).all()}
    assert rows[approvals[0]] is not None
    assert rows[approvals[1]] is None
    assert client.get(f"{base}/conditions", headers=headers).status_code == 200


def test_synthetic_precedent_can_never_be_approved() -> None:
    ids = seed()
    client, headers = owner_session()
    admin, admin_headers = session("admin-reason@example.test")
    del client, headers
    body = {
        "source_id": ids["judgment_source"],
        "source_version_id": ids["judgment_version"],
        "case_name": "Synthetic Supplier Case",
        "court": "Test Tribunal",
        "bench": "Single Bench",
        "citation": "Synthetic 1",
        "outcome": "Appeal allowed on the stated facts.",
        "ratio_decidendi": "A denial must consider the supplier return.",
        "questions_of_law": "Must the officer examine the return?",
        "material_facts": "Return filed; credit denied without examination.",
        "synthetic": True,
    }
    decision = created(admin.post("/api/v1/legal/decisions", json=body, headers=admin_headers))
    assert decision["verification_state"] == "unverified"
    assert decision["synthetic"] is True

    refused = admin.post(
        f"/api/v1/legal/decisions/{decision['id']}/review",
        json={"decision": "approved", "note": "Checked against the document."},
        headers=admin_headers,
    )
    assert refused.status_code == 422
    assert "synthetic" in refused.json()["detail"].lower()

    treated = admin.post(
        f"/api/v1/legal/decisions/{decision['id']}/treatments",
        json={"treatment": "followed", "note": "Followed in a later synthetic matter."},
        headers=admin_headers,
    )
    assert treated.status_code == 201, treated.text
    assert treated.json()["treatments"][0]["treatment"] == "followed"


def test_adaptive_questions_are_bound_to_the_real_rules_version() -> None:
    ids = seed()
    client, headers = owner_session()
    created_session = client.post(
        f"{BASE}/{ids['matter']}/interviews",
        json={"title": "Client interview", "regime": "gst"},
        headers=headers,
    )
    assert created_session.status_code == 201, created_session.text
    session_id = created_session.json()["session"]["id"]
    endpoint = f"{BASE}/{ids['matter']}/interviews/{session_id}"

    suggestions = client.get(f"{endpoint}/suggestions", headers=headers)
    assert suggestions.status_code == 200
    assert suggestions.json()["rules_version"] == rules_version()
    codes = [row["code"] for row in suggestions.json()["suggestions"]]
    assert codes

    fake = client.post(
        f"{endpoint}/questions",
        json={
            "code": "adaptive.not_a_real_rule",
            "category": "follow_up",
            "prompt": "Invented question that no rule produced today?",
            "origin": "adaptive_rule",
        },
        headers=headers,
    )
    assert fake.status_code == 422

    first_code = codes[0]
    suggestion = next(row for row in suggestions.json()["suggestions"] if row["code"] == first_code)
    added = client.post(
        f"{endpoint}/questions",
        json={
            "code": suggestion["code"],
            "category": suggestion["category"],
            "prompt": suggestion["prompt"],
            "rationale": suggestion["rationale"],
            "origin": "adaptive_rule",
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    assert added.json()["rules_version"] == rules_version()
    assert added.json()["origin"] == "adaptive_rule"


def test_verified_argument_cannot_be_unsupported_and_authority_is_never_self_granted() -> None:
    ids = seed()
    client, headers = owner_session()
    staff, staff_headers = session("staff-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"

    argument = created(
        staff.post(
            f"{base}/arguments",
            json={
                "ground_finding_id": ids["ground"],
                "text": "The demand ignores the reconciliation of the supplier return.",
                "basis": "The return and the ledger are on record.",
            },
            headers=staff_headers,
        )
    )
    review = {
        "status": "verified",
        "note": "Checked the record but linked no law.",
        "adverse_authority_status": "unresolved",
        "adverse_authority_note": "No research yet on adverse authority for this point.",
    }
    unsupported = client.post(
        f"{base}/arguments/{argument['id']}/review", json=review, headers=headers
    )
    assert unsupported.status_code == 409
    assert "citation_identity" in unsupported.json()["detail"]

    # No route exists to grant professional authority, so no request can grant it.
    schema = app.openapi()["paths"]
    grant_paths = [
        (path, method)
        for path, operations in schema.items()
        for method in operations
        if "membership" in path.lower() or "professional_authority" in path.lower()
    ]
    assert grant_paths == []

    # An owner without the explicit professional flag is refused every review act.
    with TestingSession() as db:
        membership = (
            db.query(MatterMembership)
            .filter_by(matter_id=ids["matter"], user_id=ids["owner"])
            .one()
        )
        membership.professional_authority = False
        db.commit()
    refused = client.post(
        f"{base}/arguments/{argument['id']}/review",
        json={**review, "note": "Owner tried to verify the argument."},
        headers=headers,
    )
    assert refused.status_code == 403

    # An admin keeps professional authority without a membership flag.
    admin, admin_headers = session("admin-reason@example.test")
    link = created(
        link_authority(
            admin, admin_headers, ids, subject_type="argument", subject_id=argument["id"]
        )
    )
    created(
        admin.post(
            f"{base}/authorities/{link['id']}/assessments",
            json={
                "role": "supporting",
                "binding_state": "persuasive",
                "similar_facts": "The facts and the provision are the same.",
                "passage_supports": True,
            },
            headers=admin_headers,
        )
    )
    admin_ok = admin.post(
        f"{base}/arguments/{argument['id']}/review",
        json={
            **review,
            "adverse_authority_status": "none_found_documented",
            "adverse_authority_note": (
                "Admin searched the statute and record for adverse authority."
            ),
            "note": "Admin verified against the linked passage and assessment.",
        },
        headers=admin_headers,
    )
    assert admin_ok.status_code == 200, admin_ok.text
    assert admin_ok.json()["status"] == "verified"


def test_viewer_reads_but_cannot_write_and_outsider_sees_nothing() -> None:
    ids = seed()
    client, headers = owner_session()
    viewer, viewer_headers = session("viewer-reason@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"
    created(link_authority(client, headers, ids))

    assert viewer.get(f"{base}/authorities", headers=viewer_headers).status_code == 200
    assert viewer.get(f"{base}/validity", headers=viewer_headers).status_code == 200
    assert (
        viewer.post(
            f"{base}/authorities",
            json={
                "subject_type": "finding",
                "subject_id": ids["issue"],
                "passage_id": ids["passage"],
            },
            headers=viewer_headers,
        ).status_code
        == 403
    )
    with TestingSession() as db:
        db.add(
            User(
                email="outsider-reason@example.test",
                display_name="Outsider",
                password_hash=hash_password(SECRET),
                role="staff",
            )
        )
        db.commit()
    outsider, outsider_headers = session("outsider-reason@example.test")
    assert outsider.get(f"{base}/authorities", headers=outsider_headers).status_code == 404
    assert outsider.get(f"{base}/validity", headers=outsider_headers).status_code == 404
