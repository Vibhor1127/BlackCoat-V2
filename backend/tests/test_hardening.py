"""Backend tests for MFA, session revocation, retention, audit chain and roles."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.hardening import totp_code
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    Document,
    DocumentVersion,
    Matter,
    MatterMembership,
    User,
    UserSession,
)
from blackcoat.security import hash_password
from blackcoat.storage import LocalStorage, get_storage
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SECRET = "hardening-test-password"  # noqa: S105 - synthetic test fixture only
API = "/api/v1"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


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
                email=f"{role}@hardening.test",
                display_name=role.title(),
                password_hash=hash_password(SECRET),
                role=role,
            )
            for role in ("admin", "staff", "viewer", "reviewer")
        }
        matter = Matter(
            reference="HARD-1", title="Hardening synthetic matter", jurisdiction="India"
        )
        db.add_all([*people.values(), matter])
        db.flush()
        for role, matter_role, authority in (
            ("admin", "owner", True),
            ("staff", "contributor", False),
            ("reviewer", "reviewer", False),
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
        db.commit()
        return {
            "matter": matter.id,
            "admin": people["admin"].id,
            "staff": people["staff"].id,
            "reviewer": people["reviewer"].id,
            "viewer": people["viewer"].id,
        }


def login(email: str, mfa_code: str | None = None) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    payload: dict[str, object] = {"email": email, "password": SECRET}
    if mfa_code is not None:
        payload["mfa_code"] = mfa_code
    response = client.post(f"{API}/auth/login", json=payload)
    assert response.status_code == 200, response.text
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def test_audit_integrity_detects_tampering_and_states_limits() -> None:
    ids = seed()
    admin, admin_headers = login("admin@hardening.test")
    staff, staff_headers = login("staff@hardening.test")

    forbidden = staff.get(f"{API}/audit/integrity", headers=staff_headers)
    assert forbidden.status_code == 403

    created = admin.put(
        f"{API}/matters/{ids['matter']}/retention",
        json={"retention_days": 365, "note": "Synthetic retention policy."},
        headers=admin_headers,
    )
    assert created.status_code == 200, created.text
    integrity = admin.get(f"{API}/audit/integrity", headers=admin_headers)
    assert integrity.status_code == 200, integrity.text
    body = integrity.json()
    assert body["valid"] is True
    assert body["checked_events"] >= 1
    assert body["integrity_model"] == "database_hash_chain_only"
    assert any("privileged database administrator" in item for item in body["limitations"])

    with TestingSession() as db:
        row = db.scalar(
            select(AuditEvent).where(AuditEvent.entry_hash.is_not(None)).order_by(AuditEvent.id)
        )
        assert row is not None
        row.detail_json = '{"tampered":true}'
        db.commit()
        tampered_id = row.id

    broken = admin.get(f"{API}/audit/integrity", headers=admin_headers).json()
    assert broken["valid"] is False
    assert broken["broken_event_id"] == tampered_id
    assert broken["limitations"]


def test_mfa_setup_requires_csrf_and_enforces_login_and_disable() -> None:
    seed()
    admin, admin_headers = login("admin@hardening.test")
    missing_csrf = admin.post(f"{API}/auth/mfa/setup")
    assert missing_csrf.status_code == 403

    setup = admin.post(f"{API}/auth/mfa/setup", headers=admin_headers)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    code = totp_code(secret)
    with TestingSession() as db:
        user = db.scalar(select(User).where(User.email == "admin@hardening.test"))
        assert user is not None
        assert user.mfa_enabled is False
        assert user.mfa_secret_encrypted and secret not in user.mfa_secret_encrypted

    wrong = "000000" if code != "000000" else "111111"
    rejected = admin.post(f"{API}/auth/mfa/confirm", json={"code": wrong}, headers=admin_headers)
    assert rejected.status_code == 422
    confirmed = admin.post(f"{API}/auth/mfa/confirm", json={"code": code}, headers=admin_headers)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["mfa_enabled"] is True

    client = TestClient(app)
    without_code = client.post(
        f"{API}/auth/login", json={"email": "admin@hardening.test", "password": SECRET}
    )
    assert without_code.status_code == 401
    with_code = client.post(
        f"{API}/auth/login",
        json={"email": "admin@hardening.test", "password": SECRET, "mfa_code": totp_code(secret)},
    )
    assert with_code.status_code == 200, with_code.text

    disable = admin.post(
        f"{API}/auth/mfa/disable",
        json={"password": SECRET, "code": totp_code(secret)},
        headers=admin_headers,
    )
    assert disable.status_code == 409

    staff, staff_headers = login("staff@hardening.test")
    staff_setup = staff.post(f"{API}/auth/mfa/setup", headers=staff_headers)
    assert staff_setup.status_code == 200, staff_setup.text
    staff_secret = staff_setup.json()["secret"]
    staff_confirm = staff.post(
        f"{API}/auth/mfa/confirm",
        json={"code": totp_code(staff_secret)},
        headers=staff_headers,
    )
    assert staff_confirm.status_code == 200, staff_confirm.text
    staff_disable = staff.post(
        f"{API}/auth/mfa/disable",
        json={"password": SECRET, "code": totp_code(staff_secret)},
        headers=staff_headers,
    )
    assert staff_disable.status_code == 200, staff_disable.text
    assert staff_disable.json()["mfa_enabled"] is False


def test_revoke_others_keeps_current_session_and_revokes_other_sessions() -> None:
    ids = seed()
    first, first_headers = login("admin@hardening.test")
    second, _second_headers = login("admin@hardening.test")
    assert first.get(f"{API}/auth/me").status_code == 200
    assert second.get(f"{API}/auth/me").status_code == 200

    revoked = first.post(f"{API}/auth/sessions/revoke-others", headers=first_headers)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked_sessions"] >= 1
    assert first.get(f"{API}/auth/me").status_code == 200
    assert second.get(f"{API}/auth/me").status_code == 401

    with TestingSession() as db:
        active = db.scalars(
            select(UserSession).where(
                UserSession.user_id == ids["admin"], UserSession.revoked_at.is_(None)
            )
        ).all()
        assert len(active) == 1
        event = db.scalar(
            select(AuditEvent).where(AuditEvent.event_type == "auth.other_sessions_revoked")
        )
        assert event is not None


def test_retention_requires_admin_confirmation_and_purges_only_due_documents() -> None:
    ids = seed()
    admin, admin_headers = login("admin@hardening.test")
    staff, staff_headers = login("staff@hardening.test")

    denied = staff.put(
        f"{API}/matters/{ids['matter']}/retention",
        json={"retention_days": 30},
        headers=staff_headers,
    )
    assert denied.status_code == 403
    configured = admin.put(
        f"{API}/matters/{ids['matter']}/retention",
        json={"retention_days": 1, "note": "Short synthetic retention."},
        headers=admin_headers,
    )
    assert configured.status_code == 200, configured.text

    old = datetime.now(UTC) - timedelta(days=5)
    fresh = datetime.now(UTC)
    with TestingSession() as db:
        old_document = Document(
            matter_id=ids["matter"],
            title="Old synthetic record",
            created_by_id=ids["staff"],
            created_at=old,
        )
        fresh_document = Document(
            matter_id=ids["matter"],
            title="Fresh synthetic record",
            created_by_id=ids["staff"],
            created_at=fresh,
        )
        db.add_all([old_document, fresh_document])
        db.flush()
        for document, when in ((old_document, old), (fresh_document, fresh)):
            db.add(
                DocumentVersion(
                    document_id=document.id,
                    version_number=1,
                    original_filename="synthetic.pdf",
                    media_type="application/pdf",
                    size_bytes=10,
                    sha256="a" * 64,
                    storage_key=f"synthetic/{document.id}",
                    processing_state="available",
                    uploaded_by_id=ids["staff"],
                    created_at=when,
                )
            )
        db.commit()
        old_id, fresh_id = old_document.id, fresh_document.id

    due = admin.get(f"{API}/matters/{ids['matter']}/retention", headers=admin_headers).json()
    assert old_id in due["documents_due_for_disposition"]
    assert fresh_id not in due["documents_due_for_disposition"]

    denied_purge = staff.post(
        f"{API}/matters/{ids['matter']}/retention/purge",
        json={"confirm": "PURGE RETAINED DOCUMENTS"},
        headers=staff_headers,
    )
    assert denied_purge.status_code == 403
    wrong_confirm = admin.post(
        f"{API}/matters/{ids['matter']}/retention/purge",
        json={"confirm": "purge"},
        headers=admin_headers,
    )
    assert wrong_confirm.status_code == 422
    purged = admin.post(
        f"{API}/matters/{ids['matter']}/retention/purge",
        json={"confirm": "PURGE RETAINED DOCUMENTS"},
        headers=admin_headers,
    )
    assert purged.status_code == 200, purged.text
    assert purged.json()["removed_documents"] == 1
    with TestingSession() as db:
        assert db.get(Document, old_id) is None
        assert db.get(Document, fresh_id) is not None


def test_viewer_and_contributor_cannot_execute_advocate_only_actions() -> None:
    ids = seed()
    staff, staff_headers = login("staff@hardening.test")
    viewer, viewer_headers = login("viewer@hardening.test")
    reviewer, reviewer_headers = login("reviewer@hardening.test")
    fake_sha = "0" * 64

    assert (
        viewer.post(
            f"{API}/matters/{ids['matter']}/workflow/transition",
            json={"to_stage": "notice_received"},
            headers=viewer_headers,
        ).status_code
        == 403
    )
    assert (
        staff.post(
            f"{API}/matters/{ids['matter']}/workflow/approvals",
            json={"decision": "approved", "note": "Contributor cannot approve."},
            headers=staff_headers,
        ).status_code
        == 403
    )
    assert (
        staff.post(
            f"{API}/matters/{ids['matter']}/investigation-report/reviews",
            json={
                "expected_report_sha256": fake_sha,
                "kind": "advocate_point_review",
                "section_key": "9_statutory_provisions",
                "decision": "approved_point",
                "note": "Contributor cannot approve a report point.",
            },
            headers=staff_headers,
        ).status_code
        == 403
    )
    assert (
        staff.post(
            f"{API}/matters/{ids['matter']}/professional-evaluations",
            json={"scenario_id": "synthetic", "scores": {}},
            headers=staff_headers,
        ).status_code
        == 403
    )
    assert (
        reviewer.post(
            f"{API}/matters/{ids['matter']}/professional-evaluations",
            json={"scenario_id": "synthetic", "scores": {}},
            headers=reviewer_headers,
        ).status_code
        == 403
    )
    assert (
        viewer.post(
            f"{API}/matters/{ids['matter']}/investigation/findings",
            json={"kind": "candidate_fact", "text": "Viewer cannot create a finding."},
            headers=viewer_headers,
        ).status_code
        == 403
    )
