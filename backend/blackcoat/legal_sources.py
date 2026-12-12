"""Governed legal source registry and citation verification endpoints."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from .auth import CurrentUser, DbDependency
from .citations import CitationCheck, verify_citation
from .models import LegalPassage, LegalSource, LegalSourceVersion
from .retrieval import search_passages

router = APIRouter(prefix="/legal", tags=["legal-sources"])


class SourceVersionView(BaseModel):
    id: str
    version_label: str
    sha256: str
    source_url: str
    retrieved_at: datetime
    effective_from: datetime | None
    effective_to: datetime | None
    verification_state: str
    professional_review_state: str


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
    citation: str
    anchor: str
    page_number: int
    paragraph_number: int
    text: str
    source_verified: bool
    professional_review_state: str


class CitationView(BaseModel):
    status: str
    citation: str
    canonical: str
    source_id: str | None
    source_title: str | None
    version_id: str | None
    version_label: str | None
    professional_review_state: str | None
    effective_from: str | None
    effective_to: str | None
    anchor: str | None
    passage_id: str | None
    reason: str


def _latest_version(db: DbDependency, source_id: str) -> LegalSourceVersion | None:
    return db.scalar(
        select(LegalSourceVersion)
        .where(LegalSourceVersion.source_id == source_id)
        .order_by(LegalSourceVersion.retrieved_at.desc())
        .limit(1)
    )


def _version_view(version: LegalSourceVersion) -> SourceVersionView:
    return SourceVersionView(
        id=version.id,
        version_label=version.version_label,
        sha256=version.sha256,
        source_url=version.source_url,
        retrieved_at=version.retrieved_at,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        verification_state=version.verification_state,
        professional_review_state=version.professional_review_state,
    )


def _source_view(db: DbDependency, source: LegalSource) -> SourceView:
    version = _latest_version(db, source.id)
    count = db.scalar(
        select(func.count())
        .select_from(LegalPassage)
        .join(LegalSourceVersion)
        .where(LegalSourceVersion.source_id == source.id)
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


@router.get("/sources", response_model=list[SourceView])
def list_sources(db: DbDependency, _user: CurrentUser) -> list[SourceView]:
    sources = db.scalars(select(LegalSource).order_by(LegalSource.title)).all()
    return [_source_view(db, source) for source in sources]


@router.get("/sources/search", response_model=list[PassageHitView])
def search_legal_passages(
    db: DbDependency,
    _user: CurrentUser,
    q: str = Query(min_length=2, max_length=300),
    limit: int = Query(default=10, ge=1, le=50),
) -> list[PassageHitView]:
    return [
        PassageHitView(
            passage_id=hit.passage_id,
            source_id=hit.source_id,
            source_title=hit.source_title,
            citation=hit.citation,
            anchor=hit.anchor,
            page_number=hit.page_number,
            paragraph_number=hit.paragraph_number,
            text=hit.text,
            source_verified=hit.source_verified,
            professional_review_state=hit.professional_review_state,
        )
        for hit in search_passages(db, q, limit)
    ]


@router.get("/citations/verify", response_model=CitationView)
def verify_citation_identity(
    db: DbDependency,
    _user: CurrentUser,
    citation: str = Query(min_length=3, max_length=500),
) -> CitationView:
    check: CitationCheck = verify_citation(db, citation)
    return CitationView(
        status=check.status,
        citation=check.citation,
        canonical=check.canonical,
        source_id=check.source_id,
        source_title=check.source_title,
        version_id=check.version_id,
        version_label=check.version_label,
        professional_review_state=check.professional_review_state,
        effective_from=check.effective_from,
        effective_to=check.effective_to,
        anchor=check.anchor,
        passage_id=check.passage_id,
        reason=check.reason,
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
        .order_by(LegalSourceVersion.retrieved_at.desc())
    ).all()
    return SourceDetail(
        **base.model_dump(),
        versions=[_version_view(version) for version in versions],
    )
