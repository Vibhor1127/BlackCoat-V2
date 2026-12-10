"""Secure cookie authentication and current-user dependencies."""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .database import get_db
from .models import User
from .security import create_session, find_valid_session, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])
DbDependency = Annotated[Session, Depends(get_db)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
SessionCookie = Annotated[str | None, Cookie(alias="blackcoat_session")]


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=1024)


class UserView(BaseModel):
    id: str
    email: str
    display_name: str
    role: str


def get_current_user(
    db: DbDependency,
    settings: SettingsDependency,
    blackcoat_session: SessionCookie = None,
) -> User:
    token = blackcoat_session
    if settings.environment == "production":
        # FastAPI cannot dynamically alias Cookie(), so production reads the raw
        # __Host cookie through a dedicated header middleware in a later hardening batch.
        token = blackcoat_session
    record = find_valid_session(db, token) if token else None
    if record is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    user = db.get(User, record.user_id)
    if user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@router.post("/login", response_model=UserView)
def login(payload: LoginRequest, response: Response, db: DbDependency, settings: SettingsDependency):
    email = payload.email.strip().casefold()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None or not user.active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    _, token = create_session(db, user, settings.session_ttl_minutes)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.environment == "production",
        samesite="strict",
        path="/",
    )
    return UserView.model_validate(user, from_attributes=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbDependency,
    settings: SettingsDependency,
    blackcoat_session: SessionCookie = None,
) -> None:
    if blackcoat_session:
        record = find_valid_session(db, blackcoat_session)
        if record:
            record.revoked_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie(settings.session_cookie_name, path="/")


@router.get("/me", response_model=UserView)
def me(user: CurrentUser) -> UserView:
    return UserView.model_validate(user, from_attributes=True)
