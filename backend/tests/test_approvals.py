"""Exact-version approval tests: separation of duty, staleness and audit trail."""

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    DocumentVersion,
    Matter,
    MatterMembership,
    User,
)
from blackcoat.permissions import MatterAction, role_allows
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(environment="test")
SIGN_IN_SECRET = "approval-test-password"  # noqa: S105 - synthetic test fixture only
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


def seed() -> str:
    with TestingSession() as db:
        people = {
            "owner": User(
                email="owner@example.test",
                display_name="Owner",
                password_hash=hash_password(SIGN_IN_SECRET),
                role="staff",
            ),
            "contributor": User(
                email="contributor@example.test",
                display_name="Contributor",
                password_hash=hash_password(SIGN_IN_SECRET),
                role="staff",
            ),
            "reviewer": User(
                email="reviewer@example.test",
                display_name="Reviewer",
                password_hash=hash_password(SIGN_IN_SECRET),
                role="staff",
            ),
            "viewer": User(
                email="viewer@example.test",
                display_name="Viewer",
                password_hash=hash_password(SIGN_IN_SECRET),
                role="staff",
            ),
        }
        matter = Matter(reference="APR-1", title="Approval matter", jurisdiction="UP GST")
        db.add_all([*people.values(), matter])
        db.flush()
        for role, person in people.items():
            db.add(MatterMembership(matter_id=matter.id, user_id=person.id, matter_role=role))
        db.commit()
        return matter.id


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": SIGN_IN_SECRET})
    assert response.status_code == 200
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def mark_available(version_id: str) -> None:
    """Simulate a completed worker for approvals that are not about processing."""
    with TestingSession() as db:
        version = db.get(DocumentVersion, version_id)
        assert version is not None
        version.processing_state = "available"
        db.commit()


def create_document(client: TestClient, headers: dict[str, str], matter_id: str) -> dict:
    payload = {
        "title": "Synthetic order",
        "original_filename": "order.pdf",
        "media_type": "application/pdf",
        "size_bytes": 1024,
        "sha256": "a" * 64,
        "storage_key": "synthetic/approval/v1",
    }
    response = client.post(f"{BASE}/{matter_id}/documents", json=payload, headers=headers)
    assert response.status_code == 201
    body = response.json()
    mark_available(body["versions"][0]["id"])
    return body


def add_version(client: TestClient, headers: dict[str, str], matter_id: str, doc_id: str):
    payload = {
        "original_filename": "order-revised.pdf",
        "media_type": "application/pdf",
        "size_bytes": 2048,
        "sha256": "b" * 64,
        "storage_key": "synthetic/approval/v2",
    }
    response = client.post(
        f"{BASE}/{matter_id}/documents/{doc_id}/versions", json=payload, headers=headers
    )
    if response.status_code == 201:
        mark_available(response.json()["id"])
    return response


def test_reviewer_approval_is_exact_version_and_audited() -> None:
    matter_id = seed()
    owner, owner_headers = session("owner@example.test")
    reviewer, reviewer_headers = session("reviewer@example.test")
    document = create_document(owner, owner_headers, matter_id)
    version = document["versions"][0]

    approved = reviewer.post(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/approvals",
        json={"decision": "approved", "note": "Checked against source record."},
        headers=reviewer_headers,
    )
    assert approved.status_code == 201
    body = approved.json()
    assert body["decision"] == "approved"
    assert body["version_number"] == 1
    assert body["superseded"] is False

    detail = owner.get(f"{BASE}/{matter_id}/documents/{document['id']}").json()
    assert detail["approval_state"] == "approved"
    assert detail["versions"][0]["approvals"][0]["approver_user_id"] == body["approver_user_id"]

    timeline = reviewer.get(f"{BASE}/{matter_id}/documents/{document['id']}/timeline").json()
    assert "document.version_approved" in [event["event_type"] for event in timeline]


def test_new_version_supersedes_earlier_approval() -> None:
    matter_id = seed()
    owner, owner_headers = session("owner@example.test")
    reviewer, reviewer_headers = session("reviewer@example.test")
    document = create_document(owner, owner_headers, matter_id)
    first = document["versions"][0]
    assert (
        reviewer.post(
            f"{BASE}/{matter_id}/documents/{document['id']}/versions/{first['id']}/approvals",
            json={"decision": "approved"},
            headers=reviewer_headers,
        ).status_code
        == 201
    )

    second = add_version(owner, owner_headers, matter_id, document["id"])
    assert second.status_code == 201

    detail = owner.get(f"{BASE}/{matter_id}/documents/{document['id']}").json()
    assert detail["approval_state"] == "unreviewed"
    assert detail["versions"][0]["approvals"][0]["superseded"] is True

    stale = reviewer.post(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{first['id']}/approvals",
        json={"decision": "approved"},
        headers=reviewer_headers,
    )
    assert stale.status_code == 409

    fresh = reviewer.post(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{second.json()['id']}/approvals",
        json={"decision": "rejected", "note": "Missing annexure."},
        headers=reviewer_headers,
    )
    assert fresh.status_code == 201
    assert fresh.json()["superseded"] is False
    assert (
        owner.get(f"{BASE}/{matter_id}/documents/{document['id']}").json()["approval_state"]
        == "rejected"
    )


