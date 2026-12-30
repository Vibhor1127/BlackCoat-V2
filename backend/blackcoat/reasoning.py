"""Governed legal authority, statutory conditions, arguments and validity checks.

Every authority reference points at one exact source version and one existing
passage. Citation identity, applicability and evidential support are reported
separately, and a link keeps the state it was created in while the read path
re-checks the source.

The argument graph is relational, not a graph database:

    fact -> evidence -> legal issue -> statutory condition ->
    applicable authority -> argument -> counterargument -> remedy

A condition is satisfied, not satisfied, disputed, unknown or not applicable.
No condition is decided by the system, and no validity check is turned into a
declaration that a proceeding is void.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .citations import verify_citation
from .legal_versions import version_applicability
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    AuthorityAssessment,
    Document,
    DocumentVersion,
    GroundDetail,
    GroundRemedyLink,
    InvestigationFinding,
    LegalArgument,
    LegalAuthorityLink,
    LegalCondition,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    ReconciliationItem,
    ValidityCheck,
)
from .permissions import MatterAction
from .workflow import invalidate_approvals

router = APIRouter(prefix="/matters/{matter_id}/investigation", tags=["legal-reasoning"])

VALIDITY_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "professional" / "legal_validity_checks.json"
)
CONDITION_STATES = {"satisfied", "not_satisfied", "disputed", "unknown", "not_applicable"}
VALIDITY_STATES = {
    "not_examined",
    "confirmed_defect",
    "potential_objection",
    "verified_requirement",
    "unresolved_interpretation",
    "advocate_approved",
    "no_defect_found",
}
AUTHORITY_TYPES = {
    "statute",
    "rule",
    "notification",
    "circular",
    "amendment",
    "judgment",
    "schedule",
    "proviso",
    "explanation",
}
LINK_ROLES = {"supports", "contradicts", "distinguishes", "neutral"}
ASSESSMENT_ROLES = {
    "supporting",
    "adverse",
    "distinguishable",
    "binding",
    "persuasive",
    "unresolved",
}
ARGUMENT_STATES = {"potential", "verified", "advocate_approved"}


def _audit(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, object],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type=subject_type,
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":"), default=str),
        )
    )


def _invalidate_argument_approval(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    argument_id: str,
    reason: str,
) -> int:
    """Withdraw an active argument approval while keeping its history for audit."""
    rows = db.scalars(
        select(LegalArgument)
        .where(
            LegalArgument.id == argument_id,
            LegalArgument.matter_id == matter_id,
            LegalArgument.status.in_(("verified", "advocate_approved")),
        )
        .with_for_update()
    ).all()
    for row in rows:
        previous = row.status
        row.status = "potential"
        _audit(
            db,
            user,
            matter_id,
            "reasoning.argument_approval_invalidated",
            "legal_argument",
            row.id,
            {"previous_status": previous, "reason": reason},
        )
    return len(rows)


def _finding(db: DbDependency, matter_id: str, finding_id: str) -> InvestigationFinding:
    row = db.scalar(
        select(InvestigationFinding).where(
            InvestigationFinding.id == finding_id,
            InvestigationFinding.matter_id == matter_id,
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Finding not found")
    return row


def validity_catalogue() -> list[dict[str, str]]:
    payload = json.loads(VALIDITY_PATH.read_text(encoding="utf-8"))
    if payload.get("authority") != "professional_experience":
        raise RuntimeError("validity checks must declare professional_experience authority")
    checks = payload.get("checks") or []
    if len(checks) != 11:
        raise RuntimeError(f"validity framework has {len(checks)} checks; 11 are required")
    return checks


class AuthorityCreate(BaseModel):
    subject_type: Literal["finding", "condition", "argument"]
    subject_id: str = Field(min_length=1, max_length=36)
    passage_id: str | None = Field(default=None, max_length=36)
    citation: str | None = Field(default=None, max_length=500)
    as_of: date | None = None
    link_role: Literal["supports", "contradicts", "distinguishes", "neutral"] = "supports"
    note: str | None = Field(default=None, max_length=4000)


class AuthorityView(BaseModel):
    id: str
    subject_type: str
    subject_id: str
    source_id: str
    source_title: str
    source_version_id: str
    version_label: str
    passage_id: str | None
    citation: str
    canonical_citation: str
    authority_type: str
    anchor: str | None
    page_number: int | None
    paragraph_number: int | None
    jurisdiction: str
    effective_from: datetime | None
    effective_to: datetime | None
    applicability_state: str
    current_applicability: str
    verification_state: str
    professional_review_state: str
    passage_exists: bool
    passage_text: str | None
    link_role: str
    note: str | None
    created_at: datetime


def _subject_exists(db: DbDependency, matter_id: str, subject_type: str, subject_id: str) -> None:
    if subject_type == "finding":
        _finding(db, matter_id, subject_id)
        return
    if subject_type == "condition":
        row = db.scalar(
            select(LegalCondition).where(
                LegalCondition.id == subject_id, LegalCondition.matter_id == matter_id
            )
        )
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Condition not found")
        return
    row = db.scalar(
        select(LegalArgument).where(
            LegalArgument.id == subject_id, LegalArgument.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Argument not found")


def _link_view(db: DbDependency, link: LegalAuthorityLink) -> AuthorityView:
    source = db.get(LegalSource, link.source_id)
    version = db.get(LegalSourceVersion, link.source_version_id)
    passage = db.get(LegalPassage, link.passage_id) if link.passage_id else None
    current = (
        version_applicability(version, datetime.now(UTC)) if version is not None else "unknown"
    )
    return AuthorityView(
        id=link.id,
        subject_type=link.subject_type,
        subject_id=link.subject_id,
        source_id=link.source_id,
        source_title=source.title if source else "",
        source_version_id=link.source_version_id,
        version_label=version.version_label if version else "",
        passage_id=link.passage_id,
        citation=link.citation,
        canonical_citation=link.canonical_citation,
        authority_type=link.authority_type,
        anchor=link.anchor,
        page_number=link.page_number,
        paragraph_number=link.paragraph_number,
        jurisdiction=link.jurisdiction,
        effective_from=link.effective_from,
        effective_to=link.effective_to,
        applicability_state=link.applicability_state,
        current_applicability=current,
        verification_state=link.verification_state,
        professional_review_state=link.professional_review_state,
        passage_exists=passage is not None,
        passage_text=passage.text if passage else None,
        link_role=link.link_role,
        note=link.note,
        created_at=link.created_at,
    )


@router.get("/authorities", response_model=list[AuthorityView])
def list_authorities(
    matter_id: str,
    db: DbDependency,
    user: CurrentUser,
    subject_type: str | None = None,
    subject_id: str | None = None,
) -> list[AuthorityView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    statement = select(LegalAuthorityLink).where(LegalAuthorityLink.matter_id == matter_id)
    if subject_type:
        statement = statement.where(LegalAuthorityLink.subject_type == subject_type)
    if subject_id:
        statement = statement.where(LegalAuthorityLink.subject_id == subject_id)
    rows = db.scalars(statement.order_by(LegalAuthorityLink.created_at)).all()
    return [_link_view(db, row) for row in rows]


@router.post("/authorities", response_model=AuthorityView, status_code=status.HTTP_201_CREATED)
def link_authority(
    matter_id: str,
    payload: AuthorityCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> AuthorityView:
    """Attach a governed passage. A citation that has no passage is refused."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    _subject_exists(db, matter_id, payload.subject_type, payload.subject_id)
    if (payload.passage_id is None) == (payload.citation is None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Give either a governed passage id or a citation, not both",
        )
    if payload.passage_id:
        passage = db.get(LegalPassage, payload.passage_id)
        if passage is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "No governed passage has this id; the reference is not verified",
            )
        version = db.get(LegalSourceVersion, passage.source_version_id)
        source = db.get(LegalSource, version.source_id) if version else None
        if version is None or source is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Passage has no governed version")
        check_status = "authenticated"
        canonical = source.citation
    else:
        check = verify_citation(db, payload.citation or "", as_of=payload.as_of)
        if check.passage_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"Citation cannot be used as authority: {check.status}. {check.reason}",
            )
        passage = db.get(LegalPassage, check.passage_id)
        version = db.get(LegalSourceVersion, check.version_id) if check.version_id else None
        source = db.get(LegalSource, check.source_id) if check.source_id else None
        if passage is None or version is None or source is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Citation passage no longer exists")
        check_status = check.status
        canonical = check.canonical
    authority_type = source.source_type if source.source_type in AUTHORITY_TYPES else "statute"
    applicability = version_applicability(version, datetime.now(UTC))
    link = LegalAuthorityLink(
        matter_id=matter_id,
        subject_type=payload.subject_type,
        subject_id=payload.subject_id,
        source_id=source.id,
        source_version_id=version.id,
        passage_id=passage.id,
        citation=source.citation or passage.citation,
        canonical_citation=canonical,
        authority_type=authority_type,
        anchor=passage.anchor,
        page_number=passage.page_number,
        paragraph_number=passage.paragraph_number,
        jurisdiction=source.jurisdiction,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        applicability_state=applicability,
        verification_state=(
            "professionally_verified"
            if check_status == "professionally_verified"
            else "source_authentic"
        ),
        professional_review_state=version.professional_review_state,
        link_role=payload.link_role,
        note=payload.note,
        created_by_id=user.id,
    )
    db.add(link)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.authority_linked",
        "legal_authority_link",
        link.id,
        {
            "subject_type": payload.subject_type,
            "subject_id": payload.subject_id,
            "passage": passage.id,
            "version": version.version_label,
            "role": payload.link_role,
        },
    )
    invalidate_approvals(
        db,
        matter_id,
        "A governed authority was linked after the approval",
        user.id,
        subject_type=payload.subject_type,
        subject_id=payload.subject_id,
        broad=payload.link_role == "contradicts",
    )
    if payload.subject_type == "argument" and payload.link_role == "contradicts":
        _invalidate_argument_approval(
            db,
            user,
            matter_id,
            payload.subject_id,
            "A contrary authority was linked after the argument review",
        )
    db.commit()
    return _link_view(db, link)


