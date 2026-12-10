from collections.abc import Generator

import pytest
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import Base, Matter, MatterMembership, User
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


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    """Give every test a fresh in-memory schema and its own get_db override."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    client.cookies.clear()
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)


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


def login(email: str, password: str) -> None:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200


def test_login_me_logout_cycle() -> None:
    seed()
    login("staff@example.test", "staff-test-password")
    assert client.get("/api/v1/auth/me").json()["role"] == "staff"
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_invalid_credentials_are_generic() -> None:
    seed()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "staff@example.test", "password": "incorrect-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


def test_unauthenticated_matter_access_is_rejected() -> None:
    _, _, assigned, _ = seed()
    response = client.get(f"/api/v1/matters/{assigned.id}")
    assert response.status_code == 401


def test_staff_can_read_assigned_matter_but_not_unrelated_matter() -> None:
    _, _, assigned, unrelated = seed()
    login("staff@example.test", "staff-test-password")
    assert client.get(f"/api/v1/matters/{assigned.id}").status_code == 200
    hidden = client.get(f"/api/v1/matters/{unrelated.id}")
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Matter not found"


def test_admin_can_read_any_matter() -> None:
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
    login("admin@example.test", "admin-test-password")
    assert client.get(f"/api/v1/matters/{unrelated.id}").status_code == 200


def test_unknown_matter_returns_not_found() -> None:
    seed()
    login("staff@example.test", "staff-test-password")
    response = client.get("/api/v1/matters/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
