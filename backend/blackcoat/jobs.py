"""Durable background processing for uploaded document versions.

One job exists per version. A worker atomically claims a pending job, holds a
lease and a fencing number, scans the original, extracts text (with bounded OCR
for image-only pages) and records the outcome. The version stays quarantined
until every required step succeeds.

A worker that lost its lease cannot write results: the processing transaction
locks the job row and compares the fence and worker id before any mutation.
"""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings
from .extract import ExtractionError, extract_pdf_pages
from .metrics import METRICS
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
from .ocr import OcrPage, OcrUnavailableError, PageOcr, build_ocr
from .scan import MalwareScanner, ScannerUnavailableError
from .storage import Storage

JOB_TYPE = "document.process"
MAX_ERROR_CHARS = 2000
ACTIVE_STATES = (JobState.PENDING, JobState.RUNNING)


def enqueue_document_job(db: Session, version_id: str) -> ProcessingJob:
    job = ProcessingJob(version_id=version_id, job_type=JOB_TYPE)
    db.add(job)
    return job


def recover_expired_jobs(db: Session) -> int:
    """Return running jobs whose worker lease expired to the queue."""
    expired = db.scalars(
        select(ProcessingJob)
        .where(
            ProcessingJob.state == JobState.RUNNING,
            ProcessingJob.lease_expires_at.is_not(None),
            ProcessingJob.lease_expires_at <= utc_now(),
        )
        .with_for_update(skip_locked=True)
    ).all()
    for job in expired:
        version = db.get(DocumentVersion, job.version_id)
        if job.attempts >= job.max_attempts:
            if version is not None:
                version.processing_state = DocumentProcessingState.REJECTED
                _audit(
                    db,
                    None,
                    "document.processing_lease_expired",
                    version,
                    {"attempts": job.attempts},
                )
            _finish(db, job, terminal=True, reason="Worker lease expired")
        else:
            job.state = JobState.PENDING
            job.lease_expires_at = None
            job.worker_id = None
            job.available_at = utc_now()
        METRICS.inc("jobs_lease_recovered")
    if expired:
        db.commit()
    return len(expired)


def claim_next_job(db: Session, settings: Settings, worker_id: str) -> ProcessingJob | None:
    """Atomically claim one due job, increment its fence and commit the claim."""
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
    job.fence += 1
    job.worker_id = worker_id
    job.lease_expires_at = utc_now() + timedelta(seconds=settings.processing_lease_seconds)
    db.commit()
    METRICS.inc("jobs_claimed")
    return job


