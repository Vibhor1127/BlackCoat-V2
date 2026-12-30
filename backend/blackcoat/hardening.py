"""Operational hardening primitives: audit chain, MFA, retention and sessions.

PostgreSQL remains authoritative. These controls do not deploy anything and do
not change existing authorization decisions.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, event, func, select
from sqlalchemy.orm import Session

from .auth import CsrfProtection, CurrentSession, CurrentUser, DbDependency
from .config import Settings, get_settings
from .matters import require_matter_access
from .models import (
    AuditEvent,
    Document,
    DocumentApproval,
    DocumentPage,
    DocumentVersion,
    MatterRetentionPolicy,
    ProcessingJob,
    UserSession,
)
from .permissions import MatterAction

router = APIRouter(tags=["operational-hardening"])

MFA_STEP_SECONDS = 30
MFA_DIGITS = 6
PURGE_CONFIRMATION = "PURGE RETAINED DOCUMENTS"


# ---------------------------------------------------------------------------
# Audit hash chain
# ---------------------------------------------------------------------------


def _canonical_audit_payload(event: AuditEvent) -> str:
    occurred = event.occurred_at or datetime.now(UTC)
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=UTC)
    payload = {
        "id": event.id,
        "event_type": event.event_type,
        "actor_user_id": event.actor_user_id or "",
        "matter_id": event.matter_id or "",
        "subject_type": event.subject_type,
        "subject_id": event.subject_id,
        "detail_json": event.detail_json or "{}",
        "occurred_at": occurred.astimezone(UTC).isoformat(),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def compute_audit_entry_hash(event: AuditEvent, previous_hash: str) -> str:
    material = (previous_hash + "\n" + _canonical_audit_payload(event)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def append_audit_chain(session: Session, events: list[AuditEvent]) -> None:
    if not events:
        return
    with session.no_autoflush:
        last_hash = session.execute(
            select(AuditEvent.entry_hash)
            .where(AuditEvent.entry_hash.is_not(None))
            .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
            .limit(1)
        ).scalar()
    base_time = datetime.now(UTC)
    for index, item in enumerate(events):
        if item.id is None:
            item.id = str(__import__("uuid").uuid4())
        if item.occurred_at is None:
            item.occurred_at = base_time + timedelta(microseconds=index)
        if item.entry_hash is not None:
            last_hash = item.entry_hash
            continue
        previous = last_hash or ("0" * 64)
        item.previous_hash = previous
        item.entry_hash = compute_audit_entry_hash(item, previous)
        last_hash = item.entry_hash


@event.listens_for(Session, "before_flush")
def _chain_new_audit_events(session: Session, _flush_context: object, _instances: object) -> None:
    new_events = [obj for obj in session.new if isinstance(obj, AuditEvent)]
    if new_events:
        append_audit_chain(session, new_events)


AUDIT_CHAIN_LIMITATIONS = (
    "This check verifies continuity and recomputed SHA-256 hashes of stored audit rows only.",
    "A privileged database administrator can rewrite all rows and recompute the complete chain.",
    "The chain is not externally anchored, so it is not tamper-evident against that role.",
    "Truncation of the newest rows or events written before the chain existed are not detected.",
)


def verify_audit_chain(db: Session) -> dict[str, Any]:
    rows = list(
        db.scalars(
            select(AuditEvent)
            .where(AuditEvent.entry_hash.is_not(None))
            .order_by(AuditEvent.occurred_at, AuditEvent.id)
        ).all()
    )
    unchained = int(
        db.scalar(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.entry_hash.is_(None))
        )
        or 0
    )
    previous = "0" * 64
    checked = 0
    for row in rows:
        expected = compute_audit_entry_hash(row, previous)
        if row.previous_hash != previous or row.entry_hash != expected:
            return {
                "valid": False,
                "checked_events": checked,
                "total_chained_events": len(rows),
                "unchained_events": unchained,
                "broken_event_id": row.id,
                "expected_previous_hash": previous,
                "recorded_previous_hash": row.previous_hash,
                "recorded_entry_hash": row.entry_hash,
                "expected_entry_hash": expected,
                "integrity_model": "database_hash_chain_only",
                "limitations": list(AUDIT_CHAIN_LIMITATIONS),
            }
        previous = expected or ""
        checked += 1
    return {
        "valid": True,
        "checked_events": checked,
        "total_chained_events": len(rows),
        "unchained_events": unchained,
        "head_hash": previous if checked else None,
        "checked_at": datetime.now(UTC).isoformat(),
        "integrity_model": "database_hash_chain_only",
        "limitations": list(AUDIT_CHAIN_LIMITATIONS),
    }


@router.get("/audit/integrity")
def audit_integrity(db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
    return verify_audit_chain(db)


# ---------------------------------------------------------------------------
# Multi-factor authentication for privileged accounts
# ---------------------------------------------------------------------------


def _mfa_fernet(settings: Settings) -> Fernet:
    secret = (
        settings.privacy_mapping_key.get_secret_value()
        if settings.privacy_mapping_key is not None
        else ""
    )
    if not secret:
        if settings.environment == "production":
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "MFA encryption key is not configured",
            )
        secret = "blackcoat-development-mfa-key-not-for-production"  # noqa: S105
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_mfa_secret(secret: str, settings: Settings) -> str:
    return _mfa_fernet(settings).encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_mfa_secret(encrypted: str, settings: Settings) -> str:
    try:
        return _mfa_fernet(settings).decrypt(encrypted.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("MFA secret cannot be decrypted") from exc


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret: str, *, moment: datetime | None = None, step_offset: int = 0) -> str:
    padded = secret + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded.upper(), casefold=True)
    counter = int((moment or datetime.now(UTC)).timestamp() // MFA_STEP_SECONDS) + step_offset
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10**MFA_DIGITS)).zfill(MFA_DIGITS)


def verify_totp(secret: str, code: str | None) -> bool:
    if not code:
        return False
    candidate = code.strip().replace(" ", "")
    if len(candidate) != MFA_DIGITS or not candidate.isdigit():
        return False
    for offset in (-1, 0, 1):
        expected = totp_code(secret, step_offset=offset)
        if hmac.compare_digest(candidate, expected):
            return True
    return False


class MfaConfirmRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class MfaDisableRequest(BaseModel):
    password: str = Field(min_length=12, max_length=1024)
    code: str = Field(min_length=6, max_length=12)


@router.get("/auth/mfa/status")
def mfa_status(user: CurrentUser) -> dict[str, Any]:
    return {
        "mfa_enabled": bool(user.mfa_enabled),
        "confirmed_at": user.mfa_confirmed_at,
        "privileged_role": user.role in {"admin", "legal_reviewer"},
    }


@router.post("/auth/mfa/setup")
def mfa_setup(
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    if user.mfa_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "MFA is already enabled")
    secret = generate_totp_secret()
    user.mfa_secret_encrypted = encrypt_mfa_secret(secret, settings)
    user.mfa_confirmed_at = None
    db.commit()
    label = f"BlackCoat:{user.email}"
    return {
        "secret": secret,
        "otpauth_uri": f"otpauth://totp/{label}?secret={secret}&issuer=BlackCoat",
        "algorithm": "SHA1",
        "digits": MFA_DIGITS,
        "period": MFA_STEP_SECONDS,
        "notice": (
            "Confirm one valid code before MFA becomes active. The secret is encrypted at rest."
        ),
    }


@router.post("/auth/mfa/confirm")
def mfa_confirm(
    payload: MfaConfirmRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    settings = get_settings()
    if user.mfa_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "MFA is already enabled")
    if not user.mfa_secret_encrypted:
        raise HTTPException(status.HTTP_409_CONFLICT, "Run MFA setup first")
    try:
        secret = decrypt_mfa_secret(user.mfa_secret_encrypted, settings)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "MFA configuration is unavailable"
        ) from exc
    if not verify_totp(secret, payload.code):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid MFA code")
    user.mfa_enabled = True
    user.mfa_confirmed_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            event_type="auth.mfa_enabled",
            actor_user_id=user.id,
            matter_id=None,
            subject_type="user",
            subject_id=user.id,
            detail_json=json.dumps({"role": user.role}),
        )
    )
    db.commit()
    return {"mfa_enabled": True, "confirmed_at": user.mfa_confirmed_at}


@router.post("/auth/mfa/disable")
def mfa_disable(
    payload: MfaDisableRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    from .security import verify_password

    settings = get_settings()
    if not user.mfa_enabled or not user.mfa_secret_encrypted:
        raise HTTPException(status.HTTP_409_CONFLICT, "MFA is not enabled")
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    try:
        secret = decrypt_mfa_secret(user.mfa_secret_encrypted, settings)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "MFA configuration is unavailable"
        ) from exc
    if not verify_totp(secret, payload.code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid MFA code")
    if user.role in {"admin", "legal_reviewer"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Privileged accounts cannot disable MFA; ask another administrator to reset it",
        )
    user.mfa_enabled = False
    user.mfa_secret_encrypted = None
    user.mfa_confirmed_at = None
    db.add(
        AuditEvent(
            event_type="auth.mfa_disabled",
            actor_user_id=user.id,
            matter_id=None,
            subject_type="user",
            subject_id=user.id,
            detail_json=json.dumps({"role": user.role}),
        )
    )
    db.commit()
    return {"mfa_enabled": False}


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------


@router.post("/auth/sessions/revoke-others")
def revoke_other_sessions(
    db: DbDependency,
    user: CurrentUser,
    record: CurrentSession,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    rows = list(
        db.scalars(
            select(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
                UserSession.id != record.id,
            )
        ).all()
    )
    now = datetime.now(UTC)
    for row in rows:
        row.revoked_at = now
    db.add(
        AuditEvent(
            event_type="auth.other_sessions_revoked",
            actor_user_id=user.id,
            matter_id=None,
            subject_type="user",
            subject_id=user.id,
            detail_json=json.dumps({"revoked_count": len(rows)}),
        )
    )
    db.commit()
    return {
        "revoked_sessions": len(rows),
        "notice": "Other sessions were revoked. This session stays active.",
    }


# ---------------------------------------------------------------------------
# Sensitive document retention
# ---------------------------------------------------------------------------


class RetentionPolicyRequest(BaseModel):
    retention_days: int = Field(ge=1, le=36500)
    note: str | None = Field(default=None, max_length=1000)


class RetentionPurgeRequest(BaseModel):
    confirm: str = Field(min_length=5, max_length=80)


def _retention_policy(db: Session, matter_id: str) -> MatterRetentionPolicy | None:
    return db.scalar(
        select(MatterRetentionPolicy).where(MatterRetentionPolicy.matter_id == matter_id)
    )


def _retained_documents(db: Session, matter_id: str, retention_days: int) -> list[Document]:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    documents = list(
        db.scalars(
            select(Document).where(Document.matter_id == matter_id).order_by(Document.created_at)
        ).all()
    )
    due: list[Document] = []
    for document in documents:
        versions = list(
            db.scalars(
                select(DocumentVersion).where(DocumentVersion.document_id == document.id)
            ).all()
        )
        if versions and all(
            (
                version.created_at.replace(tzinfo=UTC)
                if version.created_at.tzinfo is None
                else version.created_at
            )
            <= cutoff
            for version in versions
        ):
            due.append(document)
    return due


@router.get("/matters/{matter_id}/retention")
def get_retention(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    policy = _retention_policy(db, matter_id)
    retention_days = policy.retention_days if policy else 2555
    due = _retained_documents(db, matter_id, retention_days)
    return {
        "matter_id": matter_id,
        "retention_days": retention_days,
        "note": policy.note if policy else None,
        "configured": policy is not None,
        "documents_due_for_disposition": [item.id for item in due],
        "due_count": len(due),
        "notice": (
            "Retention is a control list only. Disposition requires an explicit administrator "
            "confirmation and is audited; it never runs silently."
        ),
    }


@router.put("/matters/{matter_id}/retention")
def set_retention(
    matter_id: str,
    payload: RetentionPolicyRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    policy = _retention_policy(db, matter_id)
    now = datetime.now(UTC)
    if policy is None:
        policy = MatterRetentionPolicy(
            matter_id=matter_id,
            retention_days=payload.retention_days,
            note=payload.note,
            updated_by_id=user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(policy)
    else:
        policy.retention_days = payload.retention_days
        policy.note = payload.note
        policy.updated_by_id = user.id
        policy.updated_at = now
    db.add(
        AuditEvent(
            event_type="retention.policy_updated",
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type="matter_retention_policy",
            subject_id=matter_id,
            detail_json=json.dumps({"retention_days": payload.retention_days}, sort_keys=True),
        )
    )
    db.commit()
    return {
        "matter_id": matter_id,
        "retention_days": policy.retention_days,
        "note": policy.note,
        "configured": True,
    }


@router.post("/matters/{matter_id}/retention/purge")
def purge_retained_documents(
    matter_id: str,
    payload: RetentionPurgeRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    if payload.confirm.strip().upper() != PURGE_CONFIRMATION:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Confirmation must exactly match: {PURGE_CONFIRMATION}",
        )
    policy = _retention_policy(db, matter_id)
    retention_days = policy.retention_days if policy else 2555
    due = _retained_documents(db, matter_id, retention_days)
    removed_documents = 0
    removed_versions = 0
    for document in due:
        versions = list(
            db.scalars(
                select(DocumentVersion).where(DocumentVersion.document_id == document.id)
            ).all()
        )
        version_ids = [version.id for version in versions]
        if version_ids:
            db.execute(delete(DocumentPage).where(DocumentPage.version_id.in_(version_ids)))
            db.execute(delete(DocumentApproval).where(DocumentApproval.version_id.in_(version_ids)))
            db.execute(delete(ProcessingJob).where(ProcessingJob.version_id.in_(version_ids)))
            db.execute(delete(DocumentVersion).where(DocumentVersion.id.in_(version_ids)))
        db.execute(delete(Document).where(Document.id == document.id))
        removed_documents += 1
        removed_versions += len(version_ids)
    db.add(
        AuditEvent(
            event_type="retention.documents_purged",
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type="matter",
            subject_id=matter_id,
            detail_json=json.dumps(
                {
                    "retention_days": retention_days,
                    "removed_documents": removed_documents,
                    "removed_versions": removed_versions,
                },
                sort_keys=True,
            ),
        )
    )
    db.commit()
    return {
        "matter_id": matter_id,
        "removed_documents": removed_documents,
        "removed_versions": removed_versions,
        "retention_days": retention_days,
    }
