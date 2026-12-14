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
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import require_matter_access
from .models import (
    AuditEvent,
    Document,
    DocumentVersion,
    InterviewQuestion,
    InterviewSession,
    InterviewStatement,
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
    "staff_preliminary_conclusion": "staff_observation",
    "contradiction": "unresolved_question",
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
