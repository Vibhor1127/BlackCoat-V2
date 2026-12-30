"""Password, opaque-session and CSRF primitives with no secret persistence."""

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import User, UserSession

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
SESSION_TOKEN_BYTES = 32
CSRF_TOKEN_BYTES = 32


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("password must contain at least 12 characters")
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    salt_text = base64.urlsafe_b64encode(salt).decode()
    digest_text = base64.urlsafe_b64encode(digest).decode()
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_text}${digest_text}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt, expected = encoded.split("$", 5)
        if algorithm != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode(),
            salt=base64.urlsafe_b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
        )
        return hmac.compare_digest(base64.urlsafe_b64encode(digest).decode(), expected)
    except (ValueError, TypeError):
        return False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(
    db: Session,
    user: User,
    ttl_minutes: int,
    idle_minutes: int,
) -> tuple[UserSession, str, str]:
    token = secrets.token_urlsafe(SESSION_TOKEN_BYTES)
    csrf_token = secrets.token_urlsafe(CSRF_TOKEN_BYTES)
    now = datetime.now(UTC)
    record = UserSession(
        user_id=user.id,
        token_hash=token_digest(token),
        csrf_token_hash=token_digest(csrf_token),
        expires_at=now + timedelta(minutes=ttl_minutes),
        idle_expires_at=now + timedelta(minutes=idle_minutes),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record, token, csrf_token


def find_valid_session(
    db: Session,
    token: str,
    idle_minutes: int | None = None,
) -> UserSession | None:
    record = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest(token)))
    if record is None or record.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    expires_at = _as_utc(record.expires_at)
    idle_expires_at = _as_utc(record.idle_expires_at)
    if expires_at <= now or idle_expires_at <= now:
        return None
    if idle_minutes is not None:
        extended = now + timedelta(minutes=idle_minutes)
        record.idle_expires_at = min(expires_at, extended)
        db.commit()
    return record


def verify_csrf(record: UserSession, cookie_token: str | None, header_token: str | None) -> bool:
    if not cookie_token or not header_token:
        return False
    if not hmac.compare_digest(cookie_token, header_token):
        return False
    return hmac.compare_digest(record.csrf_token_hash, token_digest(header_token))


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
