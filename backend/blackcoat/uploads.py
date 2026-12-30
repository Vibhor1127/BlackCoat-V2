"""Secure document upload, authorized download and page-level extraction endpoints.

Uploaded bytes are treated as untrusted: the server hashes, sniffs and bounds the file
itself and never trusts a client-supplied hash or storage key.
"""

import hashlib
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .auth import CsrfProtection, CurrentUser, DbDependency
from .cache import KeyValueStore, allow_request, get_store, scoped_key
from .config import Settings, get_settings
from .documents import VersionView, _audit, _document_view, _get_document
from .extract import is_pdf
from .jobs import ACTIVE_STATES, enqueue_document_job
from .matters import require_matter_access
from .models import (
    Document,
    DocumentPage,
    DocumentProcessingState,
    DocumentVersion,
    ProcessingJob,
    new_id,
)
from .permissions import MatterAction
from .storage import Storage, StorageError, get_storage

router = APIRouter(prefix="/matters/{matter_id}/documents", tags=["document-content"])
SettingsDependency = Annotated[Settings, Depends(get_settings)]
StorageDependency = Annotated[Storage, Depends(get_storage)]
StoreDependency = Annotated[KeyValueStore, Depends(get_store)]
ALLOWED_MEDIA_TYPES = {"application/pdf"}


class PageView(BaseModel):
    page_number: int
    text: str
    char_count: int
    extraction_method: str
    ocr_confidence: float | None
    uncertain: bool
    verified: bool


class ProcessingView(BaseModel):
    job_id: str
    state: str
    attempts: int
    max_attempts: int
    last_error: str | None
    updated_at: datetime


def _safe_filename(name: str | None) -> str:
    cleaned = (name or "document.pdf").replace("\\", "/").split("/")[-1].strip()
    return cleaned[:255] or "document.pdf"


def _read_limited(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File is larger than the {limit} byte limit",
        )
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "File is empty")
    return data


def _check_backpressure(db: DbDependency, settings: Settings) -> None:
    active = db.scalar(
        select(func.count())
        .select_from(ProcessingJob)
        .where(ProcessingJob.state.in_(ACTIVE_STATES))
    )
    if int(active or 0) >= settings.max_pending_jobs:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The processing queue is full; try again shortly",
            headers={"Retry-After": "30"},
        )


def _check_rate_limit(store: KeyValueStore, user: CurrentUser, matter_id: str, limit: int) -> None:
    key = scoped_key("blackcoat", user.id, f"upload:{matter_id}")
    if not allow_request(store, key, limit, 3600):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Upload rate limit reached; try again shortly"
        )


def _validate_type(file: UploadFile, data: bytes) -> None:
    declared = (file.content_type or "").split(";")[0].strip().casefold()
    if declared not in ALLOWED_MEDIA_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Only PDF uploads are accepted in this build",
        )
    if not is_pdf(data):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "File content does not match a PDF header",
        )


def _storage_key(matter_id: str, document_id: str, version_id: str) -> str:
    return f"matters/{matter_id}/documents/{document_id}/versions/{version_id}/original.pdf"


def _record_version(
    db: DbDependency,
    user: CurrentUser,
    storage: Storage,
    settings: Settings,
    document: Document,
    matter_id: str,
    filename: str,
    media_type: str,
    data: bytes,
) -> DocumentVersion:
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.sha256 == digest,
        )
    )
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This file is already on the document")
    latest = db.scalar(
        select(func.max(DocumentVersion.version_number)).where(
            DocumentVersion.document_id == document.id
        )
    )
    version_id = new_id()
    key = _storage_key(matter_id, document.id, version_id)
    try:
        storage.put(key, data)
    except (StorageError, OSError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Document storage is unavailable"
        ) from exc

    version = DocumentVersion(
        id=version_id,
        document_id=document.id,
        version_number=(latest or 0) + 1,
        original_filename=filename,
        media_type=media_type,
        size_bytes=len(data),
        sha256=digest,
        storage_key=key,
        processing_state=DocumentProcessingState.QUARANTINED,
        uploaded_by_id=user.id,
    )
    db.add(version)
    try:
        db.flush()
    except IntegrityError as exc:
        # Another uploader created this version number between the check and the insert.
        db.rollback()
        storage.delete(key)
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A new version was added concurrently; retry"
        ) from exc
    _audit(
        db,
        user,
        matter_id,
        "document.version_received",
        "document_version",
        version.id,
        {
            "document_id": document.id,
            "version": version.version_number,
            "sha256": digest,
            "size_bytes": len(data),
        },
    )
    # The file is never published in the upload request. A worker scans and
    # extracts it later, and only a clean, readable file becomes available.
    enqueue_document_job(db, version.id)
    return version


