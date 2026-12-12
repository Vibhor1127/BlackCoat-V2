"""Durable background processing for uploaded document versions.

One job exists per version. A worker atomically claims a pending job, holds a
lease, scans the original, extracts page text and records the outcome. The
version stays quarantined until every step succeeds, so an unprocessed or
infected file is never downloadable.

PostgreSQL is the source of truth for job state. The claim uses
``FOR UPDATE SKIP LOCKED`` so several workers cannot process one row.
"""

import json
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .extract import ExtractionError, extract_pdf_pages
from .models import (
    AuditEvent,
    Document,
    DocumentPage,
    DocumentProcessingState,
    DocumentVersion,
    JobState,
    ProcessingJob,
    utc_now,
)
from .scan import MalwareScanner, ScannerUnavailableError
from .storage import Storage

JOB_TYPE = "document.process"
MAX_ERROR_CHARS = 2000


def enqueue_document_job(db: Session, version_id: str) -> ProcessingJob:
    job = ProcessingJob(version_id=version_id, job_type=JOB_TYPE)
    db.add(job)
    return job


def recover_expired_jobs(db: Session) -> int:
    """Return running jobs whose worker lease expired to the queue."""
    expired = db.scalars(
        select(ProcessingJob).where(
            ProcessingJob.state == JobState.RUNNING,
            ProcessingJob.lease_expires_at.is_not(None),
            ProcessingJob.lease_expires_at <= utc_now(),
        )
    ).all()
    for job in expired:
        if job.attempts >= job.max_attempts:
            _finish(db, job, terminal=True, reason="Worker lease expired")
        else:
            job.state = JobState.PENDING
            job.lease_expires_at = None
            job.worker_id = None
            job.available_at = utc_now()
    if expired:
        db.commit()
    return len(expired)


def claim_next_job(db: Session, settings: Settings, worker_id: str) -> ProcessingJob | None:
    """Atomically claim one due job and commit the claim."""
    job = db.scalar(
        select(ProcessingJob)
        .where(
            ProcessingJob.job_type == JOB_TYPE,
            ProcessingJob.state == JobState.PENDING,
            ProcessingJob.available_at <= utc_now(),
            ProcessingJob.attempts < ProcessingJob.max_attempts,
        )
        .order_by(ProcessingJob.available_at, ProcessingJob.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return None
    job.state = JobState.RUNNING
    job.attempts += 1
    job.worker_id = worker_id
    job.lease_expires_at = utc_now() + timedelta(seconds=settings.processing_lease_seconds)
    db.commit()
    return job


def process_claimed_job(
    db: Session,
    job: ProcessingJob,
    storage: Storage,
    scanner: MalwareScanner,
    settings: Settings,
) -> None:
    """Run one claimed job. Every outcome is persisted before returning."""
    version = db.get(DocumentVersion, job.version_id)
    if version is None:
        _finish(db, job, terminal=True, reason="Document version no longer exists")
        db.commit()
        return
    document = db.get(Document, version.document_id)
    matter_id = document.matter_id if document is not None else None

    if version.processing_state == DocumentProcessingState.AVAILABLE:
        _finish(db, job, terminal=False, reason=None)
        db.commit()
        return
    if version.processing_state == DocumentProcessingState.REJECTED:
        _finish(db, job, terminal=True, reason="Document version was already rejected")
        db.commit()
        return

    try:
        data = storage.get(version.storage_key)
    except (OSError, RuntimeError) as exc:
        _retry_or_fail(db, job, version, f"Stored file is unavailable: {exc}")
        db.commit()
        return

    try:
        result = scanner.scan(data)
    except ScannerUnavailableError as exc:
        _retry_or_fail(db, job, version, str(exc))
        db.commit()
        return
    except Exception as exc:  # scanner bugs must not release a file
        _retry_or_fail(db, job, version, f"Malware scan failed: {type(exc).__name__}")
        db.commit()
        return

    if not result.clean:
        version.processing_state = DocumentProcessingState.REJECTED
        _audit(
            db,
            matter_id,
            "document.version_malware_detected",
            version,
            {"signature": result.signature or "unknown", "engine": result.engine},
        )
        _finish(
            db,
            job,
            terminal=True,
            reason=f"Malware detected: {result.signature or 'unknown signature'}",
        )
        db.commit()
        return

    _audit(
        db,
        matter_id,
        "document.version_scan_clean",
        version,
        {"engine": result.engine},
    )
    try:
        pages = extract_pdf_pages(
            data,
            settings.max_pdf_pages,
            settings.max_extract_chars_per_page,
        )
    except ExtractionError as exc:
        version.processing_state = DocumentProcessingState.REJECTED
        _audit(
            db,
            matter_id,
            "document.version_extraction_failed",
            version,
            {"reason": str(exc)},
        )
        _finish(db, job, terminal=True, reason=f"Text extraction failed: {exc}")
        db.commit()
        return

    # A retry after a partial write must not duplicate page rows.
    db.query(DocumentPage).filter(DocumentPage.version_id == version.id).delete()
    for page in pages:
        db.add(
            DocumentPage(
                version_id=version.id,
                page_number=page.page_number,
                text=page.text,
                char_count=len(page.text),
                extractor="pdfplumber",
            )
        )
    version.processing_state = (
        DocumentProcessingState.AVAILABLE if pages else DocumentProcessingState.REJECTED
    )
    if not pages:
        _finish(db, job, terminal=True, reason="PDF contains no machine-readable text")
    else:
        _audit(
            db,
            matter_id,
            "document.version_extracted",
            version,
            {"pages": len(pages), "extractor": "pdfplumber"},
        )
        _finish(db, job, terminal=False, reason=None)
    db.commit()


def _retry_or_fail(
    db: Session,
    job: ProcessingJob,
    version: DocumentVersion,
    reason: str,
) -> None:
    if job.attempts >= job.max_attempts:
        version.processing_state = DocumentProcessingState.REJECTED
        _finish(db, job, terminal=True, reason=reason)
        return
    job.state = JobState.PENDING
    job.lease_expires_at = None
    job.worker_id = None
    job.available_at = utc_now() + timedelta(seconds=min(300, 2**job.attempts))
    job.last_error = reason[:MAX_ERROR_CHARS]
    job.updated_at = utc_now()


def _finish(db: Session, job: ProcessingJob, *, terminal: bool, reason: str | None) -> None:
    job.state = JobState.FAILED if terminal else JobState.SUCCEEDED
    job.last_error = reason[:MAX_ERROR_CHARS] if reason else None
    job.lease_expires_at = None
    job.updated_at = utc_now()


def _audit(
    db: Session,
    matter_id: str | None,
    event_type: str,
    version: DocumentVersion,
    detail: dict[str, str | int],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=None,
            matter_id=matter_id,
            subject_type="document_version",
            subject_id=version.id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
        )
    )
