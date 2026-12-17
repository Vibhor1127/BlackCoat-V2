"""Governed legal sources, historical versions, review workflow and citation checks."""

import json
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .answers import (
    AnswerClaim,
    StructuredAnswer,
    build_evidence_grounded_answer,
    draft_answer,
    verify_answer,
)
from .auth import CsrfProtection, CurrentUser, DbDependency
from .citations import CitationCheck, verify_citation
from .legal_versions import current_version, select_version
from .matters import require_matter_access
from .models import (
    AuditEvent,
    Document,
    FindingEvidence,
    InvestigationFinding,
    LegalAuthorityLink,
    LegalPassage,
    LegalPassageReview,
    LegalSource,
    LegalSourceVersion,
    LegalVersionReview,
)
from .retrieval import PassageHit, SearchFilters, rule_lookup, search_passages, section_lookup
from .storage import StorageError, get_storage

router = APIRouter(prefix="/legal", tags=["legal-sources"])
ReviewDecision = Literal["approved", "rejected"]
PassageDecision = Literal["accepted", "rejected"]


class SourceVersionView(BaseModel):
    id: str
    version_label: str
    sha256: str
    source_url: str
    retrieved_at: datetime
    published_at: datetime | None
    effective_from: datetime | None
    effective_to: datetime | None
    amended_at: datetime | None
    version_status: str
    verification_state: str
    professional_review_state: str
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    correction_reason: str | None
    superseded_by_id: str | None


class SourceView(BaseModel):
    id: str
    source_key: str
    source_type: str
    title: str
    short_title: str
    issuing_authority: str
    jurisdiction: str
    citation: str
    canonical_url: str
    license_status: str
    reuse_allowed: bool
    verification_state: str
    passage_count: int
    latest_version: SourceVersionView | None


class SourceDetail(SourceView):
    versions: list[SourceVersionView]


class PassageHitView(BaseModel):
    passage_id: str
    source_id: str
    source_title: str
    source_short_title: str
    source_type: str
    citation: str
    anchor: str
    kind: str
    section_number: str | None
    schedule_label: str | None
    page_number: int
    paragraph_number: int
    text: str
    version_id: str
    version_label: str
    version_sha256: str
    version_status: str
    applicability_state: str
    effective_from: str | None
    effective_to: str | None
    published_at: str | None
    amended_at: str | None
    retrieved_at: str | None
    source_authenticated: bool
    professional_review_state: str
    passage_review_state: str
    professional_reviewed: bool
    source_url: str
    score: float


class CitationView(BaseModel):
    status: str
    citation: str
    canonical: str
    source_id: str | None
    source_title: str | None
    version_id: str | None
    version_label: str | None
    version_status: str | None
    applicability_state: str | None
    professional_review_state: str | None
    source_authenticated: bool
    professional_reviewed: bool
    passage_review_state: str | None
    published_at: str | None
    effective_from: str | None
    effective_to: str | None
    retrieved_at: str | None
    amended_at: str | None
    as_of: str | None
    anchor: str | None
    passage_id: str | None
    reason: str


class AnswerClaimView(BaseModel):
    text: str
    citation: str
    passage_id: str
    version_sha256: str
    verified: bool
    reason: str


class AnswerSourceView(BaseModel):
    passage_id: str
    citation: str
    source_title: str
    anchor: str
    page_number: int
    version_label: str
    version_sha256: str
    applicability_state: str
    professional_reviewed: bool


class StructuredAnswerView(BaseModel):
    question: str
    answer_state: str
    summary: str
    claims: list[AnswerClaimView]
    sources: list[AnswerSourceView]
    limitations: list[str]
    citation_verified: bool
    professional_reviewed: bool
    generated_by: str
    reason: str


class AnswerVerifyClaim(BaseModel):
    citation: str = Field(min_length=3, max_length=500)
    passage_id: str = Field(min_length=1, max_length=36)


class GroundedPropositionRequest(BaseModel):
    text: str = Field(min_length=5, max_length=2000)
    citation: str = Field(min_length=3, max_length=300)


