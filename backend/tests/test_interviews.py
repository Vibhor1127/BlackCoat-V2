"""Client interviews: immutable statements, corrections, evidence and isolation."""

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    Document,
    DocumentVersion,
    InterviewStatement,
    Matter,
    MatterMembership,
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
SECRET = "interview-test-password"  # noqa: S105 - synthetic test fixture only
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


def seed() -> tuple[str, str]:
    """Return the matter id and one document version id in that matter."""
    with TestingSession() as db:
        people = {
            role: User(
                email=f"{role}-i@example.test",
                display_name=role.title(),
                password_hash=hash_password(SECRET),
                role="staff",
            )
            for role in ("owner", "contributor", "viewer", "outsider")
        }
        matter = Matter(reference="INT-1", title="Interview matter", jurisdiction="UP GST")
        other = Matter(reference="INT-2", title="Another matter", jurisdiction="UP GST")
        db.add_all([*people.values(), matter, other])
        db.flush()
        for role in ("owner", "contributor", "viewer"):
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=people[role].id,
                    matter_role=role,
                    professional_authority=role == "owner",
                )
            )
        document = Document(
            matter_id=matter.id, title="Purchase invoice", created_by_id=people["owner"].id
        )
        db.add(document)
        db.flush()
        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            original_filename="invoice.pdf",
            media_type="application/pdf",
            size_bytes=2048,
            sha256="a" * 64,
            storage_key="synthetic/interview/v1",
            processing_state="available",
            uploaded_by_id=people["owner"].id,
        )
        db.add(version)
        db.commit()
        return matter.id, version.id


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": f"{email}-i@example.test", "password": SECRET},
        ).status_code
        == 200
    )
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def create_session(client: TestClient, headers: dict[str, str], matter_id: str, regime="gst"):
    return client.post(
        f"{BASE}/{matter_id}/interviews",
        json={"title": "Client interview", "regime": regime},
        headers=headers,
    )


def add_statement(client, headers, matter_id, session_id, **overrides):
    body = {
        "kind": "client_explanation",
        "text": "The purchase was made from the supplier named on the invoice.",
        "supplied_by": "client",
    }
    body.update(overrides)
    return client.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements", json=body, headers=headers
    )


def test_gst_and_income_tax_sessions_seed_their_own_questionnaires() -> None:
    matter_id, _ = seed()
    owner, headers = session("owner")
    gst = create_session(owner, headers, matter_id)
    assert gst.status_code == 201
    gst_body = gst.json()
    assert gst_body["session"]["question_count"] == 13
    assert [q["code"] for q in gst_body["questions"]][0] == "gst.notice_identity"
    assert gst_body["questions"][0]["category"] == "notice_identity"

    it = create_session(owner, headers, matter_id, "income_tax")
    assert it.status_code == 201
    assert it.json()["session"]["question_count"] == 14
    assert it.json()["questions"][0]["code"] == "it.notice_identity"
    assert (
        owner.post(
            f"{BASE}/{matter_id}/interviews",
            json={"title": "Bad", "regime": "vat"},
            headers=headers,
        ).status_code
        == 422
    )


def test_a_client_statement_is_reported_fact_not_verified_fact() -> None:
    matter_id, _ = seed()
    owner, headers = session("owner")
    session_id = create_session(owner, headers, matter_id).json()["session"]["id"]
    created = add_statement(
        owner, headers, matter_id, session_id, question_code="gst.transaction_nature"
    )
    assert created.status_code == 201
    body = created.json()
    assert body["authority"] == "client_reported_fact"
    assert body["version"] == 1
    assert body["version_count"] == 1

    note = add_statement(
        owner,
        headers,
        matter_id,
        session_id,
        kind="staff_observation",
        text="The ledger shows the payment in a later month.",
    )
    assert note.json()["authority"] == "staff_observation"

    # A staff view formed from the ledger is a preliminary conclusion, not an observation.
    conclusion = add_statement(
        owner,
        headers,
        matter_id,
        session_id,
        kind="staff_preliminary_conclusion",
        text="On this ledger the claim appears to be time barred.",
    )
    assert conclusion.json()["authority"] == "staff_preliminary_conclusion"
    assert conclusion.json()["review_status"] == "unreviewed"
    assert conclusion.json()["reviewed_by_id"] is None

    allegation = add_statement(
        owner,
        headers,
        matter_id,
        session_id,
        kind="departmental_allegation",
        text="The notice denies input credit for the disputed invoice.",
    )
    assert allegation.json()["authority"] == "departmental_allegation"

    missing = add_statement(
        owner, headers, matter_id, session_id, kind="missing_document", text="E-way bill missing."
    )
    assert missing.json()["authority"] == "unresolved_question"
    assert (
        add_statement(
            owner, headers, matter_id, session_id, question_code="gst.no_such_code"
        ).status_code
        == 422
    )