def process_claimed_job(
    db: Session,
    job: ProcessingJob,
    storage: Storage,
    scanner: MalwareScanner,
    settings: Settings,
    ocr_engine: PageOcr | None = None,
) -> bool:
    """Run one claimed job. Returns False when this worker no longer owns it."""
    claimed = db.get(ProcessingJob, job.id, with_for_update=True, populate_existing=True)
    if (
        claimed is None
        or claimed.state != JobState.RUNNING
        or claimed.fence != job.fence
        or claimed.worker_id != job.worker_id
        or _aware(claimed.lease_expires_at) is None
        or _aware(claimed.lease_expires_at) <= utc_now()
    ):
        db.rollback()
        METRICS.inc("jobs_stale")
        return False
    job = claimed

    version = db.get(DocumentVersion, job.version_id)
    if version is None:
        _finish(db, job, terminal=True, reason="Document version no longer exists")
        db.commit()
        return True
    document = db.get(Document, version.document_id)
    matter_id = document.matter_id if document is not None else None

    if version.processing_state == DocumentProcessingState.AVAILABLE:
        _finish(db, job, terminal=False, reason=None)
        db.commit()
        return True
    if version.processing_state == DocumentProcessingState.REJECTED:
        _finish(db, job, terminal=True, reason="Document version was already rejected")
        db.commit()
        return True

    try:
        data = storage.get(version.storage_key)
    except (OSError, RuntimeError) as exc:
        _retry_or_fail(db, job, version, f"Stored file is unavailable: {exc}")
        db.commit()
        return True

    try:
        result = scanner.scan(data)
    except ScannerUnavailableError as exc:
        _retry_or_fail(db, job, version, str(exc))
        db.commit()
        return True
    except Exception as exc:  # scanner bugs must not release a file
        _retry_or_fail(db, job, version, f"Malware scan failed: {type(exc).__name__}")
        db.commit()
        return True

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
        METRICS.inc("jobs_failed")
        return True

    _audit(
        db,
        matter_id,
        "document.version_scan_clean",
        version,
        {"engine": result.engine},
    )
    try:
        base_pages = extract_pdf_pages(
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
        METRICS.inc("jobs_failed")
        return True

    ocr_results: dict[int, OcrPage] = {}
    needs_ocr = [
        page.page_number for page in base_pages if len(page.text.strip()) < settings.ocr_min_chars
    ]
    selected_ocr = needs_ocr[: settings.ocr_max_pages_per_job]
    ocr_error: str | None = None
    if selected_ocr:
        ocr = ocr_engine if ocr_engine is not None else build_ocr(settings)
        if ocr is None:
            ocr_error = "OCR is disabled"
        else:
            try:
                ocr_results = {page.page_number: page for page in ocr.ocr_pdf(data, selected_ocr)}
            except OcrUnavailableError as exc:
                # A missing engine is a configuration outage, not bad content.
                _retry_or_fail(db, job, version, f"OCR unavailable: {exc}")
                db.commit()
                return True

    records: list[DocumentPage] = []
    uncertain_pages = 0
    for page in base_pages:
        ocr_page = ocr_results.get(page.page_number)
        method = "pdf_text"
        extractor = "pdfplumber"
        confidence: float | None = None
        uncertain = False
        text = page.text
        if ocr_page is not None:
            method = "ocr"
            extractor = ocr_page.engine
            confidence = ocr_page.confidence
            uncertain = ocr_page.uncertain
            if ocr_page.text:
                text = ocr_page.text
            elif not text:
                text = ""
        elif page.page_number in selected_ocr:
            # OCR was requested but returned nothing for this page.
            method = "ocr" if ocr_error is None else "pdf_text"
            extractor = "tesseract" if ocr_error is None else "pdfplumber"
            uncertain = True
        elif page.page_number in needs_ocr:
            # Above the bounded OCR page limit; keep the little text we have.
            uncertain = True
        if uncertain:
            uncertain_pages += 1
        records.append(
            DocumentPage(
                version_id=version.id,
                page_number=page.page_number,
                text=text[: settings.max_extract_chars_per_page],
                char_count=len(text[: settings.max_extract_chars_per_page]),
                extractor=extractor,
                extraction_method=method,
                ocr_confidence=confidence,
                uncertain=uncertain,
                verified=False,
            )
        )

    # A retry after a partial write must not duplicate page rows.
    db.query(DocumentPage).filter(DocumentPage.version_id == version.id).delete()
    db.add_all(records)
    has_text = any(record.text.strip() for record in records)
    version.processing_state = (
        DocumentProcessingState.AVAILABLE if has_text else DocumentProcessingState.REJECTED
    )
    if not has_text:
        _finish(db, job, terminal=True, reason="No readable text was extracted or recognised")
        db.commit()
        METRICS.inc("jobs_failed")
        return True

    _audit(
        db,
        matter_id,
        "document.version_extracted",
        version,
        {
            "pages": len(records),
            "ocr_pages": len(ocr_results),
            "uncertain_pages": uncertain_pages,
            "extractor": "pdfplumber+tesseract" if ocr_results else "pdfplumber",
        },
    )
    if ocr_error:
        _audit(
            db,
            matter_id,
            "document.ocr_skipped",
            version,
            {"reason": ocr_error, "pages": len(needs_ocr)},
        )
    if uncertain_pages:
        _audit(
            db,
            matter_id,
            "document.ocr_uncertain",
            version,
            {"pages": uncertain_pages},
        )
    _finish(db, job, terminal=False, reason=None)
    db.commit()
    METRICS.inc("jobs_succeeded")
    return True


def queue_stats(db: Session) -> dict[str, float]:
    """Authoritative queue depth for monitoring and backpressure."""
    counts = dict(
        db.execute(select(ProcessingJob.state, func.count()).group_by(ProcessingJob.state)).all()
    )
    pending = int(counts.get(JobState.PENDING, 0))
    running = int(counts.get(JobState.RUNNING, 0))
    failed = int(counts.get(JobState.FAILED, 0))
    oldest = db.scalar(
        select(func.min(ProcessingJob.available_at)).where(ProcessingJob.state == JobState.PENDING)
    )
    oldest_age = max(0.0, (utc_now() - _aware(oldest)).total_seconds()) if oldest else 0.0
    due = db.scalar(
        select(func.count()).where(
            ProcessingJob.state == JobState.PENDING,
            ProcessingJob.available_at <= utc_now(),
            ProcessingJob.attempts < ProcessingJob.max_attempts,
        )
    )
    return {
        "queue_pending": pending,
        "queue_running": running,
        "queue_due": int(due or 0),
        "queue_failed": failed,
        "queue_oldest_pending_seconds": round(oldest_age, 1),
    }


def _retry_or_fail(
    db: Session,
    job: ProcessingJob,
    version: DocumentVersion,
    reason: str,
) -> None:
    if job.attempts >= job.max_attempts:
        version.processing_state = DocumentProcessingState.REJECTED
        _finish(db, job, terminal=True, reason=reason)
        METRICS.inc("jobs_failed")
        return
    job.state = JobState.PENDING
    job.lease_expires_at = None
    job.worker_id = None
    job.available_at = utc_now() + timedelta(seconds=min(300, 2**job.attempts))
    job.last_error = reason[:MAX_ERROR_CHARS]
    job.updated_at = utc_now()
    METRICS.inc("jobs_retried")


def _finish(db: Session, job: ProcessingJob, *, terminal: bool, reason: str | None) -> None:
    job.state = JobState.FAILED if terminal else JobState.SUCCEEDED
    job.last_error = reason[:MAX_ERROR_CHARS] if reason else None
    job.lease_expires_at = None
    job.updated_at = utc_now()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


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