class AssessmentCreate(BaseModel):
    role: Literal[
        "supporting",
        "adverse",
        "distinguishable",
        "binding",
        "persuasive",
        "unresolved",
    ] = "unresolved"
    binding_state: Literal["binding", "persuasive", "unknown"] = "unknown"
    similar_facts: str | None = Field(default=None, max_length=8000)
    differing_facts: str | None = Field(default=None, max_length=8000)
    statutory_version: str | None = Field(default=None, max_length=120)
    passage_supports: bool | None = None
    treatment_known: bool = False
    note: str | None = Field(default=None, max_length=8000)
    confirm: bool = False


class AssessmentView(BaseModel):
    id: str
    authority_link_id: str
    role: str
    binding_state: str
    similar_facts: str | None
    differing_facts: str | None
    statutory_version: str | None
    passage_supports: bool | None
    treatment_known: bool
    note: str | None
    confirmed_by_id: str | None
    created_at: datetime


def _assessment_view(row: AuthorityAssessment) -> AssessmentView:
    return AssessmentView(
        id=row.id,
        authority_link_id=row.authority_link_id,
        role=row.role,
        binding_state=row.binding_state,
        similar_facts=row.similar_facts,
        differing_facts=row.differing_facts,
        statutory_version=row.statutory_version,
        passage_supports=row.passage_supports,
        treatment_known=row.treatment_known,
        note=row.note,
        confirmed_by_id=row.reviewed_by_id,
        created_at=row.created_at,
    )


