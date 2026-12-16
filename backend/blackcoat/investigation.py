"""Allegation-to-remedy intelligence, transaction bundles and point-wise review.

The chain is explicit. Each node states its own authority, and the authority of a
node is the authority of its kind:

    departmental allegation -> client explanation -> documentary evidence ->
    candidate fact -> reviewed fact -> legal issue -> potential ground -> remedy

Nothing here verifies itself. A reviewed fact appears only when an authorised
professional accepts a candidate fact that has evidence, and a review decision
is bound to the exact finding version and evidence set that was read. A material
change makes earlier decisions stale and withdraws live workflow approvals.

A document's existence is never treated as proof of a legal proposition, and no
relationship is inferred from a matching amount or date. Staff state every link.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    Document,
    DocumentVersion,
    EvidenceBundle,
    EvidenceBundleItem,
    FindingEvidence,
    FindingReview,
    InterviewStatement,
    InvestigationFinding,
    Matter,
    MatterAllegation,
)
from .permissions import MatterAction
from .workflow import invalidate_approvals

router = APIRouter(prefix="/matters/{matter_id}/investigation", tags=["investigation"])

KIND_ORDER = {
    "client_explanation": 1,
    "documentary_evidence": 2,
    "candidate_fact": 3,
    "reviewed_fact": 4,
    "legal_issue": 5,
    "potential_ground": 6,
    "remedy": 7,
}
KIND_AUTHORITY = {
    "client_explanation": "client_reported_fact",
    "documentary_evidence": "documentary_evidence",
    "candidate_fact": "candidate_fact",
    "reviewed_fact": "verified_fact",
    "legal_issue": "unresolved_question",
    "potential_ground": "staff_preliminary_conclusion",
    "remedy": "unresolved_question",
}
CREATABLE_KINDS = {kind for kind in KIND_ORDER if kind != "reviewed_fact"}
DECISIONS = {
    "accept",
    "reject",
    "correct",
    "request_evidence",
    "request_clarification",
    "request_research",
    "return_to_staff",
}
DECISION_STATE = {
    "reject": "rejected",
    "request_evidence": "needs_evidence",
    "request_clarification": "needs_clarification",
    "request_research": "needs_research",
    "return_to_staff": "returned",
}
BUNDLE_ITEM_TYPES = {
    "communication",
    "quotation",
    "purchase_order",
    "supplier_invoice",
    "bank_payment",
    "e_way_bill",
    "goods_receipt",
    "gstr_2a",
    "gstr_2b",
    "gstr_1",
    "gstr_3b",
    "supplier_amendment",
    "follow_up",
    "ledger",
    "loan_confirmation",
    "account_transfer",
    "refund",
    "investment_record",
    "return_of_income",
    "other_financial_record",
}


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


def _evidence_hash(finding: InvestigationFinding, evidence: list[FindingEvidence]) -> str:
    """The exact state a review decision was made on."""
    payload = {
        "finding_id": finding.id,
        "version": finding.version,
        "kind": finding.kind,
        "text": finding.text,
        "evidence": sorted(
            [row.document_version_id, row.page_number or 0, row.relevance] for row in evidence
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class AllegationCreate(BaseModel):
    reference: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=10, max_length=20000)
    provision: str = Field(default="", max_length=240)
    amount: float | None = Field(default=None, ge=0)
    tax_period: str | None = Field(default=None, max_length=60)
    document_id: str | None = Field(default=None, max_length=36)
    document_version_id: str | None = Field(default=None, max_length=36)
    page_number: int | None = Field(default=None, ge=1, le=20000)


class AllegationView(BaseModel):
    id: str
    reference: str
    text: str
    provision: str
    amount: float | None
    tax_period: str | None
    authority: str
    document_id: str | None
    document_version_id: str | None
    page_number: int | None
    created_by_id: str
    created_at: datetime


class EvidenceLink(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)
    document_version_id: str = Field(min_length=1, max_length=36)
    page_number: int | None = Field(default=None, ge=1, le=20000)
    relevance: Literal["supports", "contradicts", "missing"] = "supports"
    note: str | None = Field(default=None, max_length=2000)


class EvidenceLinkView(BaseModel):
    id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    relevance: str
    note: str | None
    superseded: bool


class FindingCreate(BaseModel):
    kind: Literal[
        "client_explanation",
        "documentary_evidence",
        "candidate_fact",
        "legal_issue",
        "potential_ground",
        "remedy",
    ]
    text: str = Field(default="", max_length=20000)
    allegation_id: str | None = Field(default=None, max_length=36)
    parent_id: str | None = Field(default=None, max_length=36)
    statement_id: str | None = Field(default=None, max_length=36)
    document_id: str | None = Field(default=None, max_length=36)
    document_version_id: str | None = Field(default=None, max_length=36)
    page_number: int | None = Field(default=None, ge=1, le=20000)


class ReviewView(BaseModel):
    id: str
    decision: str
    note: str | None
    corrected_text: str | None
    bound_finding_version: int
    reviewer_user_id: str
    created_at: datetime
    stale: bool


class FindingView(BaseModel):
    id: str
    allegation_id: str | None
    parent_id: str | None
    kind: str
    text: str
    authority: str
    review_state: str
    version: int
    statement_id: str | None
    document_id: str | None
    document_version_id: str | None
    page_number: int | None
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_by_id: str
    created_at: datetime
    evidence: list[EvidenceLinkView]
    reviews: list[ReviewView]
    stale: bool


class ReviewCreate(BaseModel):
    decision: Literal[
        "accept",
        "reject",
        "correct",
        "request_evidence",
        "request_clarification",
        "request_research",
        "return_to_staff",
    ]
    note: str = Field(min_length=10, max_length=4000)
    corrected_text: str | None = Field(default=None, max_length=20000)


AUTHORITY_LEVELS = {
    "staff_listed",
    "party_record",
    "third_party_record",
    "government_record",
    "statutory_filing",
    "bank_record",
    "unverified_copy",
}


class BundleCreate(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    regime: Literal["gst", "income_tax"] = "gst"
    transaction_reference: str = Field(default="", max_length=120)
    transaction_date: datetime | None = None
    narrative: str = Field(default="", max_length=8000)
    missing_documents: list[str] = Field(default_factory=list, max_length=50)
    contradictions: list[str] = Field(default_factory=list, max_length=50)


class BundleItemCreate(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)
    document_version_id: str = Field(min_length=1, max_length=36)
    page_number: int | None = Field(default=None, ge=1, le=20000)
    item_type: str = Field(min_length=3, max_length=60)
    occurred_on: datetime
    sequence: int = Field(default=0, ge=0, le=1000)
    authority_level: str = Field(default="staff_listed", max_length=40)
    note: str | None = Field(default=None, max_length=2000)


class BundleReviewCreate(BaseModel):
    decision: Literal["accepted", "changes_required", "rejected"]
    note: str = Field(min_length=5, max_length=8000)
    missing_documents: list[str] = Field(default_factory=list, max_length=50)
    contradictions: list[str] = Field(default_factory=list, max_length=50)


class BundleItemView(BaseModel):
    id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    item_type: str
    occurred_on: datetime
    sequence: int
    authority_level: str
    note: str | None


class BundleView(BaseModel):
    id: str
    matter_id: str
    annexure_reference: str
    title: str
    regime: str
    transaction_reference: str
    transaction_date: datetime | None
    narrative: str
    reviewer_decision: str
    reviewer_note: str | None
    missing_documents: list[str]
    contradictions: list[str]
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    created_at: datetime
    items: list[BundleItemView]


def _allegation(db: DbDependency, matter_id: str, allegation_id: str) -> MatterAllegation:
    row = db.scalar(
        select(MatterAllegation).where(
            MatterAllegation.id == allegation_id, MatterAllegation.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allegation not found")
    return row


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


def _document_version(
    db: DbDependency, matter_id: str, document_id: str, version_id: str
) -> tuple[Document, DocumentVersion]:
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.matter_id == matter_id)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found in this matter")
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id, DocumentVersion.document_id == document.id
        )
    )
    if version is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown document version")
    return document, version


def _evidence_views(db: DbDependency, finding_id: str) -> list[EvidenceLinkView]:
    rows = db.scalars(
        select(FindingEvidence)
        .where(FindingEvidence.finding_id == finding_id)
        .order_by(FindingEvidence.created_at)
    ).all()
    latest: dict[str, str] = {}
    for row in rows:
        if row.document_id in latest:
            continue
        newest = db.scalar(
            select(DocumentVersion.id)
            .where(DocumentVersion.document_id == row.document_id)
            .order_by(DocumentVersion.version_number.desc())
            .limit(1)
        )
        latest[row.document_id] = newest or ""
    return [
        EvidenceLinkView(
            id=row.id,
            document_id=row.document_id,
            document_version_id=row.document_version_id,
            page_number=row.page_number,
            relevance=row.relevance,
            note=row.note,
            superseded=latest.get(row.document_id) != row.document_version_id,
        )
        for row in rows
    ]


def _finding_view(db: DbDependency, finding: InvestigationFinding) -> FindingView:
    evidence = db.scalars(
        select(FindingEvidence).where(FindingEvidence.finding_id == finding.id)
    ).all()
    reviews = db.scalars(
        select(FindingReview)
        .where(FindingReview.finding_id == finding.id)
        .order_by(FindingReview.created_at)
    ).all()
    current = _evidence_hash(finding, evidence)
    return FindingView(
        id=finding.id,
        allegation_id=finding.allegation_id,
        parent_id=finding.parent_id,
        kind=finding.kind,
        text=finding.text,
        authority=finding.authority,
        review_state=finding.review_state,
        version=finding.version,
        statement_id=finding.statement_id,
        document_id=finding.document_id,
        document_version_id=finding.document_version_id,
        page_number=finding.page_number,
        reviewed_by_id=finding.reviewed_by_id,
        reviewed_at=finding.reviewed_at,
        review_note=finding.review_note,
        created_by_id=finding.created_by_id,
        created_at=finding.created_at,
        evidence=_evidence_views(db, finding.id),
        reviews=[
            ReviewView(
                id=row.id,
                decision=row.decision,
                note=row.note,
                corrected_text=row.corrected_text,
                bound_finding_version=row.bound_finding_version,
                reviewer_user_id=row.reviewer_user_id,
                created_at=row.created_at,
                stale=row.bound_hash != current,
            )
            for row in reviews
        ],
        stale=any(row.bound_hash != current for row in reviews),
    )


@router.get("/allegations", response_model=list[AllegationView])
def list_allegations(matter_id: str, db: DbDependency, user: CurrentUser) -> list[AllegationView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(MatterAllegation)
        .where(MatterAllegation.matter_id == matter_id)
        .order_by(MatterAllegation.created_at)
    ).all()
    return [
        AllegationView(
            id=row.id,
            reference=row.reference,
            text=row.text,
            provision=row.provision,
            amount=row.amount,
            tax_period=row.tax_period,
            authority=row.authority,
            document_id=row.document_id,
            document_version_id=row.document_version_id,
            page_number=row.page_number,
            created_by_id=row.created_by_id,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/allegations", response_model=AllegationView, status_code=status.HTTP_201_CREATED)
def record_allegation(
    matter_id: str,
    payload: AllegationCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> AllegationView:
    """Record what the department says. It stays an allegation, whatever it claims."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if (payload.document_id is None) != (payload.document_version_id is None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Name both the document and the exact version, or neither",
        )
    if payload.document_id and payload.document_version_id:
        _document_version(db, matter_id, payload.document_id, payload.document_version_id)
    if payload.page_number is not None and payload.document_version_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "A page needs an exact document version"
        )
    row = MatterAllegation(
        matter_id=matter_id,
        reference=payload.reference.strip(),
        text=payload.text.strip(),
        provision=payload.provision.strip(),
        amount=payload.amount,
        tax_period=payload.tax_period,
        authority="departmental_allegation",
        document_id=payload.document_id,
        document_version_id=payload.document_version_id,
        page_number=payload.page_number,
        created_by_id=user.id,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An allegation with this reference already exists"
        ) from exc
    _audit(
        db,
        user,
        matter_id,
        "investigation.allegation_recorded",
        "matter_allegation",
        row.id,
        {"reference": row.reference, "amount": row.amount, "provision": row.provision},
    )
    invalidate_approvals(
        db,
        matter_id,
        "A departmental allegation was recorded after the approval",
        user.id,
        broad=True,
    )
    db.commit()
    return list_allegations(matter_id, db, user)[-1]


