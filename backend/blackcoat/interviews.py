"""Matter-scoped client interviews under the advocate's office procedure.

A statement is an assertion, not a fact. Client statements carry
``client_reported_fact`` authority and staff notes carry ``staff_observation``.
Nothing here can create a verified fact or an advocate-approved conclusion, and
no statement can be edited in place: a correction appends a new immutable
version with its own reason and recorder.

Evidence links always point to one exact document version and an optional page.
A superseded version stays readable and is marked as superseded in the view.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .auth import CsrfProtection, CurrentUser, DbDependency
from .interview_intelligence import (
    InterviewContext,
    external_provider_status,
    known_rule_codes,
    rules_version,
    suggest_questions,
)
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    Document,
    DocumentVersion,
    InterviewQuestion,
    InterviewSession,
    InterviewStatement,
    MatterAllegation,
    MatterChecklistItem,
    StatementEvidence,
)
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/interviews", tags=["client-interviews"])

QUESTIONNAIRES = (
    Path(__file__).resolve().parents[2] / "data" / "professional" / "interview_questionnaires.json"
)
REGIMES = {"gst", "income_tax"}
KINDS = {
    "client_explanation",
    "transaction_narration",
    "business_circumstance",
    "discrepancy_reason",
    "compliance_reason",
    "supplier_issue",
    "bona_fide",
    "client_follow_up",
    "missing_document",
    "staff_observation",
    "staff_preliminary_conclusion",
    "contradiction",
    "departmental_allegation",
    "ai_hypothesis",
}
# A statement can never self-certify. Verification and approval are separate acts.
FORBIDDEN_AUTHORITY = {"verified_fact", "advocate_approved_conclusion"}
AUTHORITY_BY_KIND = {
    "client_explanation": "client_reported_fact",
    "transaction_narration": "client_reported_fact",
    "business_circumstance": "client_reported_fact",
    "discrepancy_reason": "client_reported_fact",
    "compliance_reason": "client_reported_fact",
    "supplier_issue": "client_reported_fact",
    "bona_fide": "client_reported_fact",
    "client_follow_up": "unresolved_question",
    "missing_document": "unresolved_question",
    "staff_observation": "staff_observation",
    # A staff view formed during preparation is its own class, not an observation.
    "staff_preliminary_conclusion": "staff_preliminary_conclusion",
    "contradiction": "unresolved_question",
    "departmental_allegation": "departmental_allegation",
    "ai_hypothesis": "ai_hypothesis",
}
REVIEW_STATES = {
    "unreviewed",
    "supported",
    "contradicted",
    "needs_clarification",
    "accepted",
    "rejected",
}


class SessionCreate(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    regime: Literal["gst", "income_tax"] = "gst"


class SessionView(BaseModel):
    id: str
    matter_id: str
    regime: str
    title: str
    status: str
    created_by_id: str
    created_at: datetime
    question_count: int
    statement_count: int


class QuestionView(BaseModel):
    id: str
    code: str
    category: str
    prompt: str
    position: int
    origin: str
    rationale: str | None
    rules_version: str | None


class EvidenceView(BaseModel):
    id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    relevance: str
    note: str | None
    superseded: bool


class StatementView(BaseModel):
    id: str
    thread_id: str
    version: int
    kind: str
    authority: str
    text: str
    supplied_by: str
    recorded_by_id: str
    question_code: str | None
    contradicts_thread_id: str | None
    correction_reason: str | None
    review_status: str
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime
    version_count: int
    evidence: list[EvidenceView]


class SessionDetail(BaseModel):
    session: SessionView
    questions: list[QuestionView]
    statements: list[StatementView]


class StatementCreate(BaseModel):
    kind: Literal[
        "client_explanation",
        "transaction_narration",
        "business_circumstance",
        "discrepancy_reason",
        "compliance_reason",
        "supplier_issue",
        "bona_fide",
        "client_follow_up",
        "missing_document",
        "staff_observation",
        "staff_preliminary_conclusion",
        "contradiction",
        "departmental_allegation",
        "ai_hypothesis",
    ]
    text: str = Field(min_length=3, max_length=20000)
    supplied_by: Literal["client", "staff"] = "client"
    question_code: str | None = Field(default=None, max_length=80)
    contradicts_thread_id: str | None = Field(default=None, max_length=36)


class CorrectionCreate(BaseModel):
    text: str = Field(min_length=3, max_length=20000)
    reason: str = Field(min_length=10, max_length=2000)


class EvidenceCreate(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)
    document_version_id: str = Field(min_length=1, max_length=36)
    page_number: int | None = Field(default=None, ge=1, le=20000)
    relevance: Literal["supports", "contradicts", "missing"] = "supports"
    note: str | None = Field(default=None, max_length=2000)


def _audit(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, str | int | None],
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


def questionnaires() -> dict[str, list[dict[str, str]]]:
    payload = json.loads(QUESTIONNAIRES.read_text(encoding="utf-8"))
    if payload.get("authority") != "professional_experience":
        raise RuntimeError("interview questionnaires must declare professional_experience")
    return {"gst": payload["gst"], "income_tax": payload["income_tax"]}


def _session(db: DbDependency, matter_id: str, session_id: str) -> InterviewSession:
    session = db.scalar(
        select(InterviewSession).where(
            InterviewSession.id == session_id,
            InterviewSession.matter_id == matter_id,
        )
    )
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview session not found")
    return session


def _version_counts(db: DbDependency, session_id: str) -> dict[str, int]:
    rows = db.scalars(
        select(InterviewStatement).where(InterviewStatement.session_id == session_id)
    ).all()
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.thread_id] = counts.get(row.thread_id, 0) + 1
    return counts


def _evidence(db: DbDependency, statement_ids: list[str]) -> dict[str, list[EvidenceView]]:
    if not statement_ids:
        return {}
    rows = db.scalars(
        select(StatementEvidence).where(StatementEvidence.statement_id.in_(statement_ids))
    ).all()
    document_ids = {row.document_id for row in rows}
    latest_by_document: dict[str, str] = {}
    if document_ids:
        for document_id in document_ids:
            latest = db.scalar(
                select(DocumentVersion.id)
                .where(DocumentVersion.document_id == document_id)
                .order_by(DocumentVersion.version_number.desc())
                .limit(1)
            )
            if latest is not None:
                latest_by_document[document_id] = latest
    grouped: dict[str, list[EvidenceView]] = {}
    for row in rows:
        grouped.setdefault(row.statement_id, []).append(
            EvidenceView(
                id=row.id,
                document_id=row.document_id,
                document_version_id=row.document_version_id,
                page_number=row.page_number,
                relevance=row.relevance,
                note=row.note,
                superseded=latest_by_document.get(row.document_id) != row.document_version_id,
            )
        )
    return grouped


def _session_view(db: DbDependency, session: InterviewSession) -> SessionView:
    question_count = len(
        db.scalars(
            select(InterviewQuestion.id).where(InterviewQuestion.session_id == session.id)
        ).all()
    )
    statements = db.scalars(
        select(InterviewStatement).where(InterviewStatement.session_id == session.id)
    ).all()
    threads = {row.thread_id for row in statements}
    return SessionView(
        id=session.id,
        matter_id=session.matter_id,
        regime=session.regime,
        title=session.title,
        status=session.status,
        created_by_id=session.created_by_id,
        created_at=session.created_at,
        question_count=question_count,
        statement_count=len(threads),
    )


@router.get("", response_model=list[SessionView])
def list_sessions(matter_id: str, db: DbDependency, user: CurrentUser) -> list[SessionView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    sessions = db.scalars(
        select(InterviewSession)
        .where(InterviewSession.matter_id == matter_id)
        .order_by(InterviewSession.created_at)
    ).all()
    return [_session_view(db, session) for session in sessions]


@router.post("", response_model=SessionDetail, status_code=status.HTTP_201_CREATED)
def create_session(
    matter_id: str,
    payload: SessionCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> SessionDetail:
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_WRITE)
    template = questionnaires()[payload.regime]
    session = InterviewSession(
        matter_id=matter_id,
        regime=payload.regime,
        title=payload.title,
        created_by_id=user.id,
    )
    db.add(session)
    db.flush()
    for position, prompt in enumerate(template, start=1):
        db.add(
            InterviewQuestion(
                session_id=session.id,
                code=prompt["code"],
                category=prompt["category"],
                prompt=prompt["prompt"],
                position=position,
            )
        )
    _audit(
        db,
        user,
        matter_id,
        "interview.created",
        "interview_session",
        session.id,
        {"regime": payload.regime, "questions": len(template)},
    )
    db.commit()
    return get_session(matter_id, session.id, db, user)


@router.get("/{session_id}", response_model=SessionDetail)
def get_session(
    matter_id: str, session_id: str, db: DbDependency, user: CurrentUser
) -> SessionDetail:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    session = _session(db, matter_id, session_id)
    questions = db.scalars(
        select(InterviewQuestion)
        .where(InterviewQuestion.session_id == session.id)
        .order_by(InterviewQuestion.position)
    ).all()
    rows = db.scalars(
        select(InterviewStatement)
        .where(InterviewStatement.session_id == session.id)
        .order_by(InterviewStatement.created_at, InterviewStatement.version)
    ).all()
    latest: dict[str, InterviewStatement] = {}
    for row in rows:
        current = latest.get(row.thread_id)
        if current is None or row.version > current.version:
            latest[row.thread_id] = row
    counts = _version_counts(db, session.id)
    evidence = _evidence(db, [row.id for row in latest.values()])
    return SessionDetail(
        session=_session_view(db, session),
        questions=[
            QuestionView(
                id=item.id,
                code=item.code,
                category=item.category,
                prompt=item.prompt,
                position=item.position,
                origin=item.origin,
                rationale=item.rationale,
                rules_version=item.rules_version,
            )
            for item in questions
        ],
        statements=[
            StatementView(
                id=row.id,
                thread_id=row.thread_id,
                version=row.version,
                kind=row.kind,
                authority=row.authority,
                text=row.text,
                supplied_by=row.supplied_by,
                recorded_by_id=row.recorded_by_id,
                question_code=row.question_code,
                contradicts_thread_id=row.contradicts_thread_id,
                correction_reason=row.correction_reason,
                review_status=row.review_status,
                reviewed_by_id=row.reviewed_by_id,
                reviewed_at=row.reviewed_at,
                review_note=row.review_note,
                created_at=row.created_at,
                version_count=counts.get(row.thread_id, 1),
                evidence=evidence.get(row.id, []),
            )
            for row in sorted(latest.values(), key=lambda item: item.created_at)
        ],
    )


@router.post(
    "/{session_id}/statements",
    response_model=StatementView,
    status_code=status.HTTP_201_CREATED,
)
def add_statement(
    matter_id: str,
    session_id: str,
    payload: StatementCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> StatementView:
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_WRITE)
    session = _session(db, matter_id, session_id)
    if payload.question_code is not None:
        question = db.scalar(
            select(InterviewQuestion).where(
                InterviewQuestion.session_id == session.id,
                InterviewQuestion.code == payload.question_code,
            )
        )
        if question is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown questionnaire code")
    if payload.contradicts_thread_id is not None:
        target = db.scalar(
            select(InterviewStatement).where(
                InterviewStatement.session_id == session.id,
                InterviewStatement.thread_id == payload.contradicts_thread_id,
            )
        )
        if target is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown statement to contradict"
            )
    authority = AUTHORITY_BY_KIND[payload.kind]
    if authority in FORBIDDEN_AUTHORITY:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "A statement cannot verify itself"
        )
    statement = InterviewStatement(
        matter_id=matter_id,
        session_id=session.id,
        thread_id=str(uuid4()),
        version=1,
        kind=payload.kind,
        authority=authority,
        text=payload.text.strip(),
        supplied_by=payload.supplied_by,
        recorded_by_id=user.id,
        question_code=payload.question_code,
        contradicts_thread_id=payload.contradicts_thread_id,
    )
    db.add(statement)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "interview.statement_recorded",
        "interview_statement",
        statement.id,
        {"session": session.id, "kind": payload.kind, "authority": authority},
    )
    db.commit()
    return _statement_view(db, statement)


def _statement_view(db: DbDependency, statement: InterviewStatement) -> StatementView:
    counts = _version_counts(db, statement.session_id)
    return StatementView(
        id=statement.id,
        thread_id=statement.thread_id,
        version=statement.version,
        kind=statement.kind,
        authority=statement.authority,
        text=statement.text,
        supplied_by=statement.supplied_by,
        recorded_by_id=statement.recorded_by_id,
        question_code=statement.question_code,
        contradicts_thread_id=statement.contradicts_thread_id,
        correction_reason=statement.correction_reason,
        review_status=statement.review_status,
        reviewed_by_id=statement.reviewed_by_id,
        reviewed_at=statement.reviewed_at,
        review_note=statement.review_note,
        created_at=statement.created_at,
        version_count=counts.get(statement.thread_id, 1),
        evidence=_evidence(db, [statement.id]).get(statement.id, []),
    )


@router.post(
    "/{session_id}/statements/{thread_id}/corrections",
    response_model=StatementView,
    status_code=status.HTTP_201_CREATED,
)
def correct_statement(
    matter_id: str,
    session_id: str,
    thread_id: str,
    payload: CorrectionCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> StatementView:
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_WRITE)
    session = _session(db, matter_id, session_id)
    rows = db.scalars(
        select(InterviewStatement)
        .where(
            InterviewStatement.session_id == session.id,
            InterviewStatement.thread_id == thread_id,
        )
        .order_by(InterviewStatement.version.desc())
    ).all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found")
    latest = rows[0]
    correction = InterviewStatement(
        matter_id=matter_id,
        session_id=session.id,
        thread_id=thread_id,
        version=latest.version + 1,
        supersedes_id=latest.id,
        kind=latest.kind,
        authority=latest.authority,
        text=payload.text.strip(),
        supplied_by=latest.supplied_by,
        recorded_by_id=user.id,
        correction_reason=payload.reason.strip(),
        question_code=latest.question_code,
        contradicts_thread_id=latest.contradicts_thread_id,
        review_status="unreviewed",
    )
    db.add(correction)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Someone recorded a correction first"
        ) from exc
    _audit(
        db,
        user,
        matter_id,
        "interview.statement_corrected",
        "interview_statement",
        correction.id,
        {"session": session.id, "thread": thread_id, "version": correction.version},
    )
    db.commit()
    return _statement_view(db, correction)


@router.get("/{session_id}/statements/{thread_id}/history", response_model=list[StatementView])
def statement_history(
    matter_id: str, session_id: str, thread_id: str, db: DbDependency, user: CurrentUser
) -> list[StatementView]:
    require_matter_access(db, user, matter_id, MatterAction.AUDIT_READ)
    session = _session(db, matter_id, session_id)
    rows = db.scalars(
        select(InterviewStatement)
        .where(
            InterviewStatement.session_id == session.id,
            InterviewStatement.thread_id == thread_id,
        )
        .order_by(InterviewStatement.version)
    ).all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found")
    return [_statement_view(db, row) for row in rows]


@router.post(
    "/{session_id}/statements/{thread_id}/evidence",
    response_model=EvidenceView,
    status_code=status.HTTP_201_CREATED,
)
def link_evidence(
    matter_id: str,
    session_id: str,
    thread_id: str,
    payload: EvidenceCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> EvidenceView:
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_WRITE)
    session = _session(db, matter_id, session_id)
    statement = db.scalar(
        select(InterviewStatement)
        .where(
            InterviewStatement.session_id == session.id,
            InterviewStatement.thread_id == thread_id,
        )
        .order_by(InterviewStatement.version.desc())
    )
    if statement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found")
    document = db.scalar(
        select(Document).where(
            Document.id == payload.document_id,
            Document.matter_id == matter_id,
        )
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found in this matter")
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == payload.document_version_id,
            DocumentVersion.document_id == document.id,
        )
    )
    if version is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown document version")
    link = StatementEvidence(
        statement_id=statement.id,
        document_id=document.id,
        document_version_id=version.id,
        page_number=payload.page_number,
        relevance=payload.relevance,
        note=payload.note,
        added_by_id=user.id,
    )
    db.add(link)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "interview.evidence_linked",
        "statement_evidence",
        link.id,
        {
            "statement": statement.id,
            "document": document.id,
            "version": version.version_number,
            "page": payload.page_number,
            "relevance": payload.relevance,
        },
    )
    db.commit()
    return EvidenceView(
        id=link.id,
        document_id=document.id,
        document_version_id=version.id,
        page_number=link.page_number,
        relevance=link.relevance,
        note=link.note,
        superseded=False,
    )


class StatusUpdate(BaseModel):
    status: Literal["planned", "in_progress", "completed"]


@router.post("/{session_id}/status", response_model=SessionView)
def set_session_status(
    matter_id: str,
    session_id: str,
    payload: StatusUpdate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> SessionView:
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_WRITE)
    session = _session(db, matter_id, session_id)
    session.status = payload.status
    _audit(
        db,
        user,
        matter_id,
        "interview.status_changed",
        "interview_session",
        session.id,
        {"status": payload.status},
    )
    db.commit()
    return _session_view(db, session)


class StatementReview(BaseModel):
    status: Literal[
        "unreviewed",
        "supported",
        "contradicted",
        "needs_clarification",
        "accepted",
        "rejected",
    ]
    note: str | None = Field(default=None, max_length=4000)


@router.post("/{session_id}/statements/{thread_id}/review", response_model=StatementView)
def review_statement(
    matter_id: str,
    session_id: str,
    thread_id: str,
    payload: StatementReview,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> StatementView:
    """A review note never rewrites the client's words. It sits beside them."""
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review a statement. "
            "Matter ownership alone is not enough.",
        )
    session = _session(db, matter_id, session_id)
    statement = db.scalar(
        select(InterviewStatement)
        .where(
            InterviewStatement.session_id == session.id,
            InterviewStatement.thread_id == thread_id,
        )
        .order_by(InterviewStatement.version.desc())
        .limit(1)
    )
    if statement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found")
    if payload.status == "needs_clarification" and not (payload.note or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Say what needs clarification")
    statement.review_status = payload.status
    statement.reviewed_by_id = user.id
    statement.reviewed_at = datetime.now(UTC)
    statement.review_note = payload.note
    _audit(
        db,
        user,
        matter_id,
        "interview.statement_reviewed",
        "interview_statement",
        statement.id,
        {"session": session.id, "thread": thread_id, "status": payload.status},
    )
    db.commit()
    return _statement_view(db, statement)


class SuggestionView(BaseModel):
    rule_id: str
    code: str
    category: str
    prompt: str
    rationale: str
    origin: str
    statutory_pointer: str | None


class SuggestionResult(BaseModel):
    rules_version: str
    provider: str
    suggestions: list[SuggestionView]


def _suggestion_context(db: DbDependency, session: InterviewSession) -> InterviewContext:
    allegations = db.scalars(
        select(MatterAllegation).where(MatterAllegation.matter_id == session.matter_id)
    ).all()
    statements = db.scalars(
        select(InterviewStatement).where(InterviewStatement.session_id == session.id)
    ).all()
    questions = db.scalars(
        select(InterviewQuestion.code).where(InterviewQuestion.session_id == session.id)
    ).all()
    done = db.scalars(
        select(MatterChecklistItem.item_id).where(
            MatterChecklistItem.matter_id == session.matter_id,
            MatterChecklistItem.status.in_({"done", "not_applicable"}),
        )
    ).all()
    documents = db.scalars(select(Document.id).where(Document.matter_id == session.matter_id)).all()
    missing = sum(1 for row in statements if row.kind == "missing_document")
    contradictions = sum(1 for row in statements if row.contradicts_thread_id)
    return InterviewContext(
        regime=session.regime,
        allegation_count=len(allegations),
        provisions=tuple(row.provision for row in allegations if row.provision),
        max_amount=max((row.amount or 0.0 for row in allegations), default=0.0),
        missing_documents=missing,
        contradictions=contradictions,
        statement_kinds=frozenset(row.kind for row in statements),
        document_count=len(documents),
        checklist_done=frozenset(done),
        asked_codes=frozenset(questions),
    )


@router.get("/{session_id}/suggestions", response_model=SuggestionResult)
def get_suggestions(
    matter_id: str,
    session_id: str,
    db: DbDependency,
    user: CurrentUser,
    provider: str = "deterministic",
) -> SuggestionResult:
    """Additional investigation questions, each with the signal that caused it.

    The deterministic provider is the only active one. A future NVIDIA NIM
    provider is exposed for inspection and stays closed, so no matter text
    leaves this machine.
    """
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    session = _session(db, matter_id, session_id)
    if provider != "deterministic":
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            f"Provider {provider!r} is not enabled. " + str(external_provider_status()["reason"]),
        )
    context = _suggestion_context(db, session)
    suggestions = suggest_questions(context)
    return SuggestionResult(
        rules_version=rules_version(),
        provider="deterministic",
        suggestions=[
            SuggestionView(
                rule_id=item.rule_id,
                code=item.code,
                category=item.category,
                prompt=item.prompt,
                rationale=item.rationale,
                origin=item.origin,
                statutory_pointer=item.statutory_pointer,
            )
            for item in suggestions
        ],
    )


