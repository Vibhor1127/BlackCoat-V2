"""PostgreSQL full-text retrieval over source-verified legal passages.

PostgreSQL uses its native English full-text search. SQLite uses a bounded
case-insensitive fallback for local development and tests. Only hash-verified,
non-rejected source versions are searched.
"""

from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from .citations import VERIFIED_STATES
from .models import LegalPassage, LegalSource, LegalSourceVersion


@dataclass(frozen=True)
class PassageHit:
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


def _base_query(query: str) -> Select[tuple[LegalPassage, LegalSource, LegalSourceVersion]]:
    return (
        select(LegalPassage, LegalSource, LegalSourceVersion)
        .join(LegalSourceVersion, LegalPassage.source_version_id == LegalSourceVersion.id)
        .join(LegalSource, LegalSourceVersion.source_id == LegalSource.id)
        .where(
            LegalSourceVersion.verification_state.in_(VERIFIED_STATES),
            LegalSourceVersion.professional_review_state != "rejected",
            LegalPassage.source_verified.is_(True),
        )
    )


def search_passages(db: Session, query: str, limit: int) -> list[PassageHit]:
    cleaned = query.strip()
    if not cleaned:
        return []
    statement = _base_query(cleaned)
    if db.get_bind().dialect.name == "postgresql":
        tsquery = func.plainto_tsquery("english", cleaned)
        statement = statement.where(
            func.to_tsvector("english", LegalPassage.text).op("@@")(tsquery)
        ).order_by(
            func.ts_rank_cd(func.to_tsvector("english", LegalPassage.text), tsquery).desc(),
            LegalPassage.page_number,
            LegalPassage.paragraph_number,
        )
    else:
        statement = statement.where(
            or_(
                LegalPassage.text.ilike(f"%{cleaned}%", escape="\\"),
                LegalPassage.citation.ilike(f"%{cleaned}%", escape="\\"),
            )
        ).order_by(LegalPassage.page_number, LegalPassage.paragraph_number)
    rows = db.execute(statement.limit(limit)).all()
    return [
        PassageHit(
            passage_id=passage.id,
            source_id=source.id,
            source_title=source.title,
            citation=passage.citation,
            anchor=passage.anchor,
            page_number=passage.page_number,
            paragraph_number=passage.paragraph_number,
            text=passage.text,
            source_verified=passage.source_verified,
            professional_review_state=version.professional_review_state,
        )
        for passage, source, version in rows
    ]