class StatementRef(BaseModel):
    id: str
    session_id: str
    kind: str
    authority: str
    text: str
    created_at: datetime


@router.get("/statements", response_model=list[StatementRef])
def list_statement_versions(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[StatementRef]:
    """Latest version of every recorded statement, so a chain node can cite it."""
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(InterviewStatement)
        .where(InterviewStatement.matter_id == matter_id)
        .order_by(InterviewStatement.created_at)
    ).all()
    latest: dict[str, InterviewStatement] = {}
    for row in rows:
        current = latest.get(row.thread_id)
        if current is None or row.version > current.version:
            latest[row.thread_id] = row
    return [
        StatementRef(
            id=row.id,
            session_id=row.session_id,
            kind=row.kind,
            authority=row.authority,
            text=row.text,
            created_at=row.created_at,
        )
        for row in sorted(latest.values(), key=lambda item: item.created_at)
    ]


@router.get("/findings", response_model=list[FindingView])
def list_findings(matter_id: str, db: DbDependency, user: CurrentUser) -> list[FindingView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at)
    ).all()
    return [_finding_view(db, row) for row in rows]


@router.post("/findings", response_model=FindingView, status_code=status.HTTP_201_CREATED)
def add_finding(
    matter_id: str,
    payload: FindingCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> FindingView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if payload.kind not in CREATABLE_KINDS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A reviewed fact appears only when an advocate accepts a candidate fact",
        )
    if payload.kind in {"legal_issue", "potential_ground", "remedy"} and len(payload.text) < 10:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "State the issue, ground or remedy in full"
        )
    if payload.allegation_id is not None:
        allegation = _allegation(db, matter_id, payload.allegation_id)
    else:
        allegation = None
    parent = _finding(db, matter_id, payload.parent_id) if payload.parent_id else None
    rank = KIND_ORDER[payload.kind]

    if payload.kind == "client_explanation":
        if payload.statement_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A client explanation must point to a recorded statement version",
            )
        statement = db.scalar(
            select(InterviewStatement).where(
                InterviewStatement.id == payload.statement_id,
                InterviewStatement.matter_id == matter_id,
            )
        )
        if statement is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found in this matter")
        text = statement.text
        if allegation is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A client explanation must answer a recorded allegation",
            )
    else:
        statement = None
        text = payload.text.strip()
        # A document node is identified by its exact version, so it needs no prose.
        if payload.kind != "documentary_evidence" and len(text) < 10:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "State the finding in full")
        if payload.kind == "documentary_evidence" and not text:
            text = "Documentary record relied on for this allegation."

    if payload.kind == "documentary_evidence":
        if payload.document_id is None or payload.document_version_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Documentary evidence needs an exact document version",
            )
        _document_version(db, matter_id, payload.document_id, payload.document_version_id)

    if rank >= KIND_ORDER["legal_issue"]:
        # Legal reasoning must stand on an exact fact, never on a bare allegation.
        allowed_parents = {
            "legal_issue": {"candidate_fact", "reviewed_fact"},
            "potential_ground": {"legal_issue", "candidate_fact", "reviewed_fact"},
            "remedy": {"legal_issue", "potential_ground"},
        }[payload.kind]
        if parent is None or parent.kind not in allowed_parents:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "This step must follow a recorded fact, issue or ground",
            )
        if allegation is None:
            allegation = (
                _allegation(db, matter_id, parent.allegation_id) if parent.allegation_id else None
            )
    elif parent is not None:
        if parent.allegation_id and allegation is None:
            alleged = db.get(MatterAllegation, parent.allegation_id)
            allegation = alleged
        if parent.kind in {"potential_ground", "remedy"}:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A factual finding cannot hang below a legal conclusion",
            )
    if allegation is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Every finding must be tied to a recorded departmental allegation",
        )
    if allegation.matter_id != matter_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allegation not found")

    finding = InvestigationFinding(
        matter_id=matter_id,
        allegation_id=allegation.id,
        parent_id=parent.id if parent else None,
        kind=payload.kind,
        text=text,
        authority=KIND_AUTHORITY[payload.kind],
        review_state="unverified",
        statement_id=statement.id if statement else None,
        document_id=payload.document_id,
        document_version_id=payload.document_version_id,
        page_number=payload.page_number,
        created_by_id=user.id,
    )
    db.add(finding)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "investigation.finding_recorded",
        "investigation_finding",
        finding.id,
        {
            "kind": finding.kind,
            "authority": finding.authority,
            "allegation": allegation.reference,
            "parent": parent.id if parent else None,
        },
    )
    db.commit()
    return _finding_view(db, finding)


