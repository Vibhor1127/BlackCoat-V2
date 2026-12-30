"""Allegation-to-remedy chain, transaction bundles, review binding and the report."""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    Document,
    DocumentVersion,
    InvestigationFinding,
    Matter,
    MatterMembership,
    MatterWorkflowApproval,
    User,
)
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(environment="test")
SECRET = "investigation-test-password"  # noqa: S105 - synthetic test fixture only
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
    """Owner holds professional authority. Staff and an owner-without-authority do not."""
    with TestingSession() as db:
        people = {
            role: User(
                email=f"{role}-inv@example.test",
                display_name=role.title(),
                password_hash=hash_password(SECRET),
                role="staff",
            )
            for role in ("owner", "staff", "bare_owner", "viewer", "outsider")
        }
        matter = Matter(reference="INV-1", title="Investigation matter", jurisdiction="UP GST")
        other = Matter(reference="INV-2", title="Another matter", jurisdiction="UP GST")
        db.add_all([*people.values(), matter, other])
        db.flush()
        roles = {
            "owner": ("owner", True),
            "staff": ("contributor", False),
            "bare_owner": ("owner", False),
            "viewer": ("viewer", False),
        }
        for role, (matter_role, authority) in roles.items():
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=people[role].id,
                    matter_role=matter_role,
                    professional_authority=authority,
                )
            )
        documents: dict[str, str] = {}
        for index, matter_row in enumerate((matter, other), start=1):
            document = Document(
                matter_id=matter_row.id,
                title=f"Invoice {index}",
                created_by_id=people["owner"].id,
            )
            db.add(document)
            db.flush()
            version = DocumentVersion(
                document_id=document.id,
                version_number=1,
                original_filename=f"invoice-{index}.pdf",
                media_type="application/pdf",
                size_bytes=1024,
                sha256=f"{index}" * 64,
                storage_key=f"synthetic/investigation/{index}",
                processing_state="available",
                uploaded_by_id=people["owner"].id,
            )
            db.add(version)
            db.flush()
            documents[matter_row.id] = document.id
            documents[f"{matter_row.id}:version"] = version.id
        db.commit()
        return {
            "matter": matter.id,
            "other": other.id,
            "document": documents[matter.id],
            "version": documents[f"{matter.id}:version"],
            "foreign_document": documents[other.id],
            "foreign_version": documents[f"{other.id}:version"],
            "owner": people["owner"].id,
        }


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": f"{email}-inv@example.test", "password": SECRET},
        ).status_code
        == 200
    )
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def add_allegation(client, headers, matter_id, reference="Para 4", **overrides):
    body = {
        "reference": reference,
        "text": "The input tax credit claimed from the supplier is denied for the period.",
        "provision": "CGST Act, 2017, s. 16",
        "amount": 125000,
        "tax_period": "FY 2022-23",
    }
    body.update(overrides)
    return client.post(f"{BASE}/{matter_id}/investigation/allegations", json=body, headers=headers)


def add_statement(client, headers, matter_id):
    created = client.post(
        f"{BASE}/{matter_id}/interviews",
        json={"title": "Client interview", "regime": "gst"},
        headers=headers,
    )
    session_id = created.json()["session"]["id"]
    statement = client.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements",
        json={
            "kind": "client_explanation",
            "text": "The goods were received and payment was made through the bank.",
        },
        headers=headers,
    ).json()
    return session_id, statement


def created(response):
    assert response.status_code == 201, response.text
    return response.json()


def chain(client, headers, matter_id, statement_id, document_id, version_id, reference="Para 4"):
    allegation = created(add_allegation(client, headers, matter_id, reference))
    explanation = client.post(
        f"{BASE}/{matter_id}/investigation/findings",
        json={
            "kind": "client_explanation",
            "allegation_id": allegation["id"],
            "statement_id": statement_id,
        },
        headers=headers,
    )
    evidence = client.post(
        f"{BASE}/{matter_id}/investigation/findings",
        json={
            "kind": "documentary_evidence",
            "allegation_id": allegation["id"],
            "parent_id": created(explanation)["id"],
            "document_id": document_id,
            "document_version_id": version_id,
            "page_number": 1,
        },
        headers=headers,
    )
    candidate = client.post(
        f"{BASE}/{matter_id}/investigation/findings",
        json={
            "kind": "candidate_fact",
            "allegation_id": allegation["id"],
            "parent_id": created(evidence)["id"],
            "text": "The goods were received and the bank statement shows the payment.",
        },
        headers=headers,
    )
    return (
        allegation,
        created(explanation),
        created(evidence),
        created(candidate),
    )


