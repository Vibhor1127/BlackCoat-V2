from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from blackcoat.models import Base, User
from blackcoat.security import create_session, find_valid_session, hash_password, verify_password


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


def test_session_stores_hash_not_bearer_token() -> None:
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
        record, token = create_session(db, user, 10)
        assert token not in record.token_hash
        assert find_valid_session(db, token).id == record.id
        assert find_valid_session(db, "invalid-token") is None