@router.post(
    "/findings/{finding_id}/evidence",
    response_model=EvidenceLinkView,
    status_code=status.HTTP_201_CREATED,
)
def link_finding_evidence(
    matter_id: str,
    finding_id: str,
    payload: EvidenceLink,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> EvidenceLinkView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    # Lock the matter before reading the finding so a concurrent review cannot
    # bind itself to the evidence state that this change replaces.
    db.scalar(select(Matter).where(Matter.id == matter_id).with_for_update())
    finding = _finding(db, matter_id, finding_id)
    document, version = _document_version(
        db, matter_id, payload.document_id, payload.document_version_id
    )
    link = FindingEvidence(
        finding_id=finding.id,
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
        "investigation.evidence_linked",
        "finding_evidence",
        link.id,
        {
            "finding": finding.id,
            "document": document.id,
            "version": version.version_number,
            "page": payload.page_number,
            "relevance": payload.relevance,
        },
    )
    if payload.relevance == "contradicts":
        # Contrary evidence can undermine a conclusion it was never reviewed against.
        invalidate_approvals(
            db,
            matter_id,
            "Contradictory evidence was discovered after the approval",
            user.id,
            broad=True,
        )
    else:
        invalidate_approvals(
            db,
            matter_id,
            "Material evidence changed after the approval",
            user.id,
            subject_type="finding",
            subject_id=finding.id,
        )
    db.commit()
    return EvidenceLinkView(
        id=link.id,
        document_id=document.id,
        document_version_id=version.id,
        page_number=link.page_number,
        relevance=link.relevance,
        note=link.note,
        superseded=False,
    )


@router.post(
    "/findings/{finding_id}/reviews",
    response_model=FindingView,
    status_code=status.HTTP_201_CREATED,
)
def review_finding(
    matter_id: str,
    finding_id: str,
    payload: ReviewCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> FindingView:
    """Point-wise advocate review. A decision is bound to the exact state read."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review a finding. "
            "Matter ownership alone is not enough.",
        )
    # Serialise reviews and evidence changes on the same matter row.
    db.scalar(select(Matter).where(Matter.id == matter_id).with_for_update())
    finding = _finding(db, matter_id, finding_id)
    if finding.kind == "reviewed_fact":
        raise HTTPException(status.HTTP_409_CONFLICT, "A reviewed fact cannot be reviewed again")
    if payload.decision == "correct" and not (payload.corrected_text or "").strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A correction needs the corrected text",
        )
    if payload.decision == "accept" and finding.kind == "candidate_fact":
        evidence = db.scalars(
            select(FindingEvidence).where(FindingEvidence.finding_id == finding.id)
        ).all()
        if not evidence:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A fact cannot be verified without evidence linked to it",
            )
    evidence = db.scalars(
        select(FindingEvidence).where(FindingEvidence.finding_id == finding.id)
    ).all()
    bound = _evidence_hash(finding, evidence)
    existing_reviews = db.scalars(
        select(FindingReview).where(FindingReview.finding_id == finding.id)
    ).all()
    if any(
        review.bound_finding_version == finding.version and review.bound_hash == bound
        for review in existing_reviews
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This finding already has a current review; change the facts or evidence first",
        )

    review = FindingReview(
        finding_id=finding.id,
        decision=payload.decision,
        note=payload.note.strip(),
        corrected_text=(payload.corrected_text or "").strip() or None,
        bound_finding_version=finding.version,
        bound_hash=bound,
        reviewer_user_id=user.id,
    )
    db.add(review)

    now = datetime.now(UTC)
    created: InvestigationFinding | None = None
    if payload.decision == "accept":
        if finding.kind == "candidate_fact":
            created = InvestigationFinding(
                matter_id=matter_id,
                allegation_id=finding.allegation_id,
                parent_id=finding.id,
                kind="reviewed_fact",
                text=finding.text,
                authority="verified_fact",
                review_state="accepted",
                version=1,
                statement_id=finding.statement_id,
                document_id=finding.document_id,
                document_version_id=finding.document_version_id,
                page_number=finding.page_number,
                reviewed_by_id=user.id,
                reviewed_at=now,
                review_note=payload.note.strip(),
                created_by_id=user.id,
            )
            db.add(created)
            finding.review_state = "accepted"
        else:
            finding.review_state = "accepted"
            finding.reviewed_by_id = user.id
            finding.reviewed_at = now
            finding.review_note = payload.note.strip()
    elif payload.decision == "correct":
        finding.review_state = "superseded"
        created = InvestigationFinding(
            matter_id=matter_id,
            allegation_id=finding.allegation_id,
            parent_id=finding.parent_id,
            kind=finding.kind,
            text=(payload.corrected_text or "").strip(),
            authority=finding.authority,
            review_state="corrected",
            version=finding.version + 1,
            statement_id=finding.statement_id,
            document_id=finding.document_id,
            document_version_id=finding.document_version_id,
            page_number=finding.page_number,
            reviewed_by_id=user.id,
            reviewed_at=now,
            review_note=payload.note.strip(),
            created_by_id=user.id,
        )
        db.add(created)
    else:
        finding.review_state = DECISION_STATE[payload.decision]
        finding.reviewed_by_id = user.id
        finding.reviewed_at = now
        finding.review_note = payload.note.strip()

    _audit(
        db,
        user,
        matter_id,
        "investigation.finding_reviewed",
        "investigation_finding",
        finding.id,
        {
            "decision": payload.decision,
            "bound_hash": bound,
            "created": created.id if created else None,
        },
    )
    if payload.decision != "request_research":
        invalidate_approvals(
            db,
            matter_id,
            f"Finding review recorded a {payload.decision} decision",
            user.id,
            subject_type="finding",
            subject_id=finding.id,
            broad=payload.decision == "reject",
        )
    db.commit()
    return _finding_view(db, finding)


@router.get("/bundles", response_model=list[BundleView])
def list_bundles(matter_id: str, db: DbDependency, user: CurrentUser) -> list[BundleView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(EvidenceBundle)
        .where(EvidenceBundle.matter_id == matter_id)
        .order_by(EvidenceBundle.created_at)
    ).all()
    return [_bundle_view(db, row) for row in rows]


def _bundle(db: DbDependency, matter_id: str, bundle_id: str) -> EvidenceBundle:
    row = db.scalar(
        select(EvidenceBundle).where(
            EvidenceBundle.id == bundle_id, EvidenceBundle.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evidence bundle not found")
    return row


def annexure_reference(bundle: EvidenceBundle) -> str:
    digest = hashlib.sha256(bundle.id.encode("utf-8")).hexdigest()[:8].upper()
    return f"ANN-{bundle.regime[:3].upper()}-{digest}"


def _bundle_view(db: DbDependency, bundle: EvidenceBundle) -> BundleView:
    items = db.scalars(
        select(EvidenceBundleItem)
        .where(EvidenceBundleItem.bundle_id == bundle.id)
        .order_by(EvidenceBundleItem.occurred_on, EvidenceBundleItem.sequence)
    ).all()
    return BundleView(
        id=bundle.id,
        matter_id=bundle.matter_id,
        annexure_reference=annexure_reference(bundle),
        title=bundle.title,
        regime=bundle.regime,
        transaction_reference=bundle.transaction_reference,
        transaction_date=bundle.transaction_date,
        narrative=bundle.narrative,
        reviewer_decision=bundle.reviewer_decision,
        reviewer_note=bundle.reviewer_note,
        missing_documents=json.loads(bundle.missing_documents_json),
        contradictions=json.loads(bundle.contradictions_json),
        reviewed_by_id=bundle.reviewed_by_id,
        reviewed_at=bundle.reviewed_at,
        created_at=bundle.created_at,
        items=[
            BundleItemView(
                id=item.id,
                document_id=item.document_id,
                document_version_id=item.document_version_id,
                page_number=item.page_number,
                item_type=item.item_type,
                occurred_on=item.occurred_on,
                sequence=item.sequence,
                authority_level=item.authority_level,
                note=item.note,
            )
            for item in items
        ],
    )


@router.post("/bundles", response_model=BundleView, status_code=status.HTTP_201_CREATED)
def create_bundle(
    matter_id: str,
    payload: BundleCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> BundleView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    clean_missing = [row.strip()[:500] for row in payload.missing_documents if row.strip()]
    clean_contradictions = [row.strip()[:500] for row in payload.contradictions if row.strip()]
    bundle = EvidenceBundle(
        matter_id=matter_id,
        title=payload.title.strip(),
        regime=payload.regime,
        transaction_reference=payload.transaction_reference.strip(),
        transaction_date=payload.transaction_date,
        narrative=payload.narrative.strip(),
        missing_documents_json=json.dumps(clean_missing),
        contradictions_json=json.dumps(clean_contradictions),
        created_by_id=user.id,
    )
    db.add(bundle)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "investigation.bundle_created",
        "evidence_bundle",
        bundle.id,
        {"title": bundle.title, "regime": bundle.regime},
    )
    db.commit()
    return _bundle_view(db, bundle)


@router.get("/bundles/{bundle_id}", response_model=BundleView)
def get_bundle(matter_id: str, bundle_id: str, db: DbDependency, user: CurrentUser) -> BundleView:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return _bundle_view(db, _bundle(db, matter_id, bundle_id))


@router.post(
    "/bundles/{bundle_id}/items",
    response_model=BundleView,
    status_code=status.HTTP_201_CREATED,
)
def add_bundle_item(
    matter_id: str,
    bundle_id: str,
    payload: BundleItemCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> BundleView:
    """Staff place a document at a date. Nothing is linked by a similar amount."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    bundle = _bundle(db, matter_id, bundle_id)
    if payload.item_type not in BUNDLE_ITEM_TYPES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Unknown item type: " + ", ".join(sorted(BUNDLE_ITEM_TYPES)),
        )
    if payload.authority_level not in AUTHORITY_LEVELS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Unknown authority level: " + ", ".join(sorted(AUTHORITY_LEVELS)),
        )
    document, version = _document_version(
        db, matter_id, payload.document_id, payload.document_version_id
    )
    item = EvidenceBundleItem(
        bundle_id=bundle.id,
        document_id=document.id,
        document_version_id=version.id,
        page_number=payload.page_number,
        item_type=payload.item_type,
        occurred_on=payload.occurred_on,
        sequence=payload.sequence,
        authority_level=payload.authority_level,
        note=payload.note,
        added_by_id=user.id,
    )
    db.add(item)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "investigation.bundle_item_added",
        "evidence_bundle_item",
        item.id,
        {
            "bundle": bundle.id,
            "annexure_reference": annexure_reference(bundle),
            "document": document.id,
            "version": version.version_number,
            "item_type": item.item_type,
            "authority_level": item.authority_level,
        },
    )
    invalidate_approvals(
        db,
        matter_id,
        f"Annexure {annexure_reference(bundle)} was modified by adding an item",
        user.id,
        subject_type="evidence_bundle",
        subject_id=bundle.id,
        broad=True,
    )
    db.commit()
    return _bundle_view(db, bundle)