def test_every_finding_carries_only_the_authority_of_its_kind() -> None:
    ids = seed()
    owner, headers = session("owner")
    _, statement = add_statement(owner, headers, ids["matter"])
    recorded = owner.get(f"{BASE}/{ids['matter']}/investigation/statements", headers=headers)
    assert recorded.status_code == 200
    assert [row["id"] for row in recorded.json()] == [statement["id"]]
    assert recorded.json()[0]["authority"] == "client_reported_fact"

    allegation, explanation, evidence, candidate = chain(
        owner, headers, ids["matter"], statement["id"], ids["document"], ids["version"]
    )
    assert allegation["authority"] == "departmental_allegation"
    assert explanation["authority"] == "client_reported_fact"
    # The client's exact words are copied from the recorded statement version.
    assert explanation["text"] == statement["text"]
    assert explanation["statement_id"] == statement["id"]
    assert evidence["authority"] == "documentary_evidence"
    assert candidate["authority"] == "candidate_fact"
    assert candidate["review_state"] == "unverified"

    direct = owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings",
        json={
            "kind": "reviewed_fact",
            "allegation_id": allegation["id"],
            "text": "This fact is verified.",
        },
        headers=headers,
    )
    # The request model refuses the kind before the handler ever sees it.
    assert direct.status_code == 422


def test_legal_reasoning_must_follow_a_recorded_fact() -> None:
    ids = seed()
    owner, headers = session("owner")
    allegation = add_allegation(owner, headers, ids["matter"]).json()
    premature = owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings",
        json={
            "kind": "potential_ground",
            "allegation_id": allegation["id"],
            "text": "The denial violates the conditions of section 16.",
        },
        headers=headers,
    )
    assert premature.status_code == 422
    assert "follow a recorded fact" in premature.json()["detail"]

    _, statement = add_statement(owner, headers, ids["matter"])
    _, _, _, candidate = chain(
        owner,
        headers,
        ids["matter"],
        statement["id"],
        ids["document"],
        ids["version"],
        reference="Para 9",
    )
    ground = owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings",
        json={
            "kind": "potential_ground",
            "parent_id": candidate["id"],
            "text": "The denial was made without verifying the supplier's return.",
        },
        headers=headers,
    )
    assert ground.status_code == 201
    assert ground.json()["authority"] == "staff_preliminary_conclusion"
    remedy = owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings",
        json={
            "kind": "remedy",
            "parent_id": ground.json()["id"],
            "text": "File an appeal after verifying the limitation for this order.",
        },
        headers=headers,
    )
    assert remedy.status_code == 201
    assert remedy.json()["authority"] == "unresolved_question"

    # A factual finding may not hang below a legal conclusion.
    backwards = owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings",
        json={
            "kind": "candidate_fact",
            "allegation_id": allegation["id"],
            "parent_id": ground.json()["id"],
            "text": "The supplier did report the invoice.",
        },
        headers=headers,
    )
    assert backwards.status_code == 422