class GroundedAnswerRequest(BaseModel):
    question: str = Field(min_length=8, max_length=500)
    as_of: date | None = None
    jurisdiction: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=5, ge=1, le=5)
    propositions: list[GroundedPropositionRequest] = Field(default_factory=list, max_length=20)
    matter_id: str | None = Field(default=None, max_length=36)


class AnswerVerifyRequest(BaseModel):
    claims: list[AnswerVerifyClaim] = Field(min_length=1, max_length=20)
    as_of: date | None = None


class ClaimCheckView(BaseModel):
    citation: str
    passage_id: str
    status: str
    supported: bool
    reason: str


class AnswerVerifyView(BaseModel):
    verified: bool
    claims: list[ClaimCheckView]
    unsupported: list[str]


class VersionReviewCreate(BaseModel):
    decision: ReviewDecision
    expected_sha256: str = Field(min_length=64, max_length=64)
    note: str | None = Field(default=None, max_length=4000)
    correction_reason: str | None = Field(default=None, max_length=4000)


class PassageReviewCreate(BaseModel):
    decision: PassageDecision
    note: str | None = Field(default=None, max_length=4000)
    correction_reason: str | None = Field(default=None, max_length=4000)


class ReviewView(BaseModel):
    id: str
    reviewer_user_id: str
    decision: str
    note: str | None
    correction_reason: str | None
    created_at: datetime
    reviewed_sha256: str | None = None


class ReviewQueueItem(BaseModel):
    source_id: str
    source_title: str
    version_id: str
    version_label: str
    sha256: str
    professional_review_state: str
    pending_passages: int
    passage_count: int


def _legal_reviewer(user: CurrentUser) -> None:
    """Independent legal review permission. Matter roles do not grant it."""
    if user.role not in ("admin", "legal_reviewer"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Legal reviewer or admin role required")


def _audit(
    db: DbDependency,
    actor_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, object],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=actor_id,
            matter_id=None,
            subject_type=subject_type,
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
        )
    )


def _version_view(version: LegalSourceVersion) -> SourceVersionView:
    return SourceVersionView(
        id=version.id,
        version_label=version.version_label,
        sha256=version.sha256,
        source_url=version.source_url,
        retrieved_at=version.retrieved_at,
        published_at=version.published_at,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        amended_at=version.amended_at,
        version_status=version.version_status,
        verification_state=version.verification_state,
        professional_review_state=version.professional_review_state,
        reviewed_by_id=version.reviewed_by_id,
        reviewed_at=version.reviewed_at,
        review_note=version.review_note,
        correction_reason=version.correction_reason,
        superseded_by_id=version.superseded_by_id,
    )


def _source_view(db: DbDependency, source: LegalSource, as_of: date | None = None) -> SourceView:
    version = current_version(db, source.id)
    if as_of is not None:
        version, _ = select_version(db, source.id, as_of=as_of, include_historical=True)
    count = db.scalar(
        select(func.count())
        .select_from(LegalPassage)
        .join(LegalSourceVersion)
        .where(
            LegalSourceVersion.source_id == source.id,
            LegalPassage.review_state != "rejected",
        )
    )
    return SourceView(
        id=source.id,
        source_key=source.source_key,
        source_type=source.source_type,
        title=source.title,
        short_title=source.short_title,
        issuing_authority=source.issuing_authority,
        jurisdiction=source.jurisdiction,
        citation=source.citation,
        canonical_url=source.canonical_url,
        license_status=source.license_status,
        reuse_allowed=source.reuse_allowed,
        verification_state=source.verification_state,
        passage_count=int(count or 0),
        latest_version=_version_view(version) if version else None,
    )


def _hit_view(hit: PassageHit) -> PassageHitView:
    return PassageHitView(**hit.__dict__)


def _citation_view(check: CitationCheck) -> CitationView:
    return CitationView(
        status=check.status,
        citation=check.citation,
        canonical=check.canonical,
        source_id=check.source_id,
        source_title=check.source_title,
        version_id=check.version_id,
        version_label=check.version_label,
        version_status=check.version_status,
        applicability_state=check.applicability_state,
        professional_review_state=check.professional_review_state,
        source_authenticated=check.source_authenticated,
        professional_reviewed=check.professional_reviewed,
        passage_review_state=check.passage_review_state,
        published_at=check.published_at,
        effective_from=check.effective_from,
        effective_to=check.effective_to,
        retrieved_at=check.retrieved_at,
        amended_at=check.amended_at,
        as_of=check.as_of,
        anchor=check.anchor,
        passage_id=check.passage_id,
        reason=check.reason,
    )


