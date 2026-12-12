"""Matter-authorized document metadata, immutable versions and exact-version approvals."""

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import require_matter_access
from .models import (
    ApprovalDecision,
    AuditEvent,
    Document,
    DocumentApproval,
    DocumentProcessingState,
    DocumentVersion,
)
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/documents", tags=["documents"])


class VersionCreate(BaseModel):
    original_filename: str = Field(min_length=1, max_length=255)
    media_type: str = Field(min_length=3, max_length=160)
    size_bytes: int = Field(ge=1, le=100_000_000)
    sha256: str = Field(min_length=64, max_length=64)
    storage_key: str = Field(min_length=1, max_length=512)

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        normalized = value.casefold()
        if any(character not in "0123456789abcdef" for character in normalized):
            raise ValueError("sha256 must be hexadecimal")
        return normalized


class DocumentCreate(VersionCreate):
    title: str = Field(min_length=1, max_length=240)


class ApprovalCreate(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=2000)


class ApprovalView(BaseModel):
    id: str
    version_id: str
    version_number: int
    decision: str
    note: str | None
    approver_user_id: str
    created_at: datetime
    superseded: bool


class VersionView(BaseModel):
    id: str
    version_number: int
    original_filename: str
    media_type: str
    size_bytes: int
    sha256: str
    processing_state: str
    uploaded_by_id: str
    approvals: list[ApprovalView] = []


class DocumentView(BaseModel):
    id: str
    matter_id: str
    title: str
    approval_state: str
    versions: list[VersionView]


def _approval_view(approval: DocumentApproval, latest_version_id: str | None) -> ApprovalView:
    return ApprovalView(
        id=approval.id,
        version_id=approval.version_id,
        version_number=approval.version_number,
        decision=approval.decision,
        note=approval.note,
        approver_user_id=approval.approver_user_id,
        created_at=approval.created_at,
        superseded=approval.version_id != latest_version_id,
    )


def _document_view(db: DbDependency, document: Document) -> DocumentView:
    versions = db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number)
    ).all()
    approvals = db.scalars(
        select(DocumentApproval)
        .where(DocumentApproval.document_id == document.id)
        .order_by(DocumentApproval.created_at, DocumentApproval.id)
    ).all()
    latest_version_id = versions[-1].id if versions else None
    latest_approvals = [item for item in approvals if item.version_id == latest_version_id]
    approval_state = latest_approvals[-1].decision if latest_approvals else "unreviewed"
    return DocumentView(
        id=document.id,
        matter_id=document.matter_id,
        title=document.title,
        approval_state=approval_state,
        versions=[
            VersionView(
                id=version.id,
                version_number=version.version_number,
                original_filename=version.original_filename,
                media_type=version.media_type,
                size_bytes=version.size_bytes,
                sha256=version.sha256,
                processing_state=version.processing_state,
                uploaded_by_id=version.uploaded_by_id,
                approvals=[
                    _approval_view(item, latest_version_id)
                    for item in approvals
                    if item.version_id == version.id
                ],
            )
            for version in versions
        ],
    )


def _audit(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, str | int],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type=subject_type,
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
        )
    )


@router.get("", response_model=list[DocumentView])
def list_documents(matter_id: str, db: DbDependency, user: CurrentUser) -> list[DocumentView]:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    documents = db.scalars(
        select(Document).where(Document.matter_id == matter_id).order_by(Document.created_at)
    ).all()
    return [_document_view(db, document) for document in documents]


@router.post("", response_model=DocumentView, status_code=status.HTTP_201_CREATED)
def create_document(
    matter_id: str,
    payload: DocumentCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> DocumentView:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_WRITE)
    document = Document(matter_id=matter_id, title=payload.title, created_by_id=user.id)
    db.add(document)
    db.flush()
    version = DocumentVersion(
        document_id=document.id,
        version_number=1,
        original_filename=payload.original_filename,
        media_type=payload.media_type,
        size_bytes=payload.size_bytes,
        sha256=payload.sha256,
        storage_key=payload.storage_key,
        processing_state=DocumentProcessingState.PENDING,
        uploaded_by_id=user.id,
    )
    db.add(version)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "document.created",
        "document",
        document.id,
        {"version": 1, "sha256": payload.sha256},
    )
    db.commit()
    return _document_view(db, document)


def _get_document(db: DbDependency, matter_id: str, document_id: str) -> Document:
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.matter_id == matter_id)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document


def _get_version(db: DbDependency, document: Document, version_id: str) -> DocumentVersion:
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document.id,
        )
    )
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document version not found")
    return version


def _latest_version_id(db: DbDependency, document: Document) -> tuple[str | None, int]:
    latest = db.scalar(
        select(func.max(DocumentVersion.version_number)).where(
            DocumentVersion.document_id == document.id
        )
    )
    if latest is None:
        return None, 0
    version_id = db.scalar(
        select(DocumentVersion.id).where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.version_number == latest,
        )
    )
    return version_id, latest