def test_a_reviewed_fact_needs_professional_authority_and_evidence() -> None:
    ids = seed()
    owner, headers = session("owner")
    bare, bare_headers = session("bare_owner")
    staff, staff_headers = session("staff")
    _, statement = add_statement(owner, headers, ids["matter"])
    allegation, _, _, candidate = chain(
        owner, headers, ids["matter"], statement["id"], ids["document"], ids["version"]
    )
    endpoint = f"{BASE}/{ids['matter']}/investigation/findings/{candidate['id']}/reviews"

    # Owning the matter is not professional authority.
    assert (
        bare.post(
            endpoint,
            json={"decision": "accept", "note": "Looks right to me."},
            headers=bare_headers,
        ).status_code
        == 403
    )
    assert (
        staff.post(
            endpoint,
            json={"decision": "accept", "note": "Looks right to me."},
            headers=staff_headers,
        ).status_code
        == 403
    )
    # No evidence is linked yet, so the candidate cannot become verified.
    no_evidence = owner.post(
        endpoint, json={"decision": "accept", "note": "Accepted on the record."}, headers=headers
    )
    assert no_evidence.status_code == 409
    assert "without evidence" in no_evidence.json()["detail"]

    linked = owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings/{candidate['id']}/evidence",
        json={
            "document_id": ids["document"],
            "document_version_id": ids["version"],
            "page_number": 2,
            "relevance": "supports",
        },
        headers=headers,
    )
    assert linked.status_code == 201
    accepted = owner.post(
        endpoint,
        json={"decision": "accept", "note": "The bank statement supports the fact."},
        headers=headers,
    )
    assert accepted.status_code == 201
    assert accepted.json()["review_state"] == "accepted"
    assert accepted.json()["reviews"][0]["decision"] == "accept"

    findings = owner.get(f"{BASE}/{ids['matter']}/investigation/findings", headers=headers).json()
    reviewed = [row for row in findings if row["kind"] == "reviewed_fact"]
    assert len(reviewed) == 1
    assert reviewed[0]["authority"] == "verified_fact"
    assert reviewed[0]["parent_id"] == candidate["id"]
    # An allegation alone never becomes a verified fact.
    assert allegation["authority"] == "departmental_allegation"


def test_a_material_change_makes_the_review_stale_and_withdraws_the_approval() -> None:
    ids = seed()
    owner, headers = session("owner")
    _, statement = add_statement(owner, headers, ids["matter"])
    _, _, _, candidate = chain(
        owner, headers, ids["matter"], statement["id"], ids["document"], ids["version"]
    )
    finding_id = candidate["id"]
    owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings/{finding_id}/evidence",
        json={"document_id": ids["document"], "document_version_id": ids["version"]},
        headers=headers,
    )
    owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings/{finding_id}/reviews",
        json={"decision": "accept", "note": "Accepted after reading the invoice."},
        headers=headers,
    )
    with TestingSession() as db:
        db.add(
            MatterWorkflowApproval(
                matter_id=ids["matter"],
                stage="strategy_approval",
                decision="approved",
                checklist_sha256="a" * 64,
                methodology_version="1.0",
                note="Findings accepted.",
                approver_user_id=ids["owner"],
            )
        )
        db.commit()

    # A contra evidence link is a material change.
    owner.post(
        f"{BASE}/{ids['matter']}/investigation/findings/{finding_id}/evidence",
        json={
            "document_id": ids["document"],
            "document_version_id": ids["version"],
            "relevance": "contradicts",
            "note": "The ledger shows no matching payment.",
        },
        headers=headers,
    )
    findings = owner.get(f"{BASE}/{ids['matter']}/investigation/findings", headers=headers).json()
    changed = next(row for row in findings if row["id"] == finding_id)
    assert changed["stale"] is True
    assert changed["reviews"][0]["stale"] is True
    workflow = owner.get(f"{BASE}/{ids['matter']}/workflow", headers=headers).json()
    assert workflow["approvals"][0]["stale"] is True
    assert "evidence" in workflow["approvals"][0]["invalidated_reason"].lower()
    with TestingSession() as db:
        events = [
            event.event_type
            for event in db.scalars(
                select(AuditEvent).where(AuditEvent.event_type == "matter.approvals_invalidated")
            ).all()
        ]
        row = db.scalars(select(MatterWorkflowApproval)).one()
    assert events
    assert row.invalidated_at is not None