@router.post("/upload", status_code=status.HTTP_201_CREATED)
def upload_document(
    matter_id: str,
    db: DbDependency,
    user: CurrentUser,
    settings: SettingsDependency,
    storage: StorageDependency,
    store: StoreDependency,
    _csrf: CsrfProtection,
    title: Annotated[str, Form(min_length=1, max_length=240)],
    file: Annotated[UploadFile, File()],
) -> dict[str, object]:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_WRITE)
    _check_rate_limit(store, user, matter_id, settings.upload_rate_limit_per_hour)
    _check_backpressure(db, settings)
    data = _read_limited(file, settings.max_upload_bytes)
    _validate_type(file, data)

    document = Document(matter_id=matter_id, title=title.strip(), created_by_id=user.id)
    db.add(document)
    db.flush()
    _audit(db, user, matter_id, "document.created", "document", document.id, {"version": 1})
    version = _record_version(
        db,
        user,
        storage,
        settings,
        document,
        matter_id,
        _safe_filename(file.filename),
        "application/pdf",
        data,
    )
    _commit_or_cleanup(db, storage, version)
    return _document_view(db, document).model_dump(mode="json")


@router.post("/{document_id}/versions/upload", status_code=status.HTTP_201_CREATED)
def upload_version(
    matter_id: str,
    document_id: str,
    db: DbDependency,
    user: CurrentUser,
    settings: SettingsDependency,
    storage: StorageDependency,
    store: StoreDependency,
    _csrf: CsrfProtection,
    file: Annotated[UploadFile, File()],
) -> VersionView:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_WRITE)
    _check_rate_limit(store, user, matter_id, settings.upload_rate_limit_per_hour)
    _check_backpressure(db, settings)
    document = _get_document(db, matter_id, document_id)
    data = _read_limited(file, settings.max_upload_bytes)
    _validate_type(file, data)
    version = _record_version(
        db,
        user,
        storage,
        settings,
        document,
        matter_id,
        _safe_filename(file.filename),
        "application/pdf",
        data,
    )
    _commit_or_cleanup(db, storage, version)
    db.refresh(version)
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


def _commit_or_cleanup(db: DbDependency, storage: Storage, version: DocumentVersion) -> None:
    """Commit the upload, or remove the stored file when the transaction fails."""
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        storage.delete(version.storage_key)
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The upload conflicted with another change; retry"
        ) from exc
    except Exception:
        db.rollback()
        storage.delete(version.storage_key)
        raise


def _require_available(version: DocumentVersion) -> None:
    """Quarantined and rejected files never reach a viewer."""
    if version.processing_state != DocumentProcessingState.AVAILABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This version is not available until processing completes",
        )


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


@router.get("/{document_id}/versions/{version_id}/content")
def download_version(
    matter_id: str,
    document_id: str,
    version_id: str,
    db: DbDependency,
    user: CurrentUser,
    storage: StorageDependency,
) -> Response:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    document = _get_document(db, matter_id, document_id)
    version = _get_version(db, document, version_id)
    _require_available(version)
    try:
        data = storage.get(version.storage_key)
    except (StorageError, OSError) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stored file is unavailable") from exc
    _audit(
        db,
        user,
        matter_id,
        "document.version_downloaded",
        "document_version",
        version.id,
        {"document_id": document.id, "version": version.version_number},
    )
    db.commit()
    return Response(
        content=data,
        media_type=version.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{version.original_filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{document_id}/versions/{version_id}/processing", response_model=ProcessingView)
def processing_status(
    matter_id: str,
    document_id: str,
    version_id: str,
    db: DbDependency,
    user: CurrentUser,
) -> ProcessingView:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    document = _get_document(db, matter_id, document_id)
    version = _get_version(db, document, version_id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.version_id == version.id))
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No processing job is recorded")
    return ProcessingView(
        job_id=job.id,
        state=job.state,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        last_error=job.last_error,
        updated_at=job.updated_at,
    )


@router.get("/{document_id}/versions/{version_id}/pages", response_model=list[PageView])
def list_pages(
    matter_id: str,
    document_id: str,
    version_id: str,
    db: DbDependency,
    user: CurrentUser,
) -> list[PageView]:
    require_matter_access(db, user, matter_id, MatterAction.DOCUMENT_READ)
    document = _get_document(db, matter_id, document_id)
    version = _get_version(db, document, version_id)
    _require_available(version)
    pages = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.version_id == version.id)
        .order_by(DocumentPage.page_number)
    ).all()
    return [
        PageView(
            page_number=page.page_number,
            text=page.text,
            char_count=page.char_count,
            extraction_method=page.extraction_method,
            ocr_confidence=page.ocr_confidence,
            uncertain=page.uncertain,
            verified=page.verified,
        )
        for page in pages
    ]
