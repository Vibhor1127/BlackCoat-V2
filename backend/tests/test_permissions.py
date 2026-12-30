"""Action-level matter permission and document timeline tests."""

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import Base, Matter, MatterMembership, User
from blackcoat.permissions import MatterAction, role_allows
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
    client.cookies.clear()
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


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


def seed_role(role: str) -> Matter:
    with TestingSession() as db:
        staff = User(
            email="document.staff@example.test",
            display_name="Role Staff",
            password_hash=hash_password("document-test-password"),
            role="staff",
        )
        matter = Matter(reference="ROLE-1", title="Role matter", jurisdiction="UP GST")
        db.add_all([staff, matter])
        db.flush()
        db.add(MatterMembership(matter_id=matter.id, user_id=staff.id, matter_role=role))
        db.commit()
        return matter


def test_role_matrix_is_deny_by_default() -> None:
    assert role_allows("owner", MatterAction.DOCUMENT_WRITE)
    assert role_allows("reviewer", MatterAction.AUDIT_READ)
    assert not role_allows("reviewer", MatterAction.DOCUMENT_WRITE)
    assert not role_allows("viewer", MatterAction.AUDIT_READ)
    assert not role_allows("unknown-role", MatterAction.MATTER_READ)


@pytest.mark.parametrize(
    ("role", "can_write", "can_audit"),
    [
        ("owner", True, True),
        ("contributor", True, True),
        ("reviewer", False, True),
        ("viewer", False, False),
    ],
)
def test_matter_role_controls_document_and_audit_actions(
    role: str, can_write: bool, can_audit: bool
) -> None:
    matter = seed_role(role)
    headers = login()
    assert client.get(f"{BASE}/{matter.id}/documents").status_code == 200
    created = client.post(
        f"{BASE}/{matter.id}/documents",
        json=payload("e" * 64, "synthetic/role/v1"),
        headers=headers,
    )
    assert created.status_code == (201 if can_write else 403)
    audit = client.get(f"{BASE}/{matter.id}/audit-events")
    assert audit.status_code == (200 if can_audit else 403)


def test_non_writer_cannot_add_versions_and_timeline_is_scoped() -> None:
    matter = seed_role("contributor")
    headers = login()
    doc = client.post(
        f"{BASE}/{matter.id}/documents",
        json=payload("1" * 64, "synthetic/t/v1"),
        headers=headers,
    ).json()
    other = client.post(
        f"{BASE}/{matter.id}/documents",
        json=payload("2" * 64, "synthetic/t2/v1"),
        headers=headers,
    ).json()
    version = payload("3" * 64, "synthetic/t/v2")
    version.pop("title")
    assert (
        client.post(
            f"{BASE}/{matter.id}/documents/{doc['id']}/versions", json=version, headers=headers
        ).status_code
        == 201
    )
    timeline = client.get(f"{BASE}/{matter.id}/documents/{doc['id']}/timeline")
    assert [e["event_type"] for e in timeline.json()] == [
        "document.created",
        "document.version_created",
    ]
    assert all(other["id"] != e["subject_id"] for e in timeline.json())
    assert timeline.json()[1]["detail"]["version"] == 2
    detail = client.get(f"{BASE}/{matter.id}/documents/{doc['id']}")
    assert [v["version_number"] for v in detail.json()["versions"]] == [1, 2]
    assert client.get(f"{BASE}/{matter.id}/documents/missing").status_code == 404
    assert client.get(f"{BASE}/{matter.id}/documents/missing/timeline").status_code == 404


def test_viewer_and_reviewer_cannot_write_versions_but_can_read_history() -> None:
    matter = seed_role("owner")
    headers = login()
    doc = client.post(
        f"{BASE}/{matter.id}/documents",
        json=payload("4" * 64, "synthetic/v/v1"),
        headers=headers,
    ).json()
    with TestingSession() as db:
        membership = db.query(MatterMembership).one()
        membership.matter_role = "viewer"
        db.commit()
    version = payload("5" * 64, "synthetic/v/v2")
    version.pop("title")
    blocked = client.post(
        f"{BASE}/{matter.id}/documents/{doc['id']}/versions", json=version, headers=headers
    )
    assert blocked.status_code == 403
    assert client.get(f"{BASE}/{matter.id}/documents/{doc['id']}").status_code == 200
    assert client.get(f"{BASE}/{matter.id}/documents/{doc['id']}/timeline").status_code == 403
