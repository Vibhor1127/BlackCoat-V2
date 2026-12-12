"""Matter-authorized document metadata and immutable version endpoints."""

import json

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import require_matter_access
from .models import AuditEvent, Document, DocumentProcessingState, DocumentVersion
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


class VersionView(BaseModel):
    id: str
    version_number: int
    original_filename: str
    media_type: str
    size_bytes: int
    sha256: str
    processing_state: str


class DocumentView(BaseModel):
    id: str
    matter_id: str
    title: str
    versions: list[VersionView]


def _version_view(version: DocumentVersion) -> VersionView:
    return VersionView.model_validate(version, from_attributes=True)


def _document_view(db: DbDependency, document: Document) -> DocumentView:
    versions = db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number)
    ).all()
    return DocumentView(
        id=document.id,
        matter_id=document.matter_id,
        title=document.title,
        versions=[_version_view(version) for version in versions],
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
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.matter_id == matter_id)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    duplicate = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.sha256 == payload.sha256,
        )
    )
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Document version already exists")
    latest = db.scalar(
        select(func.max(DocumentVersion.version_number)).where(
            DocumentVersion.document_id == document.id
        )
    )
    version = DocumentVersion(
        document_id=document.id,
        version_number=(latest or 0) + 1,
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
    return _version_view(version)


def _get_document(db: DbDependency, matter_id: str, document_id: str) -> Document:
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.matter_id == matter_id)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document


@router.get("/{document_id}", response_model=DocumentView)
def get_document(
    matter_id: str, document_id: str, db: DbDependency, user: CurrentUser
) -> DocumentView:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    return _document_view(db, _get_document(db, matter_id, document_id))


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