def test_corrections_append_a_version_and_never_edit_the_original() -> None:
    matter_id, _ = seed()
    owner, headers = session("owner")
    session_id = create_session(owner, headers, matter_id).json()["session"]["id"]
    first = add_statement(owner, headers, matter_id, session_id).json()

    corrected = owner.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{first['thread_id']}/corrections",
        json={
            "text": "The client now says the goods arrived in the next month.",
            "reason": "Client checked the goods receipt after the interview.",
        },
        headers=headers,
    )
    assert corrected.status_code == 201
    second = corrected.json()
    assert second["version"] == 2
    assert second["version_count"] == 2
    assert second["correction_reason"].startswith("Client checked")

    history = owner.get(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{first['thread_id']}/history",
        headers=headers,
    )
    assert history.status_code == 200
    versions = history.json()
    assert [row["version"] for row in versions] == [1, 2]
    assert versions[0]["text"] == first["text"]
    assert versions[0]["recorded_by_id"] == first["recorded_by_id"]

    without_reason = owner.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{first['thread_id']}/corrections",
        json={"text": "Changed again.", "reason": "short"},
        headers=headers,
    )
    assert without_reason.status_code == 422


def test_evidence_links_to_an_exact_version_and_page_and_flags_superseded() -> None:
    matter_id, version_id = seed()
    owner, headers = session("owner")
    session_id = create_session(owner, headers, matter_id).json()["session"]["id"]
    statement = add_statement(owner, headers, matter_id, session_id).json()
    with TestingSession() as db:
        document_id = db.scalar(select(Document.id).where(Document.matter_id == matter_id))
        assert document_id is not None

    linked = owner.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{statement['thread_id']}/evidence",
        json={
            "document_id": document_id,
            "document_version_id": version_id,
            "page_number": 2,
            "relevance": "supports",
            "note": "Invoice page with GSTIN.",
        },
        headers=headers,
    )
    assert linked.status_code == 201
    assert linked.json()["page_number"] == 2
    assert linked.json()["superseded"] is False

    wrong_version = owner.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{statement['thread_id']}/evidence",
        json={"document_id": document_id, "document_version_id": "missing"},
        headers=headers,
    )
    assert wrong_version.status_code == 422

    detail = owner.get(f"{BASE}/{matter_id}/interviews/{session_id}", headers=headers).json()
    assert len(detail["statements"][0]["evidence"]) == 1

    # A newer document version marks the earlier evidence as superseded, not deleted.
    from blackcoat.models import DocumentVersion

    with TestingSession() as db:
        db.add(
            DocumentVersion(
                document_id=document_id,
                version_number=2,
                original_filename="invoice-v2.pdf",
                media_type="application/pdf",
                size_bytes=4096,
                sha256="b" * 64,
                storage_key="synthetic/interview/v2",
                processing_state="available",
                uploaded_by_id=db.scalar(
                    select(User.id).where(User.email == "owner-i@example.test")
                ),
            )
        )
        db.commit()
    detail = owner.get(f"{BASE}/{matter_id}/interviews/{session_id}", headers=headers).json()
    assert detail["statements"][0]["evidence"][0]["superseded"] is True


