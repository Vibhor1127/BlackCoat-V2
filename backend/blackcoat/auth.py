"""Secure cookie authentication, CSRF enforcement and account throttling."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .database import get_db
from .models import User, UserSession
from .security import create_session, find_valid_session, verify_csrf, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])
DbDependency = Annotated[Session, Depends(get_db)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
CsrfHeader = Annotated[str | None, Header(alias="X-CSRF-Token")]


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=1024)
    mfa_code: str | None = Field(default=None, max_length=12)


class UserView(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    mfa_enabled: bool = False


def read_session_token(request: Request, settings: Settings) -> str | None:
    return request.cookies.get(settings.session_cookie_name)


def get_current_session(
    request: Request,
    db: DbDependency,
    settings: SettingsDependency,
) -> UserSession:
    token = read_session_token(request, settings)
    record = find_valid_session(db, token, settings.session_idle_minutes) if token else None
    if record is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    return record


CurrentSession = Annotated[UserSession, Depends(get_current_session)]


def get_current_user(db: DbDependency, record: CurrentSession) -> User:
    user = db.get(User, record.user_id)
    if user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_csrf(
    request: Request,
    record: CurrentSession,
    settings: SettingsDependency,
    x_csrf_token: CsrfHeader = None,
) -> None:
    cookie_token = request.cookies.get(settings.csrf_cookie_name)
    if not verify_csrf(record, cookie_token, x_csrf_token):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF validation failed")


CsrfProtection = Annotated[None, Depends(require_csrf)]


def _is_locked(user: User, now: datetime) -> bool:
    if user.locked_until is None:
        return False
    locked_until = user.locked_until
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=UTC)
    return locked_until > now


def _record_failure(db: Session, user: User, settings: Settings, now: datetime) -> None:
    user.failed_login_attempts += 1
    if user.failed_login_attempts >= settings.login_failure_limit:
        user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
        user.failed_login_attempts = 0
    db.commit()


@router.post("/login", response_model=UserView)
def login(
    payload: LoginRequest,
    response: Response,
    db: DbDependency,
    settings: SettingsDependency,
):
    email = payload.email.strip().casefold()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    now = datetime.now(UTC)
    valid = user is not None and user.active and not _is_locked(user, now)
    if not valid or not verify_password(payload.password, user.password_hash):
        if user is not None and user.active and not _is_locked(user, now):
            _record_failure(db, user, settings, now)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if user.mfa_enabled and user.mfa_secret_encrypted:
        from .hardening import decrypt_mfa_secret, verify_totp

        try:
            secret = decrypt_mfa_secret(user.mfa_secret_encrypted, settings)
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "MFA configuration is unavailable"
            ) from exc
        if not verify_totp(secret, payload.mfa_code):
            _record_failure(db, user, settings, now)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA code required or invalid")
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    _, token, csrf_token = create_session(
        db,
        user,
        settings.session_ttl_minutes,
        settings.session_idle_minutes,
    )
    secure = settings.environment == "production"
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=False,
        secure=secure,
        samesite="strict",
        path="/",
    )
    return UserView.model_validate(user, from_attributes=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbDependency,
    settings: SettingsDependency,
    record: CurrentSession,
    _csrf: CsrfProtection,
) -> None:
    record.revoked_at = datetime.now(UTC)
    db.commit()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


@router.get("/me", response_model=UserView)
def me(user: CurrentUser) -> UserView:
    return UserView.model_validate(user, from_attributes=True)