def test_a_correction_appends_a_new_finding_and_keeps_the_old_one() -> None:
    ids = seed()
    owner, headers = session("owner")
    _, statement = add_statement(owner, headers, ids["matter"])
    _, _, _, candidate = chain(
        owner, headers, ids["matter"], statement["id"], ids["document"], ids["version"]
    )
    endpoint = f"{BASE}/{ids['matter']}/investigation/findings/{candidate['id']}/reviews"
    assert (
        owner.post(
            endpoint, json={"decision": "correct", "note": "The date is wrong."}, headers=headers
        ).status_code
        == 422
    )
    corrected = owner.post(
        endpoint,
        json={
            "decision": "correct",
            "note": "The goods arrived in April, not March.",
            "corrected_text": "The goods were received in April and the bank payment was made.",
        },
        headers=headers,
    )
    assert corrected.status_code == 201
    assert corrected.json()["review_state"] == "superseded"
    findings = owner.get(f"{BASE}/{ids['matter']}/investigation/findings", headers=headers).json()
    replacement = [row for row in findings if row["review_state"] == "corrected"]
    assert len(replacement) == 1
    assert replacement[0]["version"] == 2
    assert "April" in replacement[0]["text"]
    with TestingSession() as db:
        # Explanation, documentary evidence, candidate fact and the correction stand.
        assert len(db.scalars(select(InvestigationFinding)).all()) == 4


def test_transaction_bundle_is_ordered_by_the_recorded_date_only() -> None:
    ids = seed()
    owner, headers = session("owner")
    bundle = owner.post(
        f"{BASE}/{ids['matter']}/investigation/bundles",
        json={
            "title": "Disputed purchase of March 2022",
            "regime": "gst",
            "transaction_reference": "INV/22-23/104",
            "narrative": "Purchase, payment and goods receipt for the disputed invoice.",
        },
        headers=headers,
    )
    assert bundle.status_code == 201
    bundle_id = bundle.json()["id"]
    assert bundle.json()["items"] == []

    items = [
        ("bank_payment", datetime(2022, 4, 2, tzinfo=UTC)),
        ("supplier_invoice", datetime(2022, 3, 5, tzinfo=UTC)),
        ("goods_receipt", datetime(2022, 3, 20, tzinfo=UTC)),
    ]
    for item_type, occurred_on in items:
        added = owner.post(
            f"{BASE}/{ids['matter']}/investigation/bundles/{bundle_id}/items",
            json={
                "document_id": ids["document"],
                "document_version_id": ids["version"],
                "item_type": item_type,
                "occurred_on": occurred_on.isoformat(),
            },
            headers=headers,
        )
        assert added.status_code == 201
    detail = owner.get(
        f"{BASE}/{ids['matter']}/investigation/bundles/{bundle_id}", headers=headers
    ).json()
    assert [row["item_type"] for row in detail["items"]] == [
        "supplier_invoice",
        "goods_receipt",
        "bank_payment",
    ]
    unknown = owner.post(
        f"{BASE}/{ids['matter']}/investigation/bundles/{bundle_id}/items",
        json={
            "document_id": ids["document"],
            "document_version_id": ids["version"],
            "item_type": "guess",
            "occurred_on": datetime(2022, 3, 5, tzinfo=UTC).isoformat(),
        },
        headers=headers,
    )
    assert unknown.status_code == 422
    # A document from another matter can never enter this bundle.
    foreign = owner.post(
        f"{BASE}/{ids['matter']}/investigation/bundles/{bundle_id}/items",
        json={
            "document_id": ids["foreign_document"],
            "document_version_id": ids["foreign_version"],
            "item_type": "supplier_invoice",
            "occurred_on": datetime(2022, 3, 5, tzinfo=UTC).isoformat(),
        },
        headers=headers,
    )
    assert foreign.status_code == 404


def test_cross_matter_isolation_and_write_roles() -> None:
    ids = seed()
    owner, owner_headers = session("owner")
    viewer, viewer_headers = session("viewer")
    outsider, outsider_headers = session("outsider")
    allegation = add_allegation(owner, owner_headers, ids["matter"]).json()

    assert viewer.get(f"{BASE}/{ids['matter']}/investigation/allegations").status_code == 200
    assert add_allegation(viewer, viewer_headers, ids["matter"], "Para 5").status_code == 403
    assert outsider.get(f"{BASE}/{ids['matter']}/investigation/allegations").status_code == 404
    assert add_allegation(outsider, outsider_headers, ids["matter"], "Para 6").status_code == 404
    assert outsider.get(f"{BASE}/{ids['matter']}/investigation/report").status_code == 404
    # An allegation of another matter is not reachable through this matter.
    foreign = owner.post(
        f"{BASE}/{ids['other']}/investigation/findings",
        json={
            "kind": "candidate_fact",
            "allegation_id": allegation["id"],
            "text": "A fact that belongs to the first matter.",
        },
        headers=owner_headers,
    )
    assert foreign.status_code == 404