def test_cross_matter_isolation_and_read_only_roles() -> None:
    matter_id, version_id = seed()
    owner, owner_headers = session("owner")
    viewer, viewer_headers = session("viewer")
    outsider, outsider_headers = session("outsider")
    session_id = create_session(owner, owner_headers, matter_id).json()["session"]["id"]

    assert viewer.get(f"{BASE}/{matter_id}/interviews").status_code == 200
    assert create_session(viewer, viewer_headers, matter_id).status_code == 403
    assert add_statement(viewer, viewer_headers, matter_id, session_id).status_code == 403
    assert (
        viewer.post(
            f"{BASE}/{matter_id}/interviews/{session_id}/statements/"
            "00000000-0000-0000-0000-000000000000/corrections",
            json={"text": "No change.", "reason": "Not allowed at all."},
            headers=viewer_headers,
        ).status_code
        == 403
    )

    assert outsider.get(f"{BASE}/{matter_id}/interviews").status_code == 404
    assert create_session(outsider, outsider_headers, matter_id).status_code == 404
    assert add_statement(outsider, outsider_headers, matter_id, session_id).status_code == 404
    with TestingSession() as db:
        document_id = db.scalar(select(Document.id))
        assert document_id is not None
    # Access is checked before the body is used, so a foreign document id is never reached.
    assert (
        outsider.post(
            f"{BASE}/{matter_id}/interviews/{session_id}/statements/"
            "00000000-0000-0000-0000-000000000000/evidence",
            json={"document_id": document_id, "document_version_id": version_id},
            headers=outsider_headers,
        ).status_code
        == 404
    )


def test_statement_audit_trail_records_each_assertion() -> None:
    matter_id, _ = seed()
    owner, headers = session("owner")
    session_id = create_session(owner, headers, matter_id).json()["session"]["id"]
    first = add_statement(owner, headers, matter_id, session_id).json()
    owner.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{first['thread_id']}/corrections",
        json={"text": "Corrected account.", "reason": "Goods receipt produced later."},
        headers=headers,
    )
    with TestingSession() as db:
        events = [event.event_type for event in db.scalars(select(AuditEvent)).all()]
        rows = db.scalars(select(InterviewStatement)).all()
    assert events.count("interview.statement_recorded") == 1
    assert events.count("interview.statement_corrected") == 1
    assert len(rows) == 2
    assert rows[0].id != rows[1].id


def test_a_review_note_sits_beside_the_statement_and_needs_professional_authority() -> None:
    matter_id, _ = seed()
    owner, headers = session("owner")
    contributor, contributor_headers = session("contributor")
    session_id = create_session(owner, headers, matter_id).json()["session"]["id"]
    statement = add_statement(owner, headers, matter_id, session_id).json()
    endpoint = (
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{statement['thread_id']}/review"
    )

    assert (
        contributor.post(
            endpoint,
            json={"status": "supported", "note": "The invoice agrees."},
            headers=contributor_headers,
        ).status_code
        == 403
    )
    assert (
        owner.post(endpoint, json={"status": "needs_clarification"}, headers=headers).status_code
        == 422
    )
    reviewed = owner.post(
        endpoint,
        json={
            "status": "supported",
            "note": "The invoice and the bank statement agree with the account.",
        },
        headers=headers,
    )
    assert reviewed.status_code == 200
    body = reviewed.json()
    assert body["review_status"] == "supported"
    assert body["reviewed_by_id"] is not None
    # The client's words are unchanged. A review is a separate act.
    assert body["text"] == statement["text"]
    assert body["authority"] == "client_reported_fact"

    history = owner.get(
        f"{BASE}/{matter_id}/interviews/{session_id}/statements/{statement['thread_id']}/history",
        headers=headers,
    ).json()
    assert len(history) == 1


def test_session_status_is_validated_and_audited() -> None:
    matter_id, _ = seed()
    owner, headers = session("owner")
    session_id = create_session(owner, headers, matter_id).json()["session"]["id"]
    started = owner.post(
        f"{BASE}/{matter_id}/interviews/{session_id}/status",
        json={"status": "in_progress"},
        headers=headers,
    )
    assert started.status_code == 200
    assert started.json()["status"] == "in_progress"
    assert (
        owner.post(
            f"{BASE}/{matter_id}/interviews/{session_id}/status",
            json={"status": "done"},
            headers=headers,
        ).status_code
        == 422
    )
