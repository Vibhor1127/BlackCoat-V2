from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import Base, Matter, MatterMembership, User, UserSession
from blackcoat.security import hash_password, token_digest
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
TEST_SETTINGS = Settings(
    environment="test",
    session_ttl_minutes=120,
    session_idle_minutes=30,
    login_failure_limit=3,
    login_lock_minutes=15,
)


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
    client.cookies.clear()
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_settings, None)


def seed() -> tuple[User, User, Matter, Matter]:
    with TestingSession() as db:
        staff = User(
            email="staff@example.test",
            display_name="Test Staff",
            password_hash=hash_password("staff-test-password"),
            role="staff",
        )
        other = User(
            email="other@example.test",
            display_name="Other Staff",
            password_hash=hash_password("other-test-password"),
            role="staff",
        )
        assigned = Matter(reference="GST-TEST-1", title="Assigned", jurisdiction="UP GST")
        unrelated = Matter(reference="GST-TEST-2", title="Unrelated", jurisdiction="UP GST")
        db.add_all([staff, other, assigned, unrelated])
        db.flush()
        db.add(MatterMembership(matter_id=assigned.id, user_id=staff.id, matter_role="contributor"))
        db.commit()
        return staff, other, assigned, unrelated


def login(email: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def csrf_header() -> dict[str, str]:
    token = client.cookies.get(TEST_SETTINGS.csrf_cookie_name)
    assert token is not None
    return {"X-CSRF-Token": token}


def test_login_me_logout_cycle() -> None:
    seed()
    response = login("staff@example.test", "staff-test-password")
    assert response.status_code == 200
    assert client.cookies.get(TEST_SETTINGS.session_cookie_name)
    assert client.cookies.get(TEST_SETTINGS.csrf_cookie_name)
    assert client.get("/api/v1/auth/me").json()["role"] == "staff"
    assert client.post("/api/v1/auth/logout", headers=csrf_header()).status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_rejects_missing_or_mismatched_csrf() -> None:
    seed()
    assert login("staff@example.test", "staff-test-password").status_code == 200
    assert client.post("/api/v1/auth/logout").status_code == 403
    assert (
        client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "wrong-token"}).status_code
        == 403
    )
    assert client.get("/api/v1/auth/me").status_code == 200


def test_invalid_credentials_are_generic_and_eventually_lock_account() -> None:
    seed()
    for _ in range(TEST_SETTINGS.login_failure_limit):
        response = login("staff@example.test", "incorrect-password")
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid credentials"
    assert login("staff@example.test", "staff-test-password").status_code == 401
    with TestingSession() as db:
        user = db.scalar(select(User).where(User.email == "staff@example.test"))
        assert user is not None and user.locked_until is not None


def test_successful_login_resets_previous_failures() -> None:
    seed()
    assert login("staff@example.test", "incorrect-password").status_code == 401
    assert login("staff@example.test", "staff-test-password").status_code == 200
    with TestingSession() as db:
        user = db.scalar(select(User).where(User.email == "staff@example.test"))
        assert user is not None
        assert user.failed_login_attempts == 0
        assert user.locked_until is None


def test_expired_or_idle_session_is_rejected() -> None:
    staff, _, _, _ = seed()
    idle_session_token = token_digest(staff.id)
    with TestingSession() as db:
        db.add(
            UserSession(
                user_id=staff.id,
                token_hash=token_digest(idle_session_token),
                csrf_token_hash=token_digest(staff.email),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                idle_expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        db.commit()
    client.cookies.set(TEST_SETTINGS.session_cookie_name, idle_session_token)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_unauthenticated_matter_access_is_rejected() -> None:
    _, _, assigned, _ = seed()
    assert client.get(f"/api/v1/matters/{assigned.id}").status_code == 401


def test_staff_lists_and_reads_only_assigned_matters() -> None:
    _, _, assigned, unrelated = seed()
    assert login("staff@example.test", "staff-test-password").status_code == 200
    listing = client.get("/api/v1/matters")
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == [assigned.id]
    assert client.get(f"/api/v1/matters/{assigned.id}").status_code == 200
    hidden = client.get(f"/api/v1/matters/{unrelated.id}")
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Matter not found"


def test_admin_lists_and_reads_all_matters() -> None:
    _, _, _, unrelated = seed()
    with TestingSession() as db:
        db.add(
            User(
                email="admin@example.test",
                display_name="Test Admin",
                password_hash=hash_password("admin-test-password"),
                role="admin",
            )
        )
        db.commit()
    assert login("admin@example.test", "admin-test-password").status_code == 200
    listing = client.get("/api/v1/matters")
    assert listing.status_code == 200
    assert len(listing.json()) == 2
    assert client.get(f"/api/v1/matters/{unrelated.id}").status_code == 200


def test_unknown_matter_returns_not_found() -> None:
    seed()
    assert login("staff@example.test", "staff-test-password").status_code == 200
    response = client.get("/api/v1/matters/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