class QuestionCreate(BaseModel):
    code: str = Field(min_length=3, max_length=80)
    category: str = Field(min_length=2, max_length=40)
    prompt: str = Field(min_length=5, max_length=4000)
    rationale: str | None = Field(default=None, max_length=2000)
    origin: Literal["adaptive_rule", "advocate"] = "adaptive_rule"


@router.post(
    "/{session_id}/questions", response_model=QuestionView, status_code=status.HTTP_201_CREATED
)
def add_question(
    matter_id: str,
    session_id: str,
    payload: QuestionCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> QuestionView:
    require_matter_access(db, user, matter_id, MatterAction.INTERVIEW_WRITE)
    session = _session(db, matter_id, session_id)
    exists = db.scalar(
        select(InterviewQuestion.id).where(
            InterviewQuestion.session_id == session.id,
            InterviewQuestion.code == payload.code,
        )
    )
    if exists is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This question is already in the session")
    # An adaptive question is bound to the exact rule file version that produced it.
    bound_version: str | None = None
    if payload.origin == "adaptive_rule":
        if payload.code not in known_rule_codes():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "An adaptive question must come from the current rule set",
            )
        bound_version = rules_version()
    last = db.scalar(
        select(InterviewQuestion.position)
        .where(InterviewQuestion.session_id == session.id)
        .order_by(InterviewQuestion.position.desc())
        .limit(1)
    )
    question = InterviewQuestion(
        session_id=session.id,
        code=payload.code,
        category=payload.category,
        prompt=payload.prompt,
        position=(last or 0) + 1,
        origin=payload.origin,
        rationale=payload.rationale,
        rules_version=bound_version,
    )
    db.add(question)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "interview.question_added",
        "interview_question",
        question.id,
        {"session": session.id, "code": payload.code, "origin": payload.origin},
    )
    db.commit()
    return QuestionView(
        id=question.id,
        code=question.code,
        category=question.category,
        prompt=question.prompt,
        position=question.position,
        origin=question.origin,
        rationale=question.rationale,
        rules_version=question.rules_version,
    )
