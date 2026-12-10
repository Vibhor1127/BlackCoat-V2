from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import Base, Matter, MatterMembership, User
from blackcoat.security import hash_password

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
Base.metadata.create_all(engine)


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


app.dependency_overrides[get_db] = override_db
client = TestClient(app)


def reset_data() -> None:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


def seed() -> tuple[User, User, Matter, Matter]:
    reset_data()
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


def test_staff_can_read_assigned_matter_but_not_unrelated_matter() -> None:
    _, _, assigned, unrelated = seed()
    login("staff@example.test", "staff-test-password")
    assert client.get(f"/api/v1/matters/{assigned.id}").status_code == 200
    hidden = client.get(f"/api/v1/matters/{unrelated.id}")
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Matter not found"
