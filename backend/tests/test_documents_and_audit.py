"""Document-version and audit-ledger authorization tests."""

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import AuditEvent, Base, Matter, MatterMembership, User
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
client = TestClient(app)
SETTINGS = Settings(environment="test")


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    client.cookies.clear()
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> tuple[Matter, Matter]:
    with TestingSession() as db:
        staff = User(
            email="document.staff@example.test",
            display_name="Document Staff",
            password_hash=hash_password("document-test-password"),
            role="staff",
        )
        assigned = Matter(reference="DOC-1", title="Assigned", jurisdiction="UP GST")
        unrelated = Matter(reference="DOC-2", title="Unrelated", jurisdiction="UP GST")
        db.add_all([staff, assigned, unrelated])
        db.flush()
        db.add(MatterMembership(matter_id=assigned.id, user_id=staff.id, matter_role="contributor"))
        db.commit()
        return assigned, unrelated


def login() -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "document.staff@example.test", "password": "document-test-password"},
    )
    assert response.status_code == 200
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return {"X-CSRF-Token": csrf}


def payload(digest: str, key: str) -> dict[str, str | int]:
    return {
        "title": "Synthetic notice",
        "original_filename": "notice.pdf",
        "media_type": "application/pdf",
        "size_bytes": 2048,
        "sha256": digest,
        "storage_key": key,
    }


def test_document_versions_are_immutable_and_audited() -> None:
    assigned, _ = seed()
    headers = login()
    created = client.post(
        f"/api/v1/matters/{assigned.id}/documents",
        json=payload("a" * 64, "synthetic/matter/document/v1"),
        headers=headers,
    )
    assert created.status_code == 201
    document = created.json()
    assert document["versions"][0]["version_number"] == 1
    assert document["versions"][0]["processing_state"] == "pending"

    version_payload = payload("b" * 64, "synthetic/matter/document/v2")
    version_payload.pop("title")
    second = client.post(
        f"/api/v1/matters/{assigned.id}/documents/{document['id']}/versions",
        json=version_payload,
        headers=headers,
    )
    assert second.status_code == 201
    assert second.json()["version_number"] == 2

    duplicate = client.post(
        f"/api/v1/matters/{assigned.id}/documents/{document['id']}/versions",
        json=version_payload,
        headers=headers,
    )
    assert duplicate.status_code == 409

    events = client.get(f"/api/v1/matters/{assigned.id}/audit-events")
    assert [event["event_type"] for event in events.json()] == [
        "document.created",
        "document.version_created",
    ]
    with TestingSession() as db:
        stored = db.scalars(select(AuditEvent).order_by(AuditEvent.occurred_at)).all()
        assert len(stored) == 2
        assert '"sha256":"' in stored[0].detail_json


def test_document_actions_require_auth_csrf_and_matter_access() -> None:
    assigned, unrelated = seed()
    endpoint = f"/api/v1/matters/{assigned.id}/documents"
    assert client.get(endpoint).status_code == 401
    headers = login()
    assert client.post(endpoint, json=payload("c" * 64, "synthetic/no-csrf")).status_code == 403
    hidden = client.post(
        f"/api/v1/matters/{unrelated.id}/documents",
        json=payload("d" * 64, "synthetic/unrelated"),
        headers=headers,
    )
    assert hidden.status_code == 404
    assert client.get(f"/api/v1/matters/{unrelated.id}/audit-events").status_code == 404


def test_document_validation_rejects_bad_hash_and_empty_files() -> None:
    assigned, _ = seed()
    headers = login()
    bad_hash = payload("not-a-sha", "synthetic/bad-hash")
    assert (
        client.post(
            f"/api/v1/matters/{assigned.id}/documents", json=bad_hash, headers=headers
        ).status_code
        == 422
    )
    empty = payload("e" * 64, "synthetic/empty")
    empty["size_bytes"] = 0
    assert (
        client.post(
            f"/api/v1/matters/{assigned.id}/documents", json=empty, headers=headers
        ).status_code
        == 422
    )