def test_the_preliminary_report_keeps_unverified_findings_visible() -> None:
    ids = seed()
    owner, headers = session("owner")
    _, statement = add_statement(owner, headers, ids["matter"])
    chain(owner, headers, ids["matter"], statement["id"], ids["document"], ids["version"])
    owner.post(
        f"{BASE}/{ids['matter']}/interviews",
        json={"title": "Follow-up", "regime": "income_tax"},
        headers=headers,
    )
    report = owner.get(f"{BASE}/{ids['matter']}/investigation/report", headers=headers)
    assert report.status_code == 200
    body = report.json()
    assert body["stage"] == "preliminary_investigation"
    assert "not a legal reply" in body["notice"]
    sections = body["sections"]
    assert len(sections) == 12
    assert sections["2_departmental_allegations"][0]["authority"] == "departmental_allegation"
    assert sections["4_client_position"][0]["authority"] == "client_reported_fact"
    assert sections["7_financial_discrepancies"][0]["amount"] == 125000
    # The client answered, so the allegation is marked as explained but not verified.
    assert sections["7_financial_discrepancies"][0]["explained"] is True
    assert any(row["kind"] == "candidate_fact" for row in body["unverified_findings"])
    assert body["reviewed_facts"] == []


def test_adaptive_questions_follow_the_notice_and_its_gaps() -> None:
    ids = seed()
    owner, headers = session("owner")
    session_id = owner.post(
        f"{BASE}/{ids['matter']}/interviews",
        json={"title": "Client interview", "regime": "gst"},
        headers=headers,
    ).json()["session"]["id"]
    endpoint = f"{BASE}/{ids['matter']}/interviews/{session_id}/suggestions"

    empty = owner.get(endpoint, headers=headers).json()
    codes = [row["code"] for row in empty["suggestions"]]
    assert "adaptive.notice_complete" in codes
    assert "adaptive.service_details" in codes
    assert empty["provider"] == "deterministic"

    add_allegation(owner, headers, ids["matter"])
    after = owner.get(endpoint, headers=headers).json()["suggestions"]
    codes = [row["code"] for row in after]
    assert "adaptive.notice_complete" not in codes
    assert "adaptive.gst_supplier_reporting" in codes
    assert "adaptive.transaction_timeline" in codes
    supplier = next(row for row in after if row["code"] == "adaptive.gst_supplier_reporting")
    assert "s. 16" in supplier["prompt"] or "GSTR-1" in supplier["prompt"]
    assert "Signal:" in supplier["rationale"]
    assert supplier["statutory_pointer"] and "unverified" in supplier["statutory_pointer"]

    added = owner.post(
        f"{BASE}/{ids['matter']}/interviews/{session_id}/questions",
        json={
            "code": supplier["code"],
            "category": supplier["category"],
            "prompt": supplier["prompt"],
            "rationale": supplier["rationale"],
        },
        headers=headers,
    )
    assert added.status_code == 201
    assert added.json()["origin"] == "adaptive_rule"
    assert supplier["code"] not in [
        row["code"] for row in owner.get(endpoint, headers=headers).json()["suggestions"]
    ]
    assert (
        owner.post(
            f"{BASE}/{ids['matter']}/interviews/{session_id}/questions",
            json={
                "code": supplier["code"],
                "category": supplier["category"],
                "prompt": supplier["prompt"],
            },
            headers=headers,
        ).status_code
        == 409
    )
    # External inference stays closed.
    refused = owner.get(endpoint, params={"provider": "nim_assisted"}, headers=headers)
    assert refused.status_code == 501
    assert "not active" in refused.json()["detail"]