def test_contributor_owner_and_viewer_cannot_approve() -> None:
    matter_id = seed()
    owner, owner_headers = session("owner@example.test")
    contributor, contributor_headers = session("contributor@example.test")
    viewer, viewer_headers = session("viewer@example.test")
    document = create_document(owner, owner_headers, matter_id)
    version = document["versions"][0]
    endpoint = f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/approvals"

    assert (
        contributor.post(
            endpoint, json={"decision": "approved"}, headers=contributor_headers
        ).status_code
        == 403
    )
    assert (
        viewer.post(endpoint, json={"decision": "approved"}, headers=viewer_headers).status_code
        == 403
    )
    # The owner uploaded this version, so self-approval is refused.
    assert (
        owner.post(endpoint, json={"decision": "approved"}, headers=owner_headers).status_code
        == 403
    )


def test_approval_requires_csrf_matter_access_and_blocks_duplicates() -> None:
    matter_id = seed()
    owner, owner_headers = session("owner@example.test")
    reviewer, reviewer_headers = session("reviewer@example.test")
    document = create_document(owner, owner_headers, matter_id)
    version = document["versions"][0]
    endpoint = f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/approvals"

    assert reviewer.post(endpoint, json={"decision": "approved"}).status_code == 403
    assert (
        TestClient(app)
        .post(endpoint, json={"decision": "approved"}, headers=reviewer_headers)
        .status_code
        == 401
    )
    assert (
        reviewer.post(endpoint, json={"decision": "approved"}, headers=reviewer_headers).status_code
        == 201
    )
    assert (
        reviewer.post(endpoint, json={"decision": "rejected"}, headers=reviewer_headers).status_code
        == 409
    )
    assert (
        reviewer.post(endpoint, json={"decision": "maybe"}, headers=reviewer_headers).status_code
        == 422
    )

    approvals = owner.get(f"{BASE}/{matter_id}/documents/{document['id']}/approvals")
    assert approvals.status_code == 200
    assert len(approvals.json()) == 1

    with TestingSession() as db:
        stored = db.scalars(select(AuditEvent).order_by(AuditEvent.occurred_at)).all()
    assert [event.event_type for event in stored] == [
        "document.created",
        "document.version_approved",
    ]


def test_quarantined_version_cannot_be_approved() -> None:
    matter_id = seed()
    owner, owner_headers = session("owner@example.test")
    reviewer, reviewer_headers = session("reviewer@example.test")
    document = create_document(owner, owner_headers, matter_id)
    version_id = document["versions"][0]["id"]
    with TestingSession() as db:
        version = db.get(DocumentVersion, version_id)
        assert version is not None
        version.processing_state = "quarantined"
        db.commit()

    response = reviewer.post(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version_id}/approvals",
        json={"decision": "approved"},
        headers=reviewer_headers,
    )
    assert response.status_code == 409


def test_non_member_cannot_read_or_record_approvals() -> None:
    matter_id = seed()
    owner, owner_headers = session("owner@example.test")
    document = create_document(owner, owner_headers, matter_id)
    with TestingSession() as db:
        outsider = User(
            email="outsider@example.test",
            display_name="Outsider",
            password_hash=hash_password(SIGN_IN_SECRET),
            role="staff",
        )
        db.add(outsider)
        db.commit()
    outsider_client, outsider_headers = session("outsider@example.test")
    version = document["versions"][0]
    assert (
        outsider_client.get(f"{BASE}/{matter_id}/documents/{document['id']}/approvals").status_code
        == 404
    )
    assert (
        outsider_client.post(
            f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/approvals",
            json={"decision": "approved"},
            headers=outsider_headers,
        ).status_code
        == 404
    )


def test_approval_separation_of_duty_is_deny_by_default() -> None:
    assert role_allows("reviewer", MatterAction.DOCUMENT_APPROVE)
    assert role_allows("owner", MatterAction.DOCUMENT_APPROVE)
    assert not role_allows("contributor", MatterAction.DOCUMENT_APPROVE)
    assert not role_allows("viewer", MatterAction.DOCUMENT_APPROVE)
    assert not role_allows("unknown-role", MatterAction.DOCUMENT_APPROVE)