@router.get("/authorities/{link_id}/assessments", response_model=list[AssessmentView])
def list_assessments(
    matter_id: str, link_id: str, db: DbDependency, user: CurrentUser
) -> list[AssessmentView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    link = db.scalar(
        select(LegalAuthorityLink).where(
            LegalAuthorityLink.id == link_id, LegalAuthorityLink.matter_id == matter_id
        )
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Authority link not found")
    rows = db.scalars(
        select(AuthorityAssessment)
        .where(AuthorityAssessment.authority_link_id == link_id)
        .order_by(AuthorityAssessment.created_at)
    ).all()
    return [_assessment_view(row) for row in rows]


@router.post(
    "/authorities/{link_id}/assessments",
    response_model=AssessmentView,
    status_code=status.HTTP_201_CREATED,
)
def assess_authority(
    matter_id: str,
    link_id: str,
    payload: AssessmentCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> AssessmentView:
    """Record how one authority relates to one issue. Facts alike is not facts identical."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    link = db.scalar(
        select(LegalAuthorityLink).where(
            LegalAuthorityLink.id == link_id, LegalAuthorityLink.matter_id == matter_id
        )
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Authority link not found")
    if payload.confirm and not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to confirm an authority assessment",
        )
    if (
        payload.role in {"distinguishable", "adverse"}
        and not (payload.differing_facts or "").strip()
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Say which material facts differ before treating an authority as "
            "distinguishable or adverse",
        )
    assessment = AuthorityAssessment(
        authority_link_id=link.id,
        matter_id=matter_id,
        issue_finding_id=link.subject_id if link.subject_type == "finding" else None,
        role=payload.role,
        binding_state=payload.binding_state,
        similar_facts=payload.similar_facts,
        differing_facts=payload.differing_facts,
        statutory_version=payload.statutory_version,
        passage_supports=payload.passage_supports,
        treatment_known=payload.treatment_known,
        note=payload.note,
        reviewed_by_id=user.id if payload.confirm else None,
        reviewed_at=datetime.now(UTC) if payload.confirm else None,
        created_by_id=user.id,
    )
    db.add(assessment)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.authority_assessed",
        "authority_assessment",
        assessment.id,
        {"link": link.id, "role": payload.role, "binding": payload.binding_state},
    )
    if link.subject_type == "argument" and payload.role in {"adverse", "distinguishable"}:
        invalidate_approvals(
            db,
            matter_id,
            "An adverse or distinguishable authority assessment was recorded",
            user.id,
            broad=True,
        )
        _invalidate_argument_approval(
            db,
            user,
            matter_id,
            link.subject_id,
            "An adverse or distinguishable authority assessment was recorded",
        )
    db.commit()
    return _assessment_view(assessment)


class ConditionCreate(BaseModel):
    issue_finding_id: str = Field(min_length=1, max_length=36)
    code: str = Field(min_length=2, max_length=80)
    statement: str = Field(min_length=10, max_length=8000)
    status: Literal["satisfied", "not_satisfied", "disputed", "unknown", "not_applicable"] = (
        "unknown"
    )
    authority_link_id: str | None = Field(default=None, max_length=36)
    evidence_finding_id: str | None = Field(default=None, max_length=36)
    note: str | None = Field(default=None, max_length=4000)


class ConditionUpdate(BaseModel):
    status: Literal["satisfied", "not_satisfied", "disputed", "unknown", "not_applicable"]
    note: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=1)


class ConditionReview(BaseModel):
    note: str = Field(min_length=10, max_length=4000)


class ConditionView(BaseModel):
    id: str
    issue_finding_id: str
    code: str
    statement: str
    status: str
    authority_link_id: str | None
    evidence_finding_id: str | None
    note: str | None
    version: int
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime


def _condition_view(row: LegalCondition) -> ConditionView:
    return ConditionView(
        id=row.id,
        issue_finding_id=row.issue_finding_id,
        code=row.code,
        statement=row.statement,
        status=row.status,
        authority_link_id=row.authority_link_id,
        evidence_finding_id=row.evidence_finding_id,
        note=row.note,
        version=row.version,
        reviewed_by_id=row.reviewed_by_id,
        reviewed_at=row.reviewed_at,
        review_note=row.review_note,
        created_at=row.created_at,
    )


@router.get("/conditions", response_model=list[ConditionView])
def list_conditions(matter_id: str, db: DbDependency, user: CurrentUser) -> list[ConditionView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(LegalCondition)
        .where(LegalCondition.matter_id == matter_id)
        .order_by(LegalCondition.created_at)
    ).all()
    return [_condition_view(row) for row in rows]


def _require_condition_support(db: DbDependency, payload: ConditionCreate) -> None:
    if payload.status in {"satisfied", "not_satisfied"} and not (
        payload.evidence_finding_id or payload.authority_link_id
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A decided condition needs linked evidence or a governed authority",
        )
    if payload.status == "disputed" and not (payload.note or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Say what is disputed")


@router.post("/conditions", response_model=ConditionView, status_code=status.HTTP_201_CREATED)
def add_condition(
    matter_id: str,
    payload: ConditionCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ConditionView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    issue = _finding(db, matter_id, payload.issue_finding_id)
    if issue.kind != "legal_issue":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A statutory condition belongs to a recorded legal issue",
        )
    if payload.evidence_finding_id:
        evidence = _finding(db, matter_id, payload.evidence_finding_id)
        if evidence.allegation_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "Evidence finding is not in this matter"
            )
    if payload.authority_link_id:
        link = db.scalar(
            select(LegalAuthorityLink).where(
                LegalAuthorityLink.id == payload.authority_link_id,
                LegalAuthorityLink.matter_id == matter_id,
            )
        )
        if link is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Authority link not found")
    _require_condition_support(db, payload)
    row = LegalCondition(
        matter_id=matter_id,
        issue_finding_id=issue.id,
        code=payload.code,
        statement=payload.statement,
        status=payload.status,
        authority_link_id=payload.authority_link_id,
        evidence_finding_id=payload.evidence_finding_id,
        note=payload.note,
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.condition_recorded",
        "legal_condition",
        row.id,
        {"issue": issue.id, "code": payload.code, "status": payload.status},
    )
    db.commit()
    return _condition_view(row)


@router.post("/conditions/{condition_id}", response_model=ConditionView)
def update_condition(
    matter_id: str,
    condition_id: str,
    payload: ConditionUpdate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ConditionView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    row = db.scalar(
        select(LegalCondition).where(
            LegalCondition.id == condition_id, LegalCondition.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Condition not found")
    if payload.expected_version is not None and payload.expected_version != row.version:
        raise HTTPException(status.HTTP_409_CONFLICT, "This condition changed since you loaded it")
    if payload.status in {"satisfied", "not_satisfied"} and not (
        row.evidence_finding_id or row.authority_link_id
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A decided condition needs linked evidence or a governed authority",
        )
    if payload.status == "disputed" and not (payload.note or row.note or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Say what is disputed")
    row.status = payload.status
    if payload.note is not None:
        row.note = payload.note
    row.version += 1
    _audit(
        db,
        user,
        matter_id,
        "reasoning.condition_updated",
        "legal_condition",
        row.id,
        {"status": payload.status, "version": row.version},
    )
    invalidate_approvals(
        db,
        matter_id,
        "A statutory condition changed after the approval",
        user.id,
        subject_type="condition",
        subject_id=row.id,
        broad=payload.status in {"not_satisfied", "disputed"},
    )
    db.commit()
    return _condition_view(row)


@router.post("/conditions/{condition_id}/review", response_model=ConditionView)
def review_condition(
    matter_id: str,
    condition_id: str,
    payload: ConditionReview,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ConditionView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review a statutory condition",
        )
    row = db.scalar(
        select(LegalCondition).where(
            LegalCondition.id == condition_id, LegalCondition.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Condition not found")
    row.reviewed_by_id = user.id
    row.reviewed_at = datetime.now(UTC)
    row.review_note = payload.note
    _audit(
        db,
        user,
        matter_id,
        "reasoning.condition_reviewed",
        "legal_condition",
        row.id,
        {"status": row.status},
    )
    db.commit()
    return _condition_view(row)


class ArgumentCreate(BaseModel):
    ground_finding_id: str = Field(min_length=1, max_length=36)
    kind: Literal["argument", "counterargument"] = "argument"
    text: str = Field(min_length=10, max_length=20000)
    basis: str | None = Field(default=None, max_length=8000)


ADVERSE_STATUSES = {
    "adverse_assessed",
    "none_found_documented",
    "coverage_insufficient",
    "unresolved",
}


class ArgumentReview(BaseModel):
    status: Literal["verified", "advocate_approved"]
    note: str = Field(min_length=10, max_length=4000)
    adverse_authority_status: Literal[
        "adverse_assessed",
        "none_found_documented",
        "coverage_insufficient",
        "unresolved",
    ]
    adverse_authority_note: str = Field(min_length=10, max_length=4000)
    jurisdiction_note: str | None = Field(default=None, max_length=4000)


VERIFICATION_LABELS = {
    "citation_identity": "Citation identity",
    "passage_authenticity": "Passage authenticity",
    "proposition_support": "Proposition support",
    "statutory_applicability": "Statutory applicability",
    "temporal_applicability": "Temporal applicability",
    "jurisdictional_applicability": "Jurisdictional applicability",
    "factual_similarity": "Factual similarity",
    "adverse_authority": "Adverse authority",
    "professional_approval": "Professional approval",
}


def _jurisdiction_tokens(value: str) -> set[str]:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in value.upper())
    return {word for word in cleaned.split() if len(word) >= 3}


def _argument_verification(
    db: DbDependency,
    matter_id: str,
    argument: LegalArgument,
    *,
    adverse_status: str | None = None,
    adverse_note: str | None = None,
    jurisdiction_note: str | None = None,
    approving: bool = False,
) -> list[dict[str, str]]:
    """Evaluate the nine independent dimensions from stored records.

    A supporting link alone satisfies only citation identity. Each other
    dimension is derived from the passage, the version, the matter and the
    recorded assessments, or from the professional review attestation.
    """
    links = db.scalars(
        select(LegalAuthorityLink).where(
            LegalAuthorityLink.matter_id == matter_id,
            LegalAuthorityLink.subject_type == "argument",
            LegalAuthorityLink.subject_id == argument.id,
        )
    ).all()
    supporting = [link for link in links if link.link_role == "supports"]
    assessments = (
        db.scalars(
            select(AuthorityAssessment).where(
                AuthorityAssessment.matter_id == matter_id,
                AuthorityAssessment.authority_link_id.in_([link.id for link in supporting]),
            )
        ).all()
        if supporting
        else []
    )
    passages: list[tuple[LegalAuthorityLink, LegalPassage | None]] = [
        (link, db.get(LegalPassage, link.passage_id) if link.passage_id else None)
        for link in supporting
    ]
    versions = {
        link.id: db.get(LegalSourceVersion, link.source_version_id)
        if link.source_version_id
        else None
        for link in supporting
    }
    dimensions: list[dict[str, str]] = []

    def add(key: str, state: str, detail: str) -> None:
        dimensions.append(
            {"key": key, "label": VERIFICATION_LABELS[key], "state": state, "detail": detail}
        )

    if not supporting:
        add("citation_identity", "missing", "No governed supporting authority link exists.")
    elif any(
        not link.citation or not link.canonical_citation or not link.passage_id
        for link in supporting
    ):
        add(
            "citation_identity",
            "failed",
            "A supporting link has no exact governed citation and passage.",
        )
    else:
        add(
            "citation_identity",
            "met",
            f"{len(supporting)} supporting citation(s) resolve to one passage.",
        )

    if not supporting:
        add("passage_authenticity", "missing", "No passage to verify.")
    elif any(
        passage is None or not passage.source_verified or not passage.source_authenticated
        for _, passage in passages
    ):
        add(
            "passage_authenticity",
            "failed",
            "A supporting passage is missing or not source-authenticated.",
        )
    else:
        add("passage_authenticity", "met", "Every supporting passage is source-verified.")

    supporting_assessments = [row for row in assessments if row.role in {"supporting", "binding"}]
    if any(row.passage_supports is True for row in supporting_assessments):
        add(
            "proposition_support",
            "met",
            "A recorded assessment states that the passage supports the proposition.",
        )
    elif assessments:
        add(
            "proposition_support",
            "failed",
            "No recorded assessment states that the passage supports the proposition.",
        )
    else:
        add(
            "proposition_support",
            "missing",
            "Record an authority assessment stating passage support.",
        )

    if not supporting:
        add("statutory_applicability", "missing", "No authority link to check.")
    elif any(link.applicability_state != "current" for link in supporting):
        add(
            "statutory_applicability",
            "failed",
            "A supporting version was not current when it was linked.",
        )
    else:
        add("statutory_applicability", "met", "Every supporting version was current at link time.")

    if not supporting:
        add("temporal_applicability", "missing", "No authority link to check.")
    else:
        now_states = {
            link.id: (
                version_applicability(version, datetime.now(UTC))
                if version is not None
                else "unknown"
            )
            for link in supporting
            for version in [versions.get(link.id)]
        }
        if any(state != "current" for state in now_states.values()):
            add(
                "temporal_applicability",
                "failed",
                "A supporting version is no longer current today.",
            )
        else:
            add("temporal_applicability", "met", "Every supporting version is current today.")

    matter = db.get(Matter, matter_id)
    matter_tokens = _jurisdiction_tokens(matter.jurisdiction if matter else "")
    if not supporting:
        add("jurisdictional_applicability", "missing", "No authority link to check.")
    elif any(not link.jurisdiction.strip() for link in supporting):
        add(
            "jurisdictional_applicability",
            "unresolved",
            "A supporting source states no jurisdiction.",
        )
    elif any(
        _jurisdiction_tokens(link.jurisdiction) & matter_tokens
        or "INDIA" in link.jurisdiction.upper()
        or "INDIA" in (matter.jurisdiction if matter else "").upper()
        for link in supporting
    ):
        add(
            "jurisdictional_applicability",
            "met",
            "The source jurisdiction covers the matter jurisdiction.",
        )
    elif jurisdiction_note and len(jurisdiction_note.strip()) >= 10:
        add(
            "jurisdictional_applicability",
            "met",
            "Applicability confirmed in the professional review note.",
        )
    else:
        add(
            "jurisdictional_applicability",
            "unresolved",
            "The source jurisdiction differs from the matter; add a written jurisdiction note.",
        )

    if any((row.similar_facts or "").strip() for row in assessments):
        add("factual_similarity", "met", "A recorded assessment compares the material facts.")
    else:
        add(
            "factual_similarity",
            "missing",
            "Record the similar material facts in an authority assessment.",
        )

    has_contrary = any(link.link_role == "contradicts" for link in links)
    if has_contrary and adverse_status != "adverse_assessed":
        add(
            "adverse_authority",
            "unresolved",
            "A contrary authority is linked; assess it in writing before verification.",
        )
    elif (
        adverse_status in {"adverse_assessed", "none_found_documented"}
        and len((adverse_note or "").strip()) >= 10
    ):
        detail = (
            "Adverse authority was assessed with a written note."
            if adverse_status == "adverse_assessed"
            else "A documented search found no adverse authority; this is not proof of none."
        )
        add("adverse_authority", "met", detail)
    elif adverse_status in ADVERSE_STATUSES:
        add(
            "adverse_authority",
            "unresolved",
            "Adverse authority coverage is insufficient or unresolved.",
        )
    else:
        add(
            "adverse_authority",
            "missing",
            "State the adverse-authority result and give a written note.",
        )

    if approving or (argument.reviewed_by_id and argument.review_note):
        add(
            "professional_approval",
            "met",
            "A holder of professional authority recorded the review.",
        )
    else:
        add("professional_approval", "missing", "A professional review is required.")
    return dimensions


class ArgumentView(BaseModel):
    id: str
    ground_finding_id: str
    kind: str
    text: str
    status: str
    basis: str | None
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    authority_count: int
    created_at: datetime


def _argument_view(db: DbDependency, row: LegalArgument) -> ArgumentView:
    count = len(
        db.scalars(
            select(LegalAuthorityLink.id).where(
                LegalAuthorityLink.subject_type == "argument",
                LegalAuthorityLink.subject_id == row.id,
            )
        ).all()
    )
    return ArgumentView(
        id=row.id,
        ground_finding_id=row.ground_finding_id,
        kind=row.kind,
        text=row.text,
        status=row.status,
        basis=row.basis,
        reviewed_by_id=row.reviewed_by_id,
        reviewed_at=row.reviewed_at,
        review_note=row.review_note,
        authority_count=count,
        created_at=row.created_at,
    )


@router.get("/arguments", response_model=list[ArgumentView])
def list_arguments(matter_id: str, db: DbDependency, user: CurrentUser) -> list[ArgumentView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(LegalArgument)
        .where(LegalArgument.matter_id == matter_id)
        .order_by(LegalArgument.created_at)
    ).all()
    return [_argument_view(db, row) for row in rows]


@router.post("/arguments", response_model=ArgumentView, status_code=status.HTTP_201_CREATED)
def add_argument(
    matter_id: str,
    payload: ArgumentCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ArgumentView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    ground = _finding(db, matter_id, payload.ground_finding_id)
    if ground.kind not in {"potential_ground", "remedy"}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "An argument belongs to a recorded ground or remedy",
        )
    row = LegalArgument(
        matter_id=matter_id,
        ground_finding_id=ground.id,
        kind=payload.kind,
        text=payload.text,
        status="potential",
        basis=payload.basis,
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.argument_recorded",
        "legal_argument",
        row.id,
        {"ground": ground.id, "kind": payload.kind},
    )
    db.commit()
    return _argument_view(db, row)


@router.post("/arguments/{argument_id}/review", response_model=ArgumentView)
def review_argument(
    matter_id: str,
    argument_id: str,
    payload: ArgumentReview,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ArgumentView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to approve an argument",
        )
    # Serialise with authority links and other material changes: the same
    # matter row is locked before the contrary-authority check and held to commit.
    db.scalar(select(Matter).where(Matter.id == matter_id).with_for_update())
    row = db.scalar(
        select(LegalArgument).where(
            LegalArgument.id == argument_id, LegalArgument.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Argument not found")
    if row.kind == "counterargument" and payload.status == "advocate_approved":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A counterargument is answered, not approved as the office case",
        )
    dimensions = _argument_verification(
        db,
        matter_id,
        row,
        adverse_status=payload.adverse_authority_status,
        adverse_note=payload.adverse_authority_note,
        jurisdiction_note=payload.jurisdiction_note,
        approving=True,
    )
    blocking = [row for row in dimensions if row["state"] != "met"]
    if blocking:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An argument is not verified until every dimension is met: "
            + ", ".join(f"{item['key']} ({item['state']})" for item in blocking),
        )
    snapshot = {
        "dimensions": dimensions,
        "adverse_authority_status": payload.adverse_authority_status,
        "adverse_authority_note": payload.adverse_authority_note,
        "jurisdiction_note": payload.jurisdiction_note,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    row.status = payload.status
    row.reviewed_by_id = user.id
    row.reviewed_at = datetime.now(UTC)
    row.review_note = payload.note
    row.verification_json = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    _audit(
        db,
        user,
        matter_id,
        "reasoning.argument_reviewed",
        "legal_argument",
        row.id,
        {
            "status": payload.status,
            "adverse_authority_status": payload.adverse_authority_status,
            "dimensions": {item["key"]: item["state"] for item in dimensions},
        },
    )
    db.commit()
    return _argument_view(db, row)


class ArgumentVerificationView(BaseModel):
    argument_id: str
    status: str
    dimensions: list[dict[str, str]]
    blocking_reasons: list[str]
    ready_for_verification: bool
    snapshot_current: bool | None
    notice: str


@router.get("/arguments/{argument_id}/verification", response_model=ArgumentVerificationView)
def argument_verification(
    matter_id: str,
    argument_id: str,
    db: DbDependency,
    user: CurrentUser,
) -> ArgumentVerificationView:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    row = db.scalar(
        select(LegalArgument).where(
            LegalArgument.id == argument_id, LegalArgument.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Argument not found")
    snapshot = json.loads(row.verification_json) if row.verification_json else {}
    dimensions = _argument_verification(
        db,
        matter_id,
        row,
        adverse_status=snapshot.get("adverse_authority_status"),
        adverse_note=snapshot.get("adverse_authority_note"),
        jurisdiction_note=snapshot.get("jurisdiction_note"),
    )
    blocking = [f"{item['key']} ({item['state']})" for item in dimensions if item["state"] != "met"]
    snapshot_current: bool | None = None
    if row.status in {"verified", "advocate_approved"}:
        snapshot_current = not blocking
    return ArgumentVerificationView(
        argument_id=row.id,
        status=row.status,
        dimensions=dimensions,
        blocking_reasons=blocking,
        ready_for_verification=not blocking,
        snapshot_current=snapshot_current,
        notice=(
            "Citation identity, passage authenticity, proposition support, statutory and temporal "
            "applicability, jurisdiction, factual similarity, adverse authority and professional "
            "approval are checked separately. A supporting citation alone is not verification."
        ),
    )


class ValidityUpdate(BaseModel):
    status: Literal[
        "not_examined",
        "confirmed_defect",
        "potential_objection",
        "verified_requirement",
        "unresolved_interpretation",
        "advocate_approved",
        "no_defect_found",
    ]
    finding: str = Field(default="", max_length=20000)
    document_id: str | None = Field(default=None, max_length=36)
    document_version_id: str | None = Field(default=None, max_length=36)
    page_number: int | None = Field(default=None, ge=1, le=20000)
    authority_link_id: str | None = Field(default=None, max_length=36)
    note: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=1)


class ValidityView(BaseModel):
    check_code: str
    title: str
    category: str
    question: str
    required_evidence: list[str]
    status: str
    finding: str
    document_id: str | None
    document_version_id: str | None
    page_number: int | None
    authority_link_id: str | None
    note: str | None
    version: int
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    updated_at: datetime | None


def _validity_row(db: DbDependency, matter_id: str, code: str) -> ValidityCheck | None:
    return db.scalar(
        select(ValidityCheck).where(
            ValidityCheck.matter_id == matter_id, ValidityCheck.check_code == code
        )
    )


def _validity_view(row: ValidityCheck | None, check: dict[str, str]) -> ValidityView:
    return ValidityView(
        check_code=check["code"],
        title=check["title"],
        category=check["category"],
        question=check["question"],
        required_evidence=list(check.get("required_evidence") or []),
        status=row.status if row else "not_examined",
        finding=row.finding if row else "",
        document_id=row.document_id if row else None,
        document_version_id=row.document_version_id if row else None,
        page_number=row.page_number if row else None,
        authority_link_id=row.authority_link_id if row else None,
        note=row.note if row else None,
        version=row.version if row else 0,
        reviewed_by_id=row.reviewed_by_id if row else None,
        reviewed_at=row.reviewed_at if row else None,
        review_note=row.review_note if row else None,
        updated_at=row.created_at if row else None,
    )


@router.get("/validity", response_model=list[ValidityView])
def list_validity(matter_id: str, db: DbDependency, user: CurrentUser) -> list[ValidityView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return [
        _validity_view(_validity_row(db, matter_id, check["code"]), check)
        for check in validity_catalogue()
    ]


@router.post("/validity/{check_code}", response_model=ValidityView)
def update_validity(
    matter_id: str,
    check_code: str,
    payload: ValidityUpdate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ValidityView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    check = next((item for item in validity_catalogue() if item["code"] == check_code), None)
    if check is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown validity check")
    if payload.status == "advocate_approved" and not has_professional_authority(
        db, user, matter_id
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to approve a validity conclusion",
        )
    if (
        payload.status in {"confirmed_defect", "no_defect_found"}
        and len(payload.finding.strip()) < 10
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Record what was examined before stating this conclusion",
        )
    if payload.status in {"confirmed_defect", "potential_objection"} and not (
        payload.document_version_id or payload.authority_link_id
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A defect needs the exact document version or governed authority it rests on",
        )
    if payload.document_id or payload.document_version_id:
        if not (payload.document_id and payload.document_version_id):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Name both the document and the exact version",
            )
        document = db.scalar(
            select(Document).where(
                Document.id == payload.document_id, Document.matter_id == matter_id
            )
        )
        version = db.scalar(
            select(DocumentVersion).where(
                DocumentVersion.id == payload.document_version_id,
                DocumentVersion.document_id == payload.document_id,
            )
        )
        if document is None or version is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Document version not found")
    if payload.authority_link_id:
        link = db.scalar(
            select(LegalAuthorityLink).where(
                LegalAuthorityLink.id == payload.authority_link_id,
                LegalAuthorityLink.matter_id == matter_id,
            )
        )
        if link is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Authority link not found")
    row = _validity_row(db, matter_id, check_code)
    if row is not None and payload.expected_version is not None:
        if payload.expected_version != row.version:
            raise HTTPException(status.HTTP_409_CONFLICT, "This check changed since you loaded it")
    if row is None:
        row = ValidityCheck(
            matter_id=matter_id,
            check_code=check_code,
            status=payload.status,
            finding=payload.finding,
            document_id=payload.document_id,
            document_version_id=payload.document_version_id,
            page_number=payload.page_number,
            authority_link_id=payload.authority_link_id,
            note=payload.note,
            version=1,
            created_by_id=user.id,
        )
        db.add(row)
    else:
        row.status = payload.status
        row.finding = payload.finding
        row.document_id = payload.document_id
        row.document_version_id = payload.document_version_id
        row.page_number = payload.page_number
        row.authority_link_id = payload.authority_link_id
        row.note = payload.note
        row.version += 1
    if payload.status == "advocate_approved":
        row.reviewed_by_id = user.id
        row.reviewed_at = datetime.now(UTC)
        row.review_note = payload.note
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.validity_recorded",
        "validity_check",
        row.id,
        {"check": check_code, "status": payload.status, "category": check["category"]},
    )
    invalidate_approvals(
        db,
        matter_id,
        f"Validity check {check_code} changed after the approval",
        user.id,
        subject_type="validity",
        subject_id=row.id,
        broad=payload.status == "confirmed_defect",
    )
    db.commit()
    return _validity_view(row, check)


class GroundDetailPayload(BaseModel):
    material_facts: str = Field(default="", max_length=20000)
    defect: str = Field(default="", max_length=20000)
    distinguishing_factors: str = Field(default="", max_length=8000)
    missing_information: str = Field(default="", max_length=8000)
    proposed_argument: str = Field(default="", max_length=20000)


class GroundView(BaseModel):
    finding_id: str
    text: str
    review_state: str
    material_facts: str
    defect: str
    distinguishing_factors: str
    missing_information: str
    proposed_argument: str
    version: int
    authorities_supporting: int
    authorities_adverse: int
    conditions_open: int
    remedies: list[dict[str, str]]
    arguments: list[dict[str, str]]


@router.get("/grounds", response_model=list[GroundView])
def list_grounds(matter_id: str, db: DbDependency, user: CurrentUser) -> list[GroundView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    findings = db.scalars(
        select(InvestigationFinding)
        .where(
            InvestigationFinding.matter_id == matter_id,
            InvestigationFinding.kind == "potential_ground",
        )
        .order_by(InvestigationFinding.created_at)
    ).all()
    views: list[GroundView] = []
    for ground in findings:
        detail = db.scalar(select(GroundDetail).where(GroundDetail.finding_id == ground.id))
        links = db.scalars(
            select(LegalAuthorityLink).where(
                LegalAuthorityLink.subject_type == "finding",
                LegalAuthorityLink.subject_id == ground.id,
            )
        ).all()
        assessments = db.scalars(
            select(AuthorityAssessment).where(
                AuthorityAssessment.matter_id == matter_id,
                AuthorityAssessment.issue_finding_id == ground.allegation_id,
            )
        ).all()
        del assessments
        remedies = db.scalars(
            select(GroundRemedyLink).where(GroundRemedyLink.ground_finding_id == ground.id)
        ).all()
        arguments = db.scalars(
            select(LegalArgument).where(LegalArgument.ground_finding_id == ground.id)
        ).all()
        conditions = db.scalars(
            select(LegalCondition).where(
                LegalCondition.matter_id == matter_id,
                LegalCondition.status.in_({"unknown", "disputed"}),
            )
        ).all()
        views.append(
            GroundView(
                finding_id=ground.id,
                text=ground.text,
                review_state=ground.review_state,
                material_facts=detail.material_facts if detail else "",
                defect=detail.defect if detail else "",
                distinguishing_factors=detail.distinguishing_factors if detail else "",
                missing_information=detail.missing_information if detail else "",
                proposed_argument=detail.proposed_argument if detail else "",
                version=detail.version if detail else 0,
                authorities_supporting=sum(1 for link in links if link.link_role == "supports"),
                authorities_adverse=sum(
                    1 for link in links if link.link_role in {"contradicts", "distinguishes"}
                ),
                conditions_open=len(conditions),
                remedies=[
                    {"remedy_finding_id": link.remedy_finding_id, "note": link.note or ""}
                    for link in remedies
                ],
                arguments=[
                    {"id": row.id, "kind": row.kind, "status": row.status} for row in arguments
                ],
            )
        )
    return views


@router.post("/grounds/{finding_id}/details", response_model=GroundView)
def save_ground_detail(
    matter_id: str,
    finding_id: str,
    payload: GroundDetailPayload,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> GroundView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    ground = _finding(db, matter_id, finding_id)
    if ground.kind != "potential_ground":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Ground details belong to a recorded potential ground",
        )
    row = db.scalar(select(GroundDetail).where(GroundDetail.finding_id == ground.id))
    if row is None:
        row = GroundDetail(
            matter_id=matter_id,
            finding_id=ground.id,
            material_facts=payload.material_facts,
            defect=payload.defect,
            distinguishing_factors=payload.distinguishing_factors,
            missing_information=payload.missing_information,
            proposed_argument=payload.proposed_argument,
            updated_by_id=user.id,
        )
        db.add(row)
    else:
        row.material_facts = payload.material_facts
        row.defect = payload.defect
        row.distinguishing_factors = payload.distinguishing_factors
        row.missing_information = payload.missing_information
        row.proposed_argument = payload.proposed_argument
        row.updated_by_id = user.id
        row.version += 1
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.ground_detail_saved",
        "ground_detail",
        row.id,
        {"ground": ground.id, "version": row.version},
    )
    db.commit()
    return next(view for view in list_grounds(matter_id, db, user) if view.finding_id == ground.id)


class RemedyLinkPayload(BaseModel):
    remedy_finding_id: str = Field(min_length=1, max_length=36)
    note: str | None = Field(default=None, max_length=4000)


@router.post("/grounds/{finding_id}/remedies", response_model=GroundView)
def link_ground_remedy(
    matter_id: str,
    finding_id: str,
    payload: RemedyLinkPayload,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> GroundView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    ground = _finding(db, matter_id, finding_id)
    remedy = _finding(db, matter_id, payload.remedy_finding_id)
    if ground.kind != "potential_ground" or remedy.kind != "remedy":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Link one recorded ground to one recorded remedy",
        )
    existing = db.scalar(
        select(GroundRemedyLink).where(
            GroundRemedyLink.ground_finding_id == ground.id,
            GroundRemedyLink.remedy_finding_id == remedy.id,
        )
    )
    if existing is None:
        db.add(
            GroundRemedyLink(
                matter_id=matter_id,
                ground_finding_id=ground.id,
                remedy_finding_id=remedy.id,
                note=payload.note,
                created_by_id=user.id,
            )
        )
        db.flush()
        _audit(
            db,
            user,
            matter_id,
            "reasoning.ground_remedy_linked",
            "ground_remedy_link",
            ground.id,
            {"ground": ground.id, "remedy": remedy.id},
        )
        db.commit()
    return next(view for view in list_grounds(matter_id, db, user) if view.finding_id == ground.id)


class ReconciliationCreate(BaseModel):
    regime: Literal["gst", "income_tax"] = "gst"
    financial_year: str = Field(default="", max_length=20)
    tax_period: str = Field(default="", max_length=40)
    tax_head: str = Field(default="", max_length=20)
    transaction_reference: str = Field(default="", max_length=120)
    invoice_reference: str = Field(default="", max_length=120)
    return_entry_reference: str = Field(default="", max_length=120)
    bank_entry_reference: str = Field(default="", max_length=120)
    demand_amount: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    disputed_amount: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    discrepancy: str = Field(default="", max_length=8000)


class ReconciliationView(BaseModel):
    id: str
    regime: str
    financial_year: str
    tax_period: str
    tax_head: str
    transaction_reference: str
    invoice_reference: str
    return_entry_reference: str
    bank_entry_reference: str
    demand_amount: str | None
    disputed_amount: str | None
    admitted_amount: str | None
    discrepancy: str
    status: str
    created_at: datetime


def _reconciliation_view(row: ReconciliationItem) -> ReconciliationView:
    def money(value: Decimal | None) -> str | None:
        return None if value is None else f"{value:.2f}"

    return ReconciliationView(
        id=row.id,
        regime=row.regime,
        financial_year=row.financial_year,
        tax_period=row.tax_period,
        tax_head=row.tax_head,
        transaction_reference=row.transaction_reference,
        invoice_reference=row.invoice_reference,
        return_entry_reference=row.return_entry_reference,
        bank_entry_reference=row.bank_entry_reference,
        demand_amount=money(row.demand_amount),
        disputed_amount=money(row.disputed_amount),
        admitted_amount=money(row.admitted_amount),
        discrepancy=row.discrepancy,
        status=row.status,
        created_at=row.created_at,
    )


@router.get("/reconciliation", response_model=list[ReconciliationView])
def list_reconciliation(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[ReconciliationView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(ReconciliationItem)
        .where(ReconciliationItem.matter_id == matter_id)
        .order_by(ReconciliationItem.tax_period, ReconciliationItem.created_at)
    ).all()
    return [_reconciliation_view(row) for row in rows]


@router.post(
    "/reconciliation", response_model=ReconciliationView, status_code=status.HTTP_201_CREATED
)
def add_reconciliation_item(
    matter_id: str,
    payload: ReconciliationCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ReconciliationView:
    """A disputed amount is never recorded as an admitted liability."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    row = ReconciliationItem(
        matter_id=matter_id,
        regime=payload.regime,
        financial_year=payload.financial_year,
        tax_period=payload.tax_period,
        tax_head=payload.tax_head,
        transaction_reference=payload.transaction_reference,
        invoice_reference=payload.invoice_reference,
        return_entry_reference=payload.return_entry_reference,
        bank_entry_reference=payload.bank_entry_reference,
        demand_amount=payload.demand_amount,
        disputed_amount=payload.disputed_amount,
        admitted_amount=None,
        discrepancy=payload.discrepancy,
        status="unresolved",
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "reasoning.reconciliation_item_added",
        "reconciliation_item",
        row.id,
        {"tax_period": row.tax_period, "tax_head": row.tax_head},
    )
    db.commit()
    return _reconciliation_view(row)


@router.get("/reconciliation/summary")
def reconciliation_summary(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> dict[str, object]:
    """Exact decimal totals. A demand is not an admitted liability."""
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(ReconciliationItem).where(ReconciliationItem.matter_id == matter_id)
    ).all()
    periods: dict[str, dict[str, Decimal]] = {}
    for row in rows:
        key = row.tax_period or "unspecified"
        bucket = periods.setdefault(key, {"demand": Decimal("0"), "disputed": Decimal("0")})
        bucket["demand"] += row.demand_amount or Decimal("0")
        bucket["disputed"] += row.disputed_amount or Decimal("0")
    return {
        "periods": [
            {
                "tax_period": key,
                "demand_total": f"{value['demand']:.2f}",
                "disputed_total": f"{value['disputed']:.2f}",
                "admitted_total": "0.00",
            }
            for key, value in sorted(periods.items())
        ],
        "notice": (
            "Totals are prepared for reconciliation. A disputed amount is not an admitted "
            "liability, and no figure here replaces a professional computation."
        ),
    }