@router.post(
    "/{document_id}/versions",
    response_model=VersionView,
    status_code=status.HTTP_201_CREATED,
)
def create_version(
    matter_id: str,
    document_id: str,
    payload: VersionCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> VersionView:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_WRITE)
    document = _get_document(db, matter_id, document_id)
    duplicate = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.sha256 == payload.sha256,
        )
    )
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Document version already exists")
    _, latest = _latest_version_id(db, document)
    version = DocumentVersion(
        document_id=document.id,
        version_number=latest + 1,
        original_filename=payload.original_filename,
        media_type=payload.media_type,
        size_bytes=payload.size_bytes,
        sha256=payload.sha256,
        storage_key=payload.storage_key,
        processing_state=DocumentProcessingState.PENDING,
        uploaded_by_id=user.id,
    )
    db.add(version)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "document.version_created",
        "document_version",
        version.id,
        {"document_id": document.id, "version": version.version_number, "sha256": payload.sha256},
    )
    db.commit()
    return VersionView(
        id=version.id,
        version_number=version.version_number,
        original_filename=version.original_filename,
        media_type=version.media_type,
        size_bytes=version.size_bytes,
        sha256=version.sha256,
        processing_state=version.processing_state,
        uploaded_by_id=version.uploaded_by_id,
        approvals=[],
    )


@router.get("/{document_id}", response_model=DocumentView)
def get_document(
    matter_id: str, document_id: str, db: DbDependency, user: CurrentUser
) -> DocumentView:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    return _document_view(db, _get_document(db, matter_id, document_id))


@router.get("/{document_id}/approvals", response_model=list[ApprovalView])
def list_approvals(
    matter_id: str, document_id: str, db: DbDependency, user: CurrentUser
) -> list[ApprovalView]:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    document = _get_document(db, matter_id, document_id)
    latest_version_id, _ = _latest_version_id(db, document)
    approvals = db.scalars(
        select(DocumentApproval)
        .where(DocumentApproval.document_id == document.id)
        .order_by(DocumentApproval.created_at, DocumentApproval.id)
    ).all()
    return [_approval_view(item, latest_version_id) for item in approvals]


@router.post(
    "/{document_id}/versions/{version_id}/approvals",
    response_model=ApprovalView,
    status_code=status.HTTP_201_CREATED,
)
def record_approval(
    matter_id: str,
    document_id: str,
    version_id: str,
    payload: ApprovalCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ApprovalView:
    """Record a professional decision on one exact version.

    Approvals target the exact version. A later version supersedes earlier approvals,
    and a contributor can never approve their own submission.
    """
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_APPROVE)
    document = _get_document(db, matter_id, document_id)
    version = _get_version(db, document, version_id)
    if version.processing_state != DocumentProcessingState.AVAILABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only a processed and available version can be reviewed",
        )
    latest_version_id, _ = _latest_version_id(db, document)
    if version.id != latest_version_id:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only the latest document version can be reviewed"
        )
    if version.uploaded_by_id == user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "A reviewer cannot approve their own submission"
        )
    existing = db.scalar(
        select(DocumentApproval).where(
            DocumentApproval.version_id == version.id,
            DocumentApproval.approver_user_id == user.id,
        )
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This version already has your review decision"
        )
    approval = DocumentApproval(
        document_id=document.id,
        version_id=version.id,
        version_number=version.version_number,
        approver_user_id=user.id,
        decision=payload.decision,
        note=payload.note,
    )
    db.add(approval)
    try:
        db.flush()
    except IntegrityError as exc:
        # Two concurrent decisions by the same reviewer: the database wins.
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This version already has your review decision"
        ) from exc
    event_type = (
        "document.version_approved"
        if payload.decision == ApprovalDecision.APPROVED
        else "document.version_rejected"
    )
    _audit(
        db,
        user,
        matter_id,
        event_type,
        "document_version",
        version.id,
        {
            "document_id": document.id,
            "version": version.version_number,
            "decision": payload.decision,
        },
    )
    db.commit()
    return _approval_view(approval, latest_version_id)


class TimelineEvent(BaseModel):
    id: str
    event_type: str
    actor_user_id: str | None
    subject_type: str
    subject_id: str
    detail: dict[str, str | int]


@router.get("/{document_id}/timeline", response_model=list[TimelineEvent])
def document_timeline(
    matter_id: str, document_id: str, db: DbDependency, user: CurrentUser
) -> list[TimelineEvent]:
    """Audit events for one document and its versions, oldest first."""
    require_matter_access(db, user, matter_id, MatterAction.AUDIT_READ)
    document = _get_document(db, matter_id, document_id)
    version_ids = set(
        db.scalars(select(DocumentVersion.id).where(DocumentVersion.document_id == document.id))
    )
    events = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.matter_id == matter_id)
        .order_by(AuditEvent.occurred_at, AuditEvent.id)
    ).all()
    return [
        TimelineEvent(
            id=event.id,
            event_type=event.event_type,
            actor_user_id=event.actor_user_id,
            subject_type=event.subject_type,
            subject_id=event.subject_id,
            detail=json.loads(event.detail_json),
        )
        for event in events
        if event.subject_id == document.id or event.subject_id in version_ids
    ]