@router.get("/sources", response_model=list[SourceView])
def list_sources(
    db: DbDependency,
    _user: CurrentUser,
    as_of: Annotated[date | None, Query()] = None,
    review_state: Annotated[Literal["all", "pending", "approved", "rejected"], Query()] = "all",
) -> list[SourceView]:
    sources = db.scalars(select(LegalSource).order_by(LegalSource.title)).all()
    views = [_source_view(db, source, as_of) for source in sources]
    if review_state != "all":
        views = [
            view
            for view in views
            if view.latest_version and view.latest_version.professional_review_state == review_state
        ]
    return views


@router.get("/sources/search", response_model=list[PassageHitView])
def search_legal_passages(
    db: DbDependency,
    _user: CurrentUser,
    q: str = Query(min_length=2, max_length=300),
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=1000),
    source_id: str | None = Query(default=None),
    version_id: str | None = Query(default=None),
    as_of: Annotated[date | None, Query()] = None,
    include_historical: bool = Query(default=False),
    review_state: Annotated[Literal["all", "pending", "accepted", "rejected"], Query()] = "all",
) -> list[PassageHitView]:
    hits = search_passages(
        db,
        q,
        limit,
        filters=SearchFilters(
            source_id=source_id,
            version_id=version_id,
            as_of=as_of,
            include_historical=include_historical,
            review_state=review_state,
            limit=limit,
            offset=offset,
        ),
    )
    return [_hit_view(hit) for hit in hits]