@router.post("/bundles/{bundle_id}/review", response_model=BundleView)
def review_bundle(
    matter_id: str,
    bundle_id: str,
    payload: BundleReviewCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> BundleView:
    """Professional decision on one annexure bundle, bound to its current items."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review an annexure bundle",
        )
    bundle = _bundle(db, matter_id, bundle_id)
    clean_missing = [row.strip()[:500] for row in payload.missing_documents if row.strip()]
    clean_contradictions = [row.strip()[:500] for row in payload.contradictions if row.strip()]
    previous = bundle.reviewer_decision
    bundle.reviewer_decision = payload.decision
    bundle.reviewer_note = payload.note.strip()
    bundle.missing_documents_json = json.dumps(clean_missing)
    bundle.contradictions_json = json.dumps(clean_contradictions)
    bundle.reviewed_by_id = user.id
    bundle.reviewed_at = datetime.now(UTC)
    _audit(
        db,
        user,
        matter_id,
        "investigation.bundle_reviewed",
        "evidence_bundle",
        bundle.id,
        {
            "annexure_reference": annexure_reference(bundle),
            "decision": payload.decision,
            "previous_decision": previous,
            "missing_count": len(clean_missing),
            "contradiction_count": len(clean_contradictions),
        },
    )
    invalidate_approvals(
        db,
        matter_id,
        f"Annexure {annexure_reference(bundle)} reviewer decision changed",
        user.id,
        subject_type="evidence_bundle",
        subject_id=bundle.id,
        broad=True,
    )
    db.commit()
    return _bundle_view(db, bundle)


@router.get("/report")
def preliminary_report(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, object]:
    """The preliminary investigation report. It is not a reply and not an appeal."""
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    allegations = db.scalars(
        select(MatterAllegation)
        .where(MatterAllegation.matter_id == matter_id)
        .order_by(MatterAllegation.created_at)
    ).all()
    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at)
    ).all()
    statements = db.scalars(
        select(InterviewStatement)
        .where(InterviewStatement.matter_id == matter_id)
        .order_by(InterviewStatement.created_at)
    ).all()
    latest: dict[str, InterviewStatement] = {}
    for row in statements:
        current = latest.get(row.thread_id)
        if current is None or row.version > current.version:
            latest[row.thread_id] = row
    live = list(latest.values())
    views = [_finding_view(db, row) for row in findings]
    by_kind: dict[str, list[FindingView]] = {}
    for view in views:
        by_kind.setdefault(view.kind, []).append(view)

    missing_documents = [
        {"statement_id": row.id, "text": row.text, "authority": row.authority}
        for row in live
        if row.kind == "missing_document"
    ]
    contradictions = [
        {
            "statement_id": row.id,
            "text": row.text,
            "contradicts_thread_id": row.contradicts_thread_id,
        }
        for row in live
        if row.contradicts_thread_id
    ]
    unverified = [
        {"id": view.id, "kind": view.kind, "text": view.text, "authority": view.authority}
        for view in views
        if view.authority != "verified_fact"
    ]
    stale_reviews = [view.id for view in views if view.stale]
    discrepancies = [
        {
            "reference": row.reference,
            "provision": row.provision,
            "amount": row.amount,
            "tax_period": row.tax_period,
            "explained": any(
                view.allegation_id == row.id and view.kind == "client_explanation" for view in views
            ),
            "evidence_links": sum(
                len(view.evidence) for view in views if view.allegation_id == row.id
            ),
        }
        for row in allegations
    ]
    questions_for_advocate = [
        {
            "finding_id": view.id,
            "question": view.text,
            "review_state": view.review_state,
        }
        for view in views
        if view.kind in {"legal_issue", "potential_ground", "remedy"}
    ]
    return {
        "matter_id": matter_id,
        "stage": "preliminary_investigation",
        "notice": (
            "Preliminary investigation only. This is not a legal reply or an appeal. "
            "Unverified findings stay marked as unverified."
        ),
        "generated_at": datetime.now(UTC).isoformat(),
        "sections": {
            "1_notice_summary": {
                "allegation_count": len(allegations),
                "references": [row.reference for row in allegations],
                "total_amount": sum(row.amount or 0.0 for row in allegations),
                "provisions": sorted({row.provision for row in allegations if row.provision}),
            },
            "2_departmental_allegations": [
                {
                    "reference": row.reference,
                    "text": row.text,
                    "provision": row.provision,
                    "amount": row.amount,
                    "authority": row.authority,
                }
                for row in allegations
            ],
            "3_potential_defects": [
                {"finding_id": view.id, "text": view.text}
                for view in views
                if view.kind == "legal_issue" and view.review_state == "unverified"
            ],
            "4_client_position": [
                {
                    "statement_id": row.id,
                    "kind": row.kind,
                    "text": row.text,
                    "authority": row.authority,
                    "review_status": row.review_status,
                }
                for row in live
                if row.authority == "client_reported_fact"
            ],
            "5_evidence": {
                "documentary": [
                    {"finding_id": view.id, "text": view.text, "links": len(view.evidence)}
                    for view in by_kind.get("documentary_evidence", [])
                ],
                "supporting": sum(
                    1 for view in views for link in view.evidence if link.relevance == "supports"
                ),
                "contradictory": sum(
                    1 for view in views for link in view.evidence if link.relevance == "contradicts"
                ),
            },
            "6_missing_information": missing_documents,
            "7_financial_discrepancies": discrepancies,
            "8_legal_issues": [
                {"finding_id": view.id, "text": view.text, "review_state": view.review_state}
                for view in by_kind.get("legal_issue", [])
            ],
            "9_candidate_grounds": [
                {"finding_id": view.id, "text": view.text, "review_state": view.review_state}
                for view in by_kind.get("potential_ground", [])
            ],
            "10_possible_remedies": [
                {"finding_id": view.id, "text": view.text, "review_state": view.review_state}
                for view in by_kind.get("remedy", [])
            ],
            "11_staff_conclusions": [
                {
                    "finding_id": view.id,
                    "text": view.text,
                    "authority": view.authority,
                    "review_state": view.review_state,
                }
                for view in views
                if view.authority
                in {"staff_observation", "staff_preliminary_conclusion", "candidate_fact"}
            ],
            "12_questions_for_advocate": questions_for_advocate,
        },
        "unverified_findings": unverified,
        "contradictions": contradictions,
        "stale_reviews": stale_reviews,
        "reviewed_facts": [
            {"id": view.id, "text": view.text} for view in by_kind.get("reviewed_fact", [])
        ],
    }
