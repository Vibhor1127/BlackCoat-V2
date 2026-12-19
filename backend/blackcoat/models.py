"""Transactional identity, matter, audit, document and approval models."""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class UserRole(StrEnum):
    ADMIN = "admin"
    STAFF = "staff"


class MatterRole(StrEnum):
    OWNER = "owner"
    CONTRIBUTOR = "contributor"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


class DocumentProcessingState(StrEnum):
    PENDING = "pending"
    QUARANTINED = "quarantined"
    AVAILABLE = "available"
    REJECTED = "rejected"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class JobState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(160))
    password_hash: Mapped[str] = mapped_column(String(512))
    role: Mapped[str] = mapped_column(String(20), default=UserRole.STAFF)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    idle_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    user: Mapped[User] = relationship(back_populates="sessions")


class Matter(Base):
    __tablename__ = "matters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    reference: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(240))
    jurisdiction: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    stage: Mapped[str] = mapped_column(String(40), default="notice_received")
    data_classification: Mapped[str] = mapped_column(String(40), default="confidential_client")
    data_classification_basis: Mapped[str | None] = mapped_column(String(500), nullable=True)
    data_classification_approved_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    data_classification_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    stage_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MatterMembership(Base):
    __tablename__ = "matter_memberships"
    __table_args__ = (
        UniqueConstraint("matter_id", "user_id", name="uq_matter_membership"),
        Index("ix_matter_membership_user_matter", "user_id", "matter_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    matter_role: Mapped[str] = mapped_column(String(20), default=MatterRole.VIEWER)
    # Being the matter owner is an administrative fact, not professional authority.
    # Only a membership marked here may approve legal findings or a strategy.
    professional_authority: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (Index("ix_documents_matter_created", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(240))
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_number", name="uq_document_version_number"),
        UniqueConstraint("document_id", "sha256", name="uq_document_version_hash"),
        Index("ix_document_versions_document_created", "document_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    version_number: Mapped[int] = mapped_column(Integer)
    original_filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(160))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(512), unique=True)
    processing_state: Mapped[str] = mapped_column(
        String(20), default=DocumentProcessingState.PENDING
    )
    uploaded_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DocumentPage(Base):
    """One extracted page of one exact document version."""

    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("version_id", "page_number", name="uq_document_page_number"),
        Index("ix_document_pages_version_page", "version_id", "page_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"))
    page_number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    extractor: Mapped[str] = mapped_column(String(40), default="pdfplumber")
    extraction_method: Mapped[str] = mapped_column(String(20), default="pdf_text")
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    uncertain: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ProcessingJob(Base):
    """Durable background work for one exact document version.

    PostgreSQL is authoritative. A worker claims a row under ``FOR UPDATE SKIP
    LOCKED`` and holds a lease, so a crashed worker can be recovered safely.
    """

    __tablename__ = "processing_jobs"
    __table_args__ = (
        UniqueConstraint("version_id", "job_type", name="uq_processing_job_version_type"),
        Index("ix_processing_jobs_state_available", "state", "available_at"),
        Index("ix_processing_jobs_lease", "state", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), index=True
    )
    job_type: Mapped[str] = mapped_column(String(60), default="document.process")
    state: Mapped[str] = mapped_column(String(20), default=JobState.PENDING)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    fence: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    worker_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class DocumentApproval(Base):
    """Professional decision recorded against one exact document version."""

    __tablename__ = "document_approvals"
    __table_args__ = (
        UniqueConstraint("version_id", "approver_user_id", name="uq_document_approval_reviewer"),
        Index("ix_document_approvals_document_created", "document_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    version_id: Mapped[str] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"))
    version_number: Mapped[int] = mapped_column(Integer)
    approver_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalSource(Base):
    """One governed legal authority, separate from its historical versions."""

    __tablename__ = "legal_sources"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_legal_source_key"),
        UniqueConstraint("source_type", "citation_key", name="uq_legal_source_citation"),
        Index("ix_legal_sources_authority", "issuing_authority"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_key: Mapped[str] = mapped_column(String(160))
    source_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(500))
    short_title: Mapped[str] = mapped_column(String(240), default="")
    issuing_authority: Mapped[str] = mapped_column(String(240))
    jurisdiction: Mapped[str] = mapped_column(String(120))
    citation: Mapped[str] = mapped_column(String(500))
    citation_key: Mapped[str] = mapped_column(String(64))
    canonical_url: Mapped[str] = mapped_column(String(1000), default="")
    license_status: Mapped[str] = mapped_column(String(40), default="unknown")
    reuse_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_state: Mapped[str] = mapped_column(String(40), default="unverified")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class LegalSourceVersion(Base):
    """An immutable snapshot of one source, with its own hash and applicability."""

    __tablename__ = "legal_source_versions"
    __table_args__ = (
        UniqueConstraint("source_id", "version_label", name="uq_legal_version_label"),
        UniqueConstraint("source_id", "sha256", name="uq_legal_version_hash"),
        Index("ix_legal_versions_source_retrieved", "source_id", "retrieved_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("legal_sources.id", ondelete="CASCADE"), index=True
    )
    version_label: Mapped[str] = mapped_column(String(160))
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    media_type: Mapped[str] = mapped_column(String(160), default="application/pdf")
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    amended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acquisition_method: Mapped[str] = mapped_column(String(60), default="official_download")
    verification_state: Mapped[str] = mapped_column(String(40), default="quarantined")
    professional_review_state: Mapped[str] = mapped_column(String(40), default="pending")
    version_status: Mapped[str] = mapped_column(String(20), default="current")
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_source_versions.id", ondelete="SET NULL"), nullable=True
    )
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_source_versions.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    correction_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalPassage(Base):
    """A page-anchored, exact excerpt from one immutable source version."""

    __tablename__ = "legal_passages"
    __table_args__ = (
        UniqueConstraint(
            "source_version_id",
            "page_number",
            "paragraph_number",
            name="uq_legal_passage_position",
        ),
        Index("ix_legal_passages_version_page", "source_version_id", "page_number"),
        Index("ix_legal_passages_anchor", "source_version_id", "anchor"),
        Index("ix_legal_passages_review_state", "review_state", "professional_reviewed"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_source_versions.id", ondelete="CASCADE"), index=True
    )
    page_number: Mapped[int] = mapped_column(Integer)
    paragraph_number: Mapped[int] = mapped_column(Integer)
    anchor: Mapped[str] = mapped_column(String(240), default="")
    citation: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    text_sha256: Mapped[str] = mapped_column(String(64))
    source_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source_authenticated: Mapped[bool] = mapped_column(Boolean, default=False)
    extraction_state: Mapped[str] = mapped_column(String(30), default="machine_extracted")
    kind: Mapped[str] = mapped_column(String(30), default="section")
    section_number: Mapped[str | None] = mapped_column(String(10), nullable=True)
    subsection_label: Mapped[str | None] = mapped_column(String(20), nullable=True)
    schedule_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    review_state: Mapped[str] = mapped_column(String(20), default="pending")
    professional_reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    correction_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_text_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalVersionReview(Base):
    """Append-only professional decision on one exact source version."""

    __tablename__ = "legal_version_reviews"
    __table_args__ = (Index("ix_legal_version_reviews_version", "source_version_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_source_versions.id", ondelete="CASCADE"), index=True
    )
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(20))
    reviewed_sha256: Mapped[str] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    correction_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalPassageReview(Base):
    """Append-only professional decision on one exact extracted passage."""

    __tablename__ = "legal_passage_reviews"
    __table_args__ = (Index("ix_legal_passage_reviews_passage", "passage_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    passage_id: Mapped[str] = mapped_column(
        ForeignKey("legal_passages.id", ondelete="CASCADE"), index=True
    )
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    correction_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MatterStageTransition(Base):
    """Append-only record of one controlled matter stage change."""

    __tablename__ = "matter_stage_transitions"
    __table_args__ = (
        Index("ix_matter_stage_transitions_matter_created", "matter_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    from_stage: Mapped[str] = mapped_column(String(40))
    to_stage: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20), default="advance")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MatterChecklistItem(Base):
    """One investigation step for one matter, with evidence and reviewer comment."""

    __tablename__ = "matter_checklist_items"
    __table_args__ = (
        UniqueConstraint("matter_id", "item_id", name="uq_matter_checklist_item"),
        Index("ix_matter_checklist_matter_stage", "matter_id", "stage"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[str] = mapped_column(String(80))
    stage: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="open")
    evidence: Mapped[str] = mapped_column(Text, default="")
    reviewer_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class MatterWorkflowApproval(Base):
    """Professional decision bound to one exact checklist state of one matter."""

    __tablename__ = "matter_workflow_approvals"
    __table_args__ = (Index("ix_matter_workflow_approvals_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(40))
    decision: Mapped[str] = mapped_column(String(20))
    checklist_sha256: Mapped[str] = mapped_column(String(64))
    methodology_version: Mapped[str] = mapped_column(String(20), default="")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    approver_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    # Material evidence can withdraw an approval without erasing the record of it.
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class InterviewSession(Base):
    """One matter-scoped client interview."""

    __tablename__ = "interview_sessions"
    __table_args__ = (Index("ix_interview_sessions_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    regime: Mapped[str] = mapped_column(String(20), default="gst")
    title: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(String(20), default="planned")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class InterviewQuestion(Base):
    """One questionnaire prompt for one session, copied from the template at creation."""

    __tablename__ = "interview_questions"
    __table_args__ = (
        UniqueConstraint("session_id", "code", name="uq_interview_question_code"),
        Index("ix_interview_questions_session", "session_id", "position"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(40))
    prompt: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # baseline questionnaire, deterministic rule, advocate addition or future AI proposal
    origin: Mapped[str] = mapped_column(String(30), default="baseline")
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The exact rule-set version that produced an adaptive question.
    rules_version: Mapped[str | None] = mapped_column(String(20), nullable=True)


class InterviewStatement(Base):
    """An immutable statement version. A correction adds a new row, never an edit."""

    __tablename__ = "interview_statements"
    __table_args__ = (
        UniqueConstraint("thread_id", "version", name="uq_interview_statement_version"),
        Index("ix_interview_statements_session", "session_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True
    )
    thread_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("interview_statements.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(40))
    authority: Mapped[str] = mapped_column(String(40), default="client_reported_fact")
    text: Mapped[str] = mapped_column(Text)
    supplied_by: Mapped[str] = mapped_column(String(20), default="client")
    recorded_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    correction_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    question_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    contradicts_thread_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Review is separate from the assertion. It never changes the recorded text.
    review_status: Mapped[str] = mapped_column(String(30), default="unreviewed")
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class StatementEvidence(Base):
    """An exact document version and page relied on for one statement version."""

    __tablename__ = "statement_evidence"
    __table_args__ = (
        Index("ix_statement_evidence_statement", "statement_id", "created_at"),
        Index("ix_statement_evidence_version", "document_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    statement_id: Mapped[str] = mapped_column(
        ForeignKey("interview_statements.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE")
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relevance: Mapped[str] = mapped_column(String(20), default="supports")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    added_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MatterAllegation(Base):
    """One allegation stated by the department. Never an established fact."""

    __tablename__ = "matter_allegations"
    __table_args__ = (
        UniqueConstraint("matter_id", "reference", name="uq_matter_allegation_reference"),
        Index("ix_matter_allegations_matter", "matter_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    reference: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text)
    provision: Mapped[str] = mapped_column(String(240), default="")
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    tax_period: Mapped[str | None] = mapped_column(String(60), nullable=True)
    authority: Mapped[str] = mapped_column(String(40), default="departmental_allegation")
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class InvestigationFinding(Base):
    """One explicit node of the allegation-to-remedy chain.

    A node carries the authority of its kind, never more. Only an authorised
    professional review may turn a candidate fact into a reviewed fact.
    """

    __tablename__ = "investigation_findings"
    __table_args__ = (
        Index("ix_investigation_findings_matter", "matter_id", "created_at"),
        Index("ix_investigation_findings_allegation", "allegation_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    allegation_id: Mapped[str | None] = mapped_column(
        ForeignKey("matter_allegations.id", ondelete="CASCADE"), nullable=True
    )
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text)
    authority: Mapped[str] = mapped_column(String(40), default="staff_observation")
    review_state: Mapped[str] = mapped_column(String(30), default="unverified")
    version: Mapped[int] = mapped_column(Integer, default=1)
    statement_id: Mapped[str | None] = mapped_column(
        ForeignKey("interview_statements.id", ondelete="SET NULL"), nullable=True
    )
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class FindingEvidence(Base):
    """An exact document version and page relied on for one finding."""

    __tablename__ = "finding_evidence"
    __table_args__ = (
        Index("ix_finding_evidence_finding", "finding_id", "created_at"),
        Index("ix_finding_evidence_version", "document_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE")
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relevance: Mapped[str] = mapped_column(String(20), default="supports")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    added_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class FindingReview(Base):
    """Append-only point-wise review decision bound to one finding state."""

    __tablename__ = "finding_reviews"
    __table_args__ = (Index("ix_finding_reviews_finding", "finding_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE"), index=True
    )
    decision: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    bound_finding_version: Mapped[int] = mapped_column(Integer, default=1)
    bound_hash: Mapped[str] = mapped_column(String(64))
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class EvidenceBundle(Base):
    """A transaction-wise annexure prepared by staff, ordered by the transaction."""

    __tablename__ = "evidence_bundles"
    __table_args__ = (Index("ix_evidence_bundles_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(240))
    regime: Mapped[str] = mapped_column(String(20), default="gst")
    transaction_reference: Mapped[str] = mapped_column(String(120), default="")
    transaction_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    narrative: Mapped[str] = mapped_column(Text, default="")
    reviewer_decision: Mapped[str] = mapped_column(String(30), default="pending")
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    missing_documents_json: Mapped[str] = mapped_column(Text, default="[]")
    contradictions_json: Mapped[str] = mapped_column(Text, default="[]")
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class EvidenceBundleItem(Base):
    """One document in a bundle. Occurrence is recorded by staff, never inferred."""

    __tablename__ = "evidence_bundle_items"
    __table_args__ = (Index("ix_evidence_bundle_items_bundle", "bundle_id", "occurred_on"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bundle_id: Mapped[str] = mapped_column(
        ForeignKey("evidence_bundles.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE")
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    item_type: Mapped[str] = mapped_column(String(60))
    occurred_on: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    authority_level: Mapped[str] = mapped_column(String(40), default="staff_listed")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    added_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ApprovalDependency(Base):
    """One subject an approval relied on, so a change withdraws only that approval."""

    __tablename__ = "approval_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "approval_id", "subject_type", "subject_id", name="uq_approval_dependency"
        ),
        Index("ix_approval_dependencies_subject", "subject_type", "subject_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    approval_id: Mapped[str] = mapped_column(
        ForeignKey("matter_workflow_approvals.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    subject_type: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalAuthorityLink(Base):
    """One governed authority relied on by a finding, condition or argument.

    The row snapshots what was read: exact source version, passage, page and
    paragraph. Verification state is stored as it was, and re-checked on read.
    """

    __tablename__ = "legal_authority_links"
    __table_args__ = (
        Index("ix_legal_authority_links_subject", "subject_type", "subject_id"),
        Index("ix_legal_authority_links_matter", "matter_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    subject_type: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[str] = mapped_column(String(36))
    source_id: Mapped[str] = mapped_column(ForeignKey("legal_sources.id", ondelete="CASCADE"))
    source_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_source_versions.id", ondelete="CASCADE")
    )
    passage_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_passages.id", ondelete="SET NULL"), nullable=True
    )
    citation: Mapped[str] = mapped_column(String(500), default="")
    canonical_citation: Mapped[str] = mapped_column(String(500), default="")
    authority_type: Mapped[str] = mapped_column(String(40), default="statute")
    anchor: Mapped[str | None] = mapped_column(String(240), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paragraph_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    jurisdiction: Mapped[str] = mapped_column(String(120), default="")
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applicability_state: Mapped[str] = mapped_column(String(40), default="unknown")
    verification_state: Mapped[str] = mapped_column(String(40), default="unverified")
    professional_review_state: Mapped[str] = mapped_column(String(40), default="pending")
    link_role: Mapped[str] = mapped_column(String(30), default="supports")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AuthorityAssessment(Base):
    """How one authority relates to one issue: facts alike, facts different, treatment."""

    __tablename__ = "authority_assessments"
    __table_args__ = (Index("ix_authority_assessments_link", "authority_link_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    authority_link_id: Mapped[str] = mapped_column(
        ForeignKey("legal_authority_links.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    issue_finding_id: Mapped[str | None] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(30), default="unresolved")
    binding_state: Mapped[str] = mapped_column(String(30), default="unknown")
    similar_facts: Mapped[str | None] = mapped_column(Text, nullable=True)
    differing_facts: Mapped[str | None] = mapped_column(Text, nullable=True)
    statutory_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    passage_supports: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    treatment_known: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalCondition(Base):
    """One statutory condition, with its own evidence and its own state."""

    __tablename__ = "legal_conditions"
    __table_args__ = (
        Index("ix_legal_conditions_matter", "matter_id", "created_at"),
        Index("ix_legal_conditions_issue", "issue_finding_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    issue_finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(String(80))
    statement: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="unknown")
    authority_link_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_authority_links.id", ondelete="SET NULL"), nullable=True
    )
    evidence_finding_id: Mapped[str | None] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LegalArgument(Base):
    """A proposed argument or counterargument. Separate from an advocate decision."""

    __tablename__ = "legal_arguments"
    __table_args__ = (
        Index("ix_legal_arguments_matter", "matter_id", "created_at"),
        Index("ix_legal_arguments_ground", "ground_finding_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    ground_finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(30), default="argument")
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="potential")
    basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ValidityCheck(Base):
    """One legal-validity check. A defect is never declared by the system itself."""

    __tablename__ = "validity_checks"
    __table_args__ = (
        UniqueConstraint("matter_id", "check_code", name="uq_validity_check_code"),
        Index("ix_validity_checks_matter", "matter_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    check_code: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(40), default="not_examined")
    finding: Mapped[str] = mapped_column(Text, default="")
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    authority_link_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_authority_links.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class JudicialDecision(Base):
    """One decision, attached to a governed legal source and exact version."""

    __tablename__ = "judicial_decisions"
    __table_args__ = (
        UniqueConstraint("source_id", "case_name", name="uq_judicial_decision_case"),
        Index("ix_judicial_decisions_court", "court", "judgment_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(ForeignKey("legal_sources.id", ondelete="CASCADE"))
    source_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_source_versions.id", ondelete="CASCADE")
    )
    case_name: Mapped[str] = mapped_column(String(400))
    court: Mapped[str] = mapped_column(String(200))
    bench: Mapped[str] = mapped_column(String(300), default="")
    judgment_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    citation: Mapped[str] = mapped_column(String(400), default="")
    jurisdiction: Mapped[str] = mapped_column(String(120), default="")
    outcome: Mapped[str] = mapped_column(Text, default="")
    ratio_decidendi: Mapped[str] = mapped_column(Text, default="")
    questions_of_law: Mapped[str] = mapped_column(Text, default="")
    material_facts: Mapped[str] = mapped_column(Text, default="")
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_state: Mapped[str] = mapped_column(String(40), default="unverified")
    professional_review_state: Mapped[str] = mapped_column(String(40), default="pending")
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DecisionTreatment(Base):
    """Append-only record of how later courts treated a decision."""

    __tablename__ = "decision_treatments"
    __table_args__ = (Index("ix_decision_treatments_decision", "decision_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    decision_id: Mapped[str] = mapped_column(
        ForeignKey("judicial_decisions.id", ondelete="CASCADE"), index=True
    )
    treatment: Mapped[str] = mapped_column(String(40), default="unknown")
    note: Mapped[str] = mapped_column(Text)
    treated_by_decision_id: Mapped[str | None] = mapped_column(
        ForeignKey("judicial_decisions.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class GroundDetail(Base):
    """The professional content of one candidate ground."""

    __tablename__ = "ground_details"
    __table_args__ = (UniqueConstraint("finding_id", name="uq_ground_detail_finding"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE")
    )
    material_facts: Mapped[str] = mapped_column(Text, default="")
    defect: Mapped[str] = mapped_column(Text, default="")
    distinguishing_factors: Mapped[str] = mapped_column(Text, default="")
    missing_information: Mapped[str] = mapped_column(Text, default="")
    proposed_argument: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class GroundRemedyLink(Base):
    """An explicit relationship between a candidate ground and a proposed remedy."""

    __tablename__ = "ground_remedy_links"
    __table_args__ = (
        UniqueConstraint("ground_finding_id", "remedy_finding_id", name="uq_ground_remedy"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    ground_finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE")
    )
    remedy_finding_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="CASCADE")
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ReconciliationItem(Base):
    """One financial line prepared for reconciliation. Money uses exact decimals."""

    __tablename__ = "reconciliation_items"
    __table_args__ = (
        Index("ix_reconciliation_items_matter", "matter_id", "tax_period"),
        Index("ix_reconciliation_items_transaction", "transaction_reference"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    regime: Mapped[str] = mapped_column(String(20), default="gst")
    financial_year: Mapped[str] = mapped_column(String(20), default="")
    tax_period: Mapped[str] = mapped_column(String(40), default="")
    tax_head: Mapped[str] = mapped_column(String(20), default="")
    transaction_reference: Mapped[str] = mapped_column(String(120), default="")
    invoice_reference: Mapped[str] = mapped_column(String(120), default="")
    return_entry_reference: Mapped[str] = mapped_column(String(120), default="")
    bank_entry_reference: Mapped[str] = mapped_column(String(120), default="")
    demand_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    disputed_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    admitted_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    discrepancy: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="unresolved")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class GstReconciliationRun(Base):
    """One deterministic GST reconciliation run. Input and result are kept together."""

    __tablename__ = "gst_reconciliation_runs"
    __table_args__ = (Index("ix_gst_reconciliation_runs_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    tax_period: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="completed")
    input_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class GstReconciliationNote(Base):
    """Append-only staff observation or professional review note on one run."""

    __tablename__ = "gst_reconciliation_notes"
    __table_args__ = (Index("ix_gst_reconciliation_notes_run", "run_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("gst_reconciliation_runs.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30), default="staff_observation")
    decision: Mapped[str | None] = mapped_column(String(40), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    author_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_matter_occurred", "matter_id", "occurred_at"),
        Index("ix_audit_events_actor_occurred", "actor_user_id", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    event_type: Mapped[str] = mapped_column(String(120))
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    matter_id: Mapped[str | None] = mapped_column(
        ForeignKey("matters.id", ondelete="SET NULL"), nullable=True
    )
    subject_type: Mapped[str] = mapped_column(String(80))
    subject_id: Mapped[str] = mapped_column(String(36))
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    previous_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class IncomeTaxRun(Base):
    """One deterministic Income Tax investigation run with preserved input."""

    __tablename__ = "income_tax_runs"
    __table_args__ = (Index("ix_income_tax_runs_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    financial_year: Mapped[str] = mapped_column(String(20), default="")
    assessment_year: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(30), default="completed")
    input_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class IncomeTaxNote(Base):
    """Append-only observation or advocate review on an Income Tax run."""

    __tablename__ = "income_tax_notes"
    __table_args__ = (Index("ix_income_tax_notes_run", "run_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("income_tax_runs.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    transaction_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(30), default="staff_observation")
    decision: Mapped[str | None] = mapped_column(String(60), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    author_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class FinancialImportBatch(Base):
    """Original import file hash, mapping, preview outcome and confirmation."""

    __tablename__ = "financial_import_batches"
    __table_args__ = (Index("ix_financial_import_batches_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    adapter: Mapped[str] = mapped_column(String(60))
    original_filename: Mapped[str] = mapped_column(String(300), default="")
    media_type: Mapped[str] = mapped_column(String(120), default="")
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(30), default="previewed")
    mapping_json: Mapped[str] = mapped_column(Text, default="{}")
    preview_json: Mapped[str] = mapped_column(Text, default="{}")
    confirmed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModelConfiguration(Base):
    """Administrator model settings. Provider API keys are never stored here."""

    __tablename__ = "model_configurations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    provider: Mapped[str] = mapped_column(String(40), default="nvidia_nim", unique=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    emergency_disabled: Mapped[bool] = mapped_column(default=True)
    approved_model: Mapped[str] = mapped_column(String(200), default="")
    model_revision: Mapped[str] = mapped_column(String(120), default="")
    capabilities_json: Mapped[str] = mapped_column(Text, default="[]")
    embedding_dimensions: Mapped[int | None] = mapped_column(nullable=True)
    max_prompt_tokens: Mapped[int] = mapped_column(default=4000)
    max_output_tokens: Mapped[int] = mapped_column(default=1000)
    max_monthly_tokens: Mapped[int] = mapped_column(default=1000000)
    max_estimated_cost_usd: Mapped[str] = mapped_column(String(30), default="0.00")
    rate_limit_per_minute: Mapped[int] = mapped_column(default=20)
    updated_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class LearningExample(Base):
    """Governed capture of professional corrections; never auto-used for training."""

    __tablename__ = "learning_examples"
    __table_args__ = (Index("ix_learning_examples_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    regime: Mapped[str] = mapped_column(String(30), default="gst")
    subject_type: Mapped[str] = mapped_column(String(40), default="transaction")
    subject_reference: Mapped[str] = mapped_column(String(120), default="")
    original_financial_classification: Mapped[str] = mapped_column(String(120), default="")
    original_factual_interpretation: Mapped[str] = mapped_column(Text, default="")
    original_ai_suggestion: Mapped[str] = mapped_column(Text, default="")
    staff_correction: Mapped[str] = mapped_column(Text, default="")
    advocate_correction: Mapped[str] = mapped_column(Text, default="")
    correction_reason: Mapped[str] = mapped_column(Text, default="")
    supporting_evidence: Mapped[str] = mapped_column(Text, default="")
    applicable_law: Mapped[str] = mapped_column(Text, default="")
    accepted_argument: Mapped[bool | None] = mapped_column(nullable=True)
    rejected_argument: Mapped[bool | None] = mapped_column(nullable=True)
    correctness_kind: Mapped[str] = mapped_column(String(40), default="factual_correctness")
    learning_category: Mapped[str] = mapped_column(String(40), default="professional_preference")
    staff_preliminary_finding: Mapped[str] = mapped_column(Text, default="")
    missing_evidentiary_link: Mapped[str] = mapped_column(Text, default="")
    structure_improvement: Mapped[str] = mapped_column(Text, default="")
    citation_error: Mapped[str] = mapped_column(Text, default="")
    reasoning_improvement: Mapped[str] = mapped_column(Text, default="")
    professional_preference: Mapped[str] = mapped_column(Text, default="")
    counterargument_note: Mapped[str] = mapped_column(Text, default="")
    anonymized: Mapped[bool] = mapped_column(default=False)
    example_version: Mapped[int] = mapped_column(Integer, default=1)
    training_eligible: Mapped[bool] = mapped_column(default=False)
    data_authorization: Mapped[bool] = mapped_column(default=False)
    data_authorization_note: Mapped[str] = mapped_column(String(500), default="")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class InvestigationReportReview(Base):
    """Point-wise staff preparation or advocate review bound to one report snapshot."""

    __tablename__ = "investigation_report_reviews"
    __table_args__ = (Index("ix_report_reviews_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    report_sha256: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(30), default="staff_preliminary")
    section_key: Mapped[str] = mapped_column(String(80), default="")
    finding_id: Mapped[str | None] = mapped_column(
        ForeignKey("investigation_findings.id", ondelete="SET NULL"), nullable=True
    )
    decision: Mapped[str] = mapped_column(String(30), default="prepared")
    note: Mapped[str] = mapped_column(Text)
    author_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DraftDocument(Base):
    """One governed draft container; every revision is append-only."""

    __tablename__ = "draft_documents"
    __table_args__ = (Index("ix_draft_documents_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    draft_type: Mapped[str] = mapped_column(String(60))
    template_label: Mapped[str] = mapped_column(String(200), default="")
    title: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(String(30), default="preliminary_skeleton")
    current_revision_number: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class DraftRevision(Base):
    """Immutable draft revision bound to one source snapshot and content hash."""

    __tablename__ = "draft_revisions"
    __table_args__ = (
        UniqueConstraint("draft_id", "revision_number", name="uq_draft_revision_number"),
        Index("ix_draft_revisions_draft", "draft_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    draft_id: Mapped[str] = mapped_column(
        ForeignKey("draft_documents.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    revision_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="preliminary_skeleton")
    template_key: Mapped[str] = mapped_column(String(60))
    content_sha256: Mapped[str] = mapped_column(String(64))
    source_snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    blockers_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reviewed_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DraftParagraph(Base):
    """One paragraph with explicit finding, evidence and authority links."""

    __tablename__ = "draft_paragraphs"
    __table_args__ = (Index("ix_draft_paragraphs_revision", "revision_id", "position"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("draft_revisions.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    section_key: Mapped[str] = mapped_column(String(60))
    section_title: Mapped[str] = mapped_column(String(200))
    heading: Mapped[str] = mapped_column(String(200), default="")
    chain_step: Mapped[str] = mapped_column(String(40), default="")
    text: Mapped[str] = mapped_column(Text)
    finding_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_links_json: Mapped[str] = mapped_column(Text, default="[]")
    authority_link_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    blocked: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DraftComment(Base):
    """Append-only staff comment or advocate correction on a draft revision."""

    __tablename__ = "draft_comments"
    __table_args__ = (Index("ix_draft_comments_revision", "revision_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    draft_id: Mapped[str] = mapped_column(
        ForeignKey("draft_documents.id", ondelete="CASCADE"), index=True
    )
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("draft_revisions.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    paragraph_id: Mapped[str | None] = mapped_column(
        ForeignKey("draft_paragraphs.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(30), default="staff_comment")
    text: Mapped[str] = mapped_column(Text)
    author_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PrivacyPlaceholderMapping(Base):
    """Encrypted matter-scoped placeholder mapping. Plain values are not stored."""

    __tablename__ = "privacy_placeholder_mappings"
    __table_args__ = (
        UniqueConstraint("matter_id", "placeholder", name="uq_privacy_mapping_placeholder"),
        UniqueConstraint("matter_id", "entity_kind", "value_hmac", name="uq_privacy_mapping_hmac"),
        Index("ix_privacy_mapping_matter", "matter_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    placeholder: Mapped[str] = mapped_column(String(80))
    entity_kind: Mapped[str] = mapped_column(String(40))
    encrypted_value: Mapped[str] = mapped_column(Text)
    value_hmac: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ProfessionalEvaluation(Base):
    """Professional evaluation of one synthetic scenario. Never used for training."""

    __tablename__ = "professional_evaluations"
    __table_args__ = (
        Index("ix_professional_evaluations_matter", "matter_id", "created_at"),
        Index("ix_professional_evaluations_reviewer", "reviewer_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    scenario_id: Mapped[str] = mapped_column(String(120))
    scenario_version: Mapped[str] = mapped_column(String(60), default="")
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reviewer_role: Mapped[str] = mapped_column(String(60), default="advocate")
    scores_json: Mapped[str] = mapped_column(Text, default="{}")
    total_score: Mapped[int] = mapped_column(Integer, default=0)
    critical_failures_json: Mapped[str] = mapped_column(Text, default="[]")
    point_corrections_json: Mapped[str] = mapped_column(Text, default="[]")
    explanation: Mapped[str] = mapped_column(Text, default="")
    experience_notes: Mapped[str] = mapped_column(Text, default="")
    learning_example_notes: Mapped[str] = mapped_column(Text, default="")
    authoritative_law_notes: Mapped[str] = mapped_column(Text, default="")
    training_triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MatterRetentionPolicy(Base):
    """Matter-level document retention window. No automatic deletion is silent."""

    __tablename__ = "matter_retention_policies"
    __table_args__ = (UniqueConstraint("matter_id", name="uq_matter_retention_policy"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    retention_days: Mapped[int] = mapped_column(Integer, default=2555)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class RemedyAssessment(Base):
    """Structured remedy consideration. The system never selects a remedy."""

    __tablename__ = "remedy_assessments"
    __table_args__ = (Index("ix_remedy_assessments_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    regime: Mapped[str] = mapped_column(String(30), default="gst")
    proceeding_stage: Mapped[str] = mapped_column(String(80), default="")
    remedy_option: Mapped[str] = mapped_column(String(60))
    suitability: Mapped[str] = mapped_column(String(40), default="not_concluded")
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    supporting_evidence_json: Mapped[str] = mapped_column(Text, default="[]")
    unresolved_requirements_json: Mapped[str] = mapped_column(Text, default="[]")
    professional_decision: Mapped[str] = mapped_column(String(40), default="pending")
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DelayCondonationRecord(Base):
    """Delay-condonation investigation facts. No deadline or cause is invented."""

    __tablename__ = "delay_condonation_records"
    __table_args__ = (Index("ix_delay_condonation_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    remedy_assessment_id: Mapped[str | None] = mapped_column(
        ForeignKey("remedy_assessments.id", ondelete="SET NULL"), nullable=True
    )
    order_date: Mapped[str] = mapped_column(String(20), default="")
    communication_date: Mapped[str] = mapped_column(String(20), default="")
    statutory_version: Mapped[str] = mapped_column(String(200), default="")
    actual_filing_date: Mapped[str] = mapped_column(String(20), default="")
    proposed_filing_date: Mapped[str] = mapped_column(String(20), default="")
    delay_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    delay_basis: Mapped[str] = mapped_column(String(80), default="not_calculated")
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_json: Mapped[str] = mapped_column(Text, default="[]")
    affidavit_required: Mapped[bool] = mapped_column(Boolean, default=False)
    affidavit_facts_recorded: Mapped[bool] = mapped_column(Boolean, default=False)
    advocate_review_state: Mapped[str] = mapped_column(String(40), default="pending")
    missing_information_json: Mapped[str] = mapped_column(Text, default="[]")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PreDepositRecord(Base):
    """Exact Decimal pre-deposit component record with a blocked statutory rate."""

    __tablename__ = "pre_deposit_records"
    __table_args__ = (Index("ix_pre_deposit_records_matter", "matter_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"), index=True)
    regime: Mapped[str] = mapped_column(String(30), default="gst")
    proceeding_stage: Mapped[str] = mapped_column(String(80), default="")
    tax_period: Mapped[str] = mapped_column(String(40), default="")
    tax_head: Mapped[str] = mapped_column(String(30))
    component: Mapped[str] = mapped_column(String(30))
    admitted_amount: Mapped[str] = mapped_column(String(30), default="0.00")
    disputed_amount: Mapped[str] = mapped_column(String(30), default="0.00")
    previous_deposit_amount: Mapped[str] = mapped_column(String(30), default="0.00")
    demand_total: Mapped[str] = mapped_column(String(30), default="0.00")
    calculated_deposit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    calculation_status: Mapped[str] = mapped_column(String(30), default="blocked")
    missing_authority_json: Mapped[str] = mapped_column(Text, default="[]")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DraftSectionLock(Base):
    """A section lock on a draft. A locked section cannot be edited or regenerated."""

    __tablename__ = "draft_section_locks"
    __table_args__ = (Index("ix_draft_section_locks_draft", "draft_id", "section_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    draft_id: Mapped[str] = mapped_column(
        ForeignKey("draft_documents.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    section_key: Mapped[str] = mapped_column(String(60))
    locked_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    unlocked_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    unlocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DraftParagraphReview(Base):
    """Point-wise professional review bound to exact paragraph and revision state."""

    __tablename__ = "draft_paragraph_reviews"
    __table_args__ = (
        Index("ix_draft_paragraph_reviews_revision", "revision_id", "paragraph_id"),
        Index("ix_draft_paragraph_reviews_matter", "matter_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    draft_id: Mapped[str] = mapped_column(ForeignKey("draft_documents.id", ondelete="CASCADE"))
    revision_id: Mapped[str] = mapped_column(ForeignKey("draft_revisions.id", ondelete="CASCADE"))
    paragraph_id: Mapped[str] = mapped_column(ForeignKey("draft_paragraphs.id", ondelete="CASCADE"))
    paragraph_state_sha256: Mapped[str] = mapped_column(String(64))
    revision_content_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(30), default="approved")
    note: Mapped[str] = mapped_column(Text)
    reviewer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class HybridGenerationRun(Base):
    """Controlled generative draft proposal bound to a packet and source revision."""

    __tablename__ = "hybrid_generation_runs"
    __table_args__ = (
        Index("ix_hybrid_generation_runs_matter", "matter_id", "created_at"),
        Index("ix_hybrid_generation_runs_draft", "draft_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id", ondelete="CASCADE"))
    draft_id: Mapped[str] = mapped_column(ForeignKey("draft_documents.id", ondelete="CASCADE"))
    source_revision_id: Mapped[str] = mapped_column(
        ForeignKey("draft_revisions.id", ondelete="CASCADE")
    )
    template_key: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(40), default="proposed_pending_review")
    packet_sha256: Mapped[str] = mapped_column(String(64))
    source_snapshot_sha256: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(200), default="")
    requested_model: Mapped[str] = mapped_column(String(200), default="")
    data_category: Mapped[str] = mapped_column(String(40), default="synthetic")
    packet_json: Mapped[str] = mapped_column(Text, default="{}")
    output_json: Mapped[str] = mapped_column(Text, default="{}")
    verification_json: Mapped[str] = mapped_column(Text, default="{}")
    unresolved_json: Mapped[str] = mapped_column(Text, default="[]")
    attempts_json: Mapped[str] = mapped_column(Text, default="[]")
    correction_attempts: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[str] = mapped_column(String(30), default="0.00")
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    decided_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_revision_id: Mapped[str | None] = mapped_column(
        ForeignKey("draft_revisions.id", ondelete="SET NULL"), nullable=True
    )