@router.get("/sources/{source_id}/sections/{section}", response_model=list[PassageHitView])
def statutory_section(
    source_id: str,
    section: str,
    db: DbDependency,
    _user: CurrentUser,
    as_of: Annotated[date | None, Query()] = None,
) -> list[PassageHitView]:
    if db.get(LegalSource, source_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal source not found")
    return [_hit_view(hit) for hit in section_lookup(db, source_id, section, as_of=as_of)]


@router.get("/sources/{source_id}/rules/{rule}", response_model=list[PassageHitView])
def statutory_rule(
    source_id: str,
    rule: str,
    db: DbDependency,
    _user: CurrentUser,
    as_of: Annotated[date | None, Query()] = None,
) -> list[PassageHitView]:
    if db.get(LegalSource, source_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal source not found")
    return [_hit_view(hit) for hit in rule_lookup(db, source_id, rule, as_of=as_of)]


@router.get("/citations/verify", response_model=CitationView)
def verify_citation_identity(
    db: DbDependency,
    _user: CurrentUser,
    citation: str = Query(min_length=3, max_length=500),
    as_of: Annotated[date | None, Query()] = None,
) -> CitationView:
    return _citation_view(verify_citation(db, citation, as_of=as_of))


def _answer_view(answer: StructuredAnswer) -> StructuredAnswerView:
    return StructuredAnswerView(
        question=answer.question,
        answer_state=answer.answer_state,
        summary=answer.summary,
        claims=[AnswerClaimView(**claim.__dict__) for claim in answer.claims],
        sources=[AnswerSourceView(**source.__dict__) for source in answer.sources],
        limitations=list(answer.limitations),
        citation_verified=answer.citation_verified,
        professional_reviewed=answer.professional_reviewed,
        generated_by=answer.generated_by,
        reason=answer.reason,
    )


@router.get("/answers/draft", response_model=StructuredAnswerView)
def draft_legal_answer(
    db: DbDependency,
    _user: CurrentUser,
    q: str = Query(min_length=8, max_length=500),
    as_of: Annotated[date | None, Query()] = None,
    limit: int = Query(default=5, ge=1, le=5),
) -> StructuredAnswerView:
    """Return an extractive answer with per-claim citation checks.

    It abstains when no exact passage matches. It never presents a widened
    partial match as evidence.
    """
    return _answer_view(draft_answer(db, q, as_of=as_of, limit=limit))


def _grounded_matter_context(db, matter_id: str) -> dict[str, object]:
    """Read matter facts, evidence and authority links without approving them."""
    findings = list(
        db.scalars(
            select(InvestigationFinding)
            .where(InvestigationFinding.matter_id == matter_id)
            .order_by(InvestigationFinding.created_at, InvestigationFinding.id)
            .limit(200)
        ).all()
    )
    established = [
        row.text
        for row in findings
        if row.kind in {"reviewed_fact", "candidate_fact"} and row.review_state == "reviewed"
    ]
    disputed = [
        f"Unreviewed {row.kind.replace('_', ' ')}: {row.text}"
        for row in findings
        if row.kind in {"candidate_fact", "reviewed_fact", "contradiction"}
        and row.review_state != "reviewed"
    ]
    issues = [row.text for row in findings if row.kind == "legal_issue"]
    missing = [row.text for row in findings if row.kind == "missing_document"]
    evidence = []
    if findings:
        finding_ids = [row.id for row in findings]
        rows = db.execute(
            select(FindingEvidence, Document)
            .join(Document, Document.id == FindingEvidence.document_id)
            .where(FindingEvidence.finding_id.in_(finding_ids))
            .order_by(FindingEvidence.created_at)
            .limit(100)
        ).all()
        evidence = [
            {
                "evidence_type": "matter_document_evidence",
                "finding_id": item.finding_id,
                "document_id": item.document_id,
                "document_title": document.title,
                "document_version_id": item.document_version_id,
                "page_number": item.page_number,
                "relevance": item.relevance,
                "note": item.note,
                "verification": "linked_by_staff_not_professionally_approved",
            }
            for item, document in rows
        ]
    links = list(
        db.scalars(
            select(LegalAuthorityLink)
            .where(LegalAuthorityLink.matter_id == matter_id)
            .order_by(LegalAuthorityLink.created_at)
            .limit(100)
        ).all()
    )
    supporting = []
    adverse = []
    for link in links:
        item = {
            "kind": "matter_authority_link",
            "citation": link.citation,
            "source_version_id": link.source_version_id,
            "passage_id": link.passage_id,
            "authority_type": link.authority_type,
            "jurisdiction": link.jurisdiction,
            "effective_from": link.effective_from.isoformat() if link.effective_from else None,
            "effective_to": link.effective_to.isoformat() if link.effective_to else None,
            "applicability_state": link.applicability_state,
            "verification_state": link.verification_state,
            "professional_review_state": link.professional_review_state,
            "note": link.note,
        }
        if link.link_role == "adverse":
            adverse.append(item)
        else:
            supporting.append(item)
    return {
        "established_facts": established,
        "disputed_facts": disputed,
        "legal_issues": issues,
        "relevant_evidence": evidence,
        "missing_information": missing,
        "supporting_authorities": supporting,
        "adverse_authorities": adverse,
    }


@router.post("/answers/grounded")
def grounded_legal_answer(
    payload: GroundedAnswerRequest,
    db: DbDependency,
    _user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict:
    """Return the evidence-grounded FACT-to-REMEDY response or abstain.

    Research questions travel in the request body, not the URL, so they do not
    enter access logs or browser history. Any supplied proposition must tie to
    an exact verified passage in the answer or it is rejected. Optional matter
    context is read only after a matter-access check and is labelled as
    unreviewed unless a finding carries a recorded professional review.
    """
    matter_context = None
    if payload.matter_id:
        require_matter_access(db, _user, payload.matter_id)
        matter_context = _grounded_matter_context(db, payload.matter_id)
    return asdict(
        build_evidence_grounded_answer(
            db,
            payload.question,
            as_of=payload.as_of,
            jurisdiction=payload.jurisdiction,
            limit=payload.limit,
            propositions=[item.model_dump() for item in payload.propositions],
            matter_context=matter_context,
        )
    )


@router.post("/answers/verify", response_model=AnswerVerifyView)
def verify_legal_answer(
    payload: AnswerVerifyRequest,
    db: DbDependency,
    _user: CurrentUser,
    _csrf: CsrfProtection,
) -> AnswerVerifyView:
    """Re-check citations supplied by a caller, independently of any answer."""
    answer = StructuredAnswer(
        question="caller-supplied claims",
        answer_state="evidence_found",
        summary="",
        claims=tuple(
            AnswerClaim(
                text="",
                citation=claim.citation,
                passage_id=claim.passage_id,
                version_sha256="",
                verified=False,
                reason="caller supplied",
            )
            for claim in payload.claims
        ),
        sources=(),
        limitations=(),
        citation_verified=False,
        professional_reviewed=False,
        generated_by="caller",
        reason="caller supplied",
    )
    report = verify_answer(db, answer, as_of=payload.as_of)
    return AnswerVerifyView(
        verified=report.verified,
        claims=[ClaimCheckView(**check.__dict__) for check in report.claims],
        unsupported=list(report.unsupported),
    )


@router.get("/review-queue", response_model=list[ReviewQueueItem])
def review_queue(db: DbDependency, user: CurrentUser) -> list[ReviewQueueItem]:
    _legal_reviewer(user)
    rows = db.execute(
        select(LegalSourceVersion, LegalSource)
        .join(LegalSource, LegalSourceVersion.source_id == LegalSource.id)
        .where(
            LegalSourceVersion.verification_state.in_(
                ("source_authentic", "professionally_verified")
            ),
            LegalSourceVersion.professional_review_state != "rejected",
        )
        .order_by(LegalSourceVersion.effective_from.desc().nullslast())
    ).all()
    items: list[ReviewQueueItem] = []
    for version, source in rows:
        total = db.scalar(
            select(func.count())
            .select_from(LegalPassage)
            .where(LegalPassage.source_version_id == version.id)
        )
        pending = db.scalar(
            select(func.count())
            .select_from(LegalPassage)
            .where(
                LegalPassage.source_version_id == version.id,
                LegalPassage.review_state == "pending",
            )
        )
        items.append(
            ReviewQueueItem(
                source_id=source.id,
                source_title=source.title,
                version_id=version.id,
                version_label=version.version_label,
                sha256=version.sha256,
                professional_review_state=version.professional_review_state,
                pending_passages=int(pending or 0),
                passage_count=int(total or 0),
            )
        )
    return items


@router.get("/versions/{version_id}/reviews", response_model=list[ReviewView])
def list_version_reviews(version_id: str, db: DbDependency, _user: CurrentUser) -> list[ReviewView]:
    if db.get(LegalSourceVersion, version_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal version not found")
    rows = db.scalars(
        select(LegalVersionReview)
        .where(LegalVersionReview.source_version_id == version_id)
        .order_by(LegalVersionReview.created_at, LegalVersionReview.id)
    ).all()
    return [
        ReviewView(
            id=row.id,
            reviewer_user_id=row.reviewer_user_id,
            decision=row.decision,
            note=row.note,
            correction_reason=row.correction_reason,
            created_at=row.created_at,
            reviewed_sha256=row.reviewed_sha256,
        )
        for row in rows
    ]


@router.post(
    "/versions/{version_id}/review",
    response_model=ReviewView,
    status_code=status.HTTP_201_CREATED,
)
def review_version(
    version_id: str,
    payload: VersionReviewCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ReviewView:
    """Review one exact immutable version. The expected hash is mandatory."""
    _legal_reviewer(user)
    version = db.get(LegalSourceVersion, version_id)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal version not found")
    if version.sha256 != payload.expected_sha256.casefold():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The source version hash does not match the reviewed version",
        )
    source = db.get(LegalSource, version.source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal source not found")
    if version.verification_state not in ("source_authentic", "professionally_verified"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The source version has not passed hash verification"
        )
    version.professional_review_state = payload.decision
    version.reviewed_by_id = user.id
    version.reviewed_at = datetime.now(UTC)
    version.review_note = payload.note
    version.correction_reason = payload.correction_reason
    review = LegalVersionReview(
        source_version_id=version.id,
        reviewer_user_id=user.id,
        decision=payload.decision,
        reviewed_sha256=version.sha256,
        note=payload.note,
        correction_reason=payload.correction_reason,
    )
    db.add(review)
    source.verification_state = (
        "professionally_verified" if payload.decision == "approved" else "source_authentic"
    )
    _audit(
        db,
        user.id,
        "legal.version_reviewed",
        "legal_source_version",
        version.id,
        {
            "decision": payload.decision,
            "sha256": version.sha256,
            "note": payload.note or "",
        },
    )
    db.commit()
    return ReviewView(
        id=review.id,
        reviewer_user_id=review.reviewer_user_id,
        decision=review.decision,
        note=review.note,
        correction_reason=review.correction_reason,
        created_at=review.created_at,
        reviewed_sha256=review.reviewed_sha256,
    )


@router.get("/passages/{passage_id}/reviews", response_model=list[ReviewView])
def list_passage_reviews(passage_id: str, db: DbDependency, _user: CurrentUser) -> list[ReviewView]:
    if db.get(LegalPassage, passage_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal passage not found")
    rows = db.scalars(
        select(LegalPassageReview)
        .where(LegalPassageReview.passage_id == passage_id)
        .order_by(LegalPassageReview.created_at, LegalPassageReview.id)
    ).all()
    return [
        ReviewView(
            id=row.id,
            reviewer_user_id=row.reviewer_user_id,
            decision=row.decision,
            note=row.note,
            correction_reason=row.correction_reason,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post(
    "/passages/{passage_id}/review",
    response_model=ReviewView,
    status_code=status.HTTP_201_CREATED,
)
def review_passage(
    passage_id: str,
    payload: PassageReviewCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ReviewView:
    """Accept or reject exact extracted text. Rejected text is never searchable."""
    _legal_reviewer(user)
    passage = db.get(LegalPassage, passage_id)
    if passage is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal passage not found")
    if not passage.source_authenticated:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The passage has not passed source authentication"
        )
    passage.review_state = payload.decision
    passage.professional_reviewed = payload.decision == "accepted"
    passage.reviewed_by_id = user.id
    passage.reviewed_at = datetime.now(UTC)
    passage.review_note = payload.note
    passage.correction_reason = payload.correction_reason
    review = LegalPassageReview(
        passage_id=passage.id,
        reviewer_user_id=user.id,
        decision=payload.decision,
        note=payload.note,
        correction_reason=payload.correction_reason,
    )
    db.add(review)
    _audit(
        db,
        user.id,
        "legal.passage_reviewed",
        "legal_passage",
        passage.id,
        {
            "decision": payload.decision,
            "anchor": passage.anchor,
            "page_number": passage.page_number,
            "note": payload.note or "",
        },
    )
    db.commit()
    return ReviewView(
        id=review.id,
        reviewer_user_id=review.reviewer_user_id,
        decision=review.decision,
        note=review.note,
        correction_reason=review.correction_reason,
        created_at=review.created_at,
    )


@router.get("/versions/{version_id}/source")
def inspect_source(version_id: str, db: DbDependency, _user: CurrentUser) -> Response:
    version = db.get(LegalSourceVersion, version_id)
    if version is None or not version.storage_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source document not found")
    if version.verification_state not in ("source_authentic", "professionally_verified"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Source document is quarantined pending a clean malware scan",
        )
    try:
        data = get_storage().get(version.storage_key)
    except (StorageError, OSError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Source document is unavailable"
        ) from exc
    return Response(
        content=data,
        media_type=version.media_type,
        headers={
            "Content-Disposition": f'inline; filename="{version_id}.pdf"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/sources/{source_id}", response_model=SourceDetail)
def get_source(source_id: str, db: DbDependency, _user: CurrentUser) -> SourceDetail:
    source = db.get(LegalSource, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Legal source not found")
    base = _source_view(db, source)
    versions = db.scalars(
        select(LegalSourceVersion)
        .where(LegalSourceVersion.source_id == source.id)
        .order_by(
            LegalSourceVersion.effective_from.desc().nullslast(),
            LegalSourceVersion.retrieved_at.desc(),
        )
    ).all()
    return SourceDetail(
        **base.model_dump(),
        versions=[_version_view(version) for version in versions],
    )
