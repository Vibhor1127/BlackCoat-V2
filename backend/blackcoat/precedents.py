"""Judicial decisions attached to governed legal sources.

A decision is not a citation string. It is a record tied to one exact source
version, with its court, bench, date, questions, reasoning and treatment. A
decision is never created as verified: a reviewer must approve it against the
acquired document. Synthetic decisions exist for tests and are labelled; they
can never be approved as authority.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .models import (
    AuditEvent,
    DecisionTreatment,
    JudicialDecision,
    LegalSource,
    LegalSourceVersion,
    UserRole,
)

router = APIRouter(prefix="/legal/decisions", tags=["judicial-decisions"])

TREATMENTS = {
    "unknown",
    "followed",
    "distinguished",
    "overruled",
    "stayed",
    "affirmed",
    "reversed",
    "referred",
}


class DecisionCreate(BaseModel):
    source_id: str = Field(min_length=1, max_length=36)
    source_version_id: str = Field(min_length=1, max_length=36)
    case_name: str = Field(min_length=3, max_length=400)
    court: str = Field(min_length=2, max_length=200)
    bench: str = Field(default="", max_length=300)
    judgment_date: datetime | None = None
    citation: str = Field(default="", max_length=400)
    jurisdiction: str = Field(default="", max_length=120)
    outcome: str = Field(default="", max_length=20000)
    ratio_decidendi: str = Field(default="", max_length=20000)
    questions_of_law: str = Field(default="", max_length=20000)
    material_facts: str = Field(default="", max_length=20000)
    synthetic: bool = False


class TreatmentCreate(BaseModel):
    treatment: Literal[
        "unknown",
        "followed",
        "distinguished",
        "overruled",
        "stayed",
        "affirmed",
        "reversed",
        "referred",
    ]
    note: str = Field(min_length=10, max_length=8000)
    treated_by_decision_id: str | None = Field(default=None, max_length=36)


class TreatmentView(BaseModel):
    id: str
    treatment: str
    note: str
    treated_by_decision_id: str | None
    created_at: datetime


class DecisionView(BaseModel):
    id: str
    source_id: str
    source_version_id: str
    source_title: str
    version_label: str
    case_name: str
    court: str
    bench: str
    judgment_date: datetime | None
    citation: str
    jurisdiction: str
    outcome: str
    ratio_decidendi: str
    questions_of_law: str
    material_facts: str
    synthetic: bool
    verification_state: str
    professional_review_state: str
    reviewed_at: datetime | None
    treatments: list[TreatmentView]
    created_at: datetime


class ReviewRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(min_length=10, max_length=4000)


def _audit(
    db: DbDependency,
    user: CurrentUser,
    event_type: str,
    subject_id: str,
    detail: dict[str, object],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            subject_type="judicial_decision",
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":"), default=str),
        )
    )


def _view(db: DbDependency, row: JudicialDecision) -> DecisionView:
    source = db.get(LegalSource, row.source_id)
    version = db.get(LegalSourceVersion, row.source_version_id)
    treatments = db.scalars(
        select(DecisionTreatment)
        .where(DecisionTreatment.decision_id == row.id)
        .order_by(DecisionTreatment.created_at)
    ).all()
    return DecisionView(
        id=row.id,
        source_id=row.source_id,
        source_version_id=row.source_version_id,
        source_title=source.title if source else "",
        version_label=version.version_label if version else "",
        case_name=row.case_name,
        court=row.court,
        bench=row.bench,
        judgment_date=row.judgment_date,
        citation=row.citation,
        jurisdiction=row.jurisdiction,
        outcome=row.outcome,
        ratio_decidendi=row.ratio_decidendi,
        questions_of_law=row.questions_of_law,
        material_facts=row.material_facts,
        synthetic=row.synthetic,
        verification_state=row.verification_state,
        professional_review_state=row.professional_review_state,
        reviewed_at=row.reviewed_at,
        treatments=[
            TreatmentView(
                id=item.id,
                treatment=item.treatment,
                note=item.note,
                treated_by_decision_id=item.treated_by_decision_id,
                created_at=item.created_at,
            )
            for item in treatments
        ],
        created_at=row.created_at,
    )


@router.get("", response_model=list[DecisionView])
def list_decisions(db: DbDependency, user: CurrentUser) -> list[DecisionView]:
    rows = db.scalars(
        select(JudicialDecision).order_by(
            JudicialDecision.judgment_date.desc().nullslast(),
            JudicialDecision.case_name,
        )
    ).all()
    return [_view(db, row) for row in rows]


@router.get("/{decision_id}", response_model=DecisionView)
def get_decision(decision_id: str, db: DbDependency, user: CurrentUser) -> DecisionView:
    row = db.get(JudicialDecision, decision_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Decision not found")
    return _view(db, row)


@router.post("", response_model=DecisionView, status_code=status.HTTP_201_CREATED)
def record_decision(
    payload: DecisionCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> DecisionView:
    source = db.get(LegalSource, payload.source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Governed source not found")
    if source.source_type != "judgment":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A judicial decision needs a governed source of type judgment",
        )
    if not source.reuse_allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The source does not permit reuse, so its text cannot be stored as a decision record",
        )
    version = db.scalar(
        select(LegalSourceVersion).where(
            LegalSourceVersion.id == payload.source_version_id,
            LegalSourceVersion.source_id == source.id,
        )
    )
    if version is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown source version")
    row = JudicialDecision(
        source_id=source.id,
        source_version_id=version.id,
        case_name=payload.case_name.strip(),
        court=payload.court.strip(),
        bench=payload.bench,
        judgment_date=payload.judgment_date,
        citation=payload.citation,
        jurisdiction=payload.jurisdiction or source.jurisdiction,
        outcome=payload.outcome,
        ratio_decidendi=payload.ratio_decidendi,
        questions_of_law=payload.questions_of_law,
        material_facts=payload.material_facts,
        synthetic=payload.synthetic,
        verification_state="unverified",
        professional_review_state="pending",
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        "precedent.recorded",
        row.id,
        {"source": source.id, "version": version.version_label, "synthetic": row.synthetic},
    )
    db.commit()
    return _view(db, row)


@router.post(
    "/{decision_id}/treatments",
    response_model=DecisionView,
    status_code=status.HTTP_201_CREATED,
)
def add_treatment(
    decision_id: str,
    payload: TreatmentCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> DecisionView:
    row = db.get(JudicialDecision, decision_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Decision not found")
    if payload.treated_by_decision_id:
        later = db.get(JudicialDecision, payload.treated_by_decision_id)
        if later is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown later decision")
    db.add(
        DecisionTreatment(
            decision_id=row.id,
            treatment=payload.treatment,
            note=payload.note,
            treated_by_decision_id=payload.treated_by_decision_id,
            created_by_id=user.id,
        )
    )
    _audit(
        db,
        user,
        "precedent.treatment_recorded",
        row.id,
        {"treatment": payload.treatment},
    )
    db.commit()
    return _view(db, row)


@router.post("/{decision_id}/review", response_model=DecisionView)
def review_decision(
    decision_id: str,
    payload: ReviewRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> DecisionView:
    """Only an administrator may confirm a precedent, and never a synthetic one."""
    if user.role != UserRole.ADMIN:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Precedent review is limited to the system administrator in this milestone",
        )
    row = db.get(JudicialDecision, decision_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Decision not found")
    if row.synthetic:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A synthetic scenario can never be approved as a legal precedent",
        )
    version = db.get(LegalSourceVersion, row.source_version_id)
    if version is None or version.verification_state not in (
        "source_authentic",
        "professionally_verified",
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Judgment source is quarantined or has not passed authenticity verification",
        )
    row.professional_review_state = payload.decision
    row.verification_state = (
        "professionally_reviewed" if payload.decision == "approved" else "rejected"
    )
    row.reviewed_by_id = user.id
    row.reviewed_at = datetime.now(UTC)
    _audit(
        db,
        user,
        "precedent.reviewed",
        row.id,
        {"decision": payload.decision, "note": payload.note},
    )
    db.commit()
    return _view(db, row)
