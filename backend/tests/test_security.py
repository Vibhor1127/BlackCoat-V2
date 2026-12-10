from datetime import UTC, datetime, timedelta

from blackcoat.models import Base, User
from blackcoat.security import (
    create_session,
    find_valid_session,
    hash_password,
    token_digest,
    verify_csrf,
    verify_password,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


def test_password_hash_round_trip_and_wrong_password() -> None:
    encoded = hash_password("a-secure-test-password")
    assert "a-secure-test-password" not in encoded
    assert verify_password("a-secure-test-password", encoded)
    assert not verify_password("wrong-password", encoded)
    assert not verify_password("anything", "not-a-supported-hash")


def test_short_password_is_rejected() -> None:
    try:
        hash_password("too-short")
    except ValueError as exc:
        assert "12 characters" in str(exc)
    else:
        raise AssertionError("short password was accepted")


def test_session_stores_hashes_and_enforces_lifecycle() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            email="admin@example.test",
            display_name="Test Admin",
            password_hash=hash_password("a-secure-test-password"),
            role="admin",
        )
        db.add(user)
        db.commit()

        record, token, csrf_token = create_session(db, user, ttl_minutes=10, idle_minutes=5)
        assert record.token_hash == token_digest(token)
        assert record.csrf_token_hash == token_digest(csrf_token)
        assert token not in record.token_hash
        assert csrf_token not in record.csrf_token_hash
        assert verify_csrf(record, csrf_token, csrf_token)
        assert not verify_csrf(record, csrf_token, "mismatched-csrf-token")
        assert find_valid_session(db, token, idle_minutes=5).id == record.id
        assert find_valid_session(db, "invalid-session-token") is None

        record.idle_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        assert find_valid_session(db, token) is None
