"""PostgreSQL full-text retrieval over governed legal passages.

PostgreSQL uses native English full-text search. SQLite has a bounded fallback
for tests and local development. By default only the version that is current
now is searched, and historical provisions are never presented as current law.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Integer, Select, func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Session

from .legal_versions import VERIFIED_STATES, at_date, select_version
from .models import LegalPassage, LegalSource, LegalSourceVersion


@dataclass(frozen=True)
class PassageHit:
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
    jurisdiction: str = ""
    text_sha256: str = ""


@dataclass(frozen=True)
class RetrievalOutcome:
    """Search result plus an explicit abstention decision.

    The threshold is a floor on the lexical score, not a measure of legal
    correctness. A low score means "no supporting passage found", not "the law
    says nothing".
    """

    hits: list[PassageHit]
    abstained: bool
    reason: str


@dataclass(frozen=True)
class SearchFilters:
    source_id: str | None = None
    version_id: str | None = None
    source_type: str | None = None
    jurisdiction: str | None = None
    as_of: date | None = None
    include_historical: bool = False
    review_state: str = "all"
    limit: int = 10
    offset: int = 0


def _base_query() -> Select[tuple[LegalPassage, LegalSource, LegalSourceVersion]]:
    return (
        select(LegalPassage, LegalSource, LegalSourceVersion)
        .join(LegalSourceVersion, LegalPassage.source_version_id == LegalSourceVersion.id)
        .join(LegalSource, LegalSourceVersion.source_id == LegalSource.id)
        .where(
            LegalSourceVersion.verification_state.in_(VERIFIED_STATES),
            LegalSourceVersion.professional_review_state != "rejected",
            LegalPassage.source_authenticated.is_(True),
        )
    )


def _applicability(version: LegalSourceVersion, moment: datetime) -> str:
    start = version.effective_from
    end = version.effective_to
    if start is not None and start.tzinfo is None:
        start = start.replace(tzinfo=moment.tzinfo)
    if end is not None and end.tzinfo is None:
        end = end.replace(tzinfo=moment.tzinfo)
    if version.version_status == "repealed":
        return "repealed"
    if start is not None and start > moment:
        return "not_yet_effective"
    if end is not None and end <= moment:
        return "historical"
    if version.version_status != "current":
        return "historical"
    return "current"


def _hit(
    passage: LegalPassage,
    source: LegalSource,
    version: LegalSourceVersion,
    moment: datetime,
    score: float = 0.0,
) -> PassageHit:
    return PassageHit(
        passage_id=passage.id,
        source_id=source.id,
        source_title=source.title,
        source_short_title=source.short_title,
        source_type=source.source_type,
        citation=passage.citation,
        anchor=passage.anchor,
        kind=passage.kind,
        section_number=passage.section_number,
        schedule_label=passage.schedule_label,
        page_number=passage.page_number,
        paragraph_number=passage.paragraph_number,
        text=passage.text,
        version_id=version.id,
        version_label=version.version_label,
        version_sha256=version.sha256,
        version_status=version.version_status,
        applicability_state=_applicability(version, moment),
        effective_from=version.effective_from.date().isoformat()
        if version.effective_from
        else None,
        effective_to=version.effective_to.date().isoformat() if version.effective_to else None,
        published_at=version.published_at.date().isoformat() if version.published_at else None,
        amended_at=version.amended_at.date().isoformat() if version.amended_at else None,
        retrieved_at=version.retrieved_at.date().isoformat() if version.retrieved_at else None,
        source_authenticated=passage.source_authenticated,
        professional_review_state=version.professional_review_state,
        passage_review_state=passage.review_state,
        professional_reviewed=version.professional_review_state == "approved"
        and passage.review_state == "accepted",
        source_url=source.canonical_url,
        score=float(score),
        jurisdiction=source.jurisdiction,
        text_sha256=passage.text_sha256,
    )


# Migration 0010 stores the English vector, so ranking does not re-parse every
# candidate row. The expression form costs about 300 ms on 859 passages; the
# stored vector costs about 2 ms.
SEARCH_VECTOR = literal_column("legal_passages.search_vector", TSVECTOR)

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]{2,}")
MAX_QUERY_TOKENS = 12
MAX_WIDEN_TOKENS = 6
STOPWORDS = frozenset(
    {
        "and",
        "or",
        "of",
        "the",
        "a",
        "an",
        "to",
        "in",
        "on",
        "for",
        "by",
        "with",
        "shall",
        "is",
        "are",
        "be",
        "as",
        "that",
        "this",
        "from",
        "at",
        "it",
        "under",
        "any",
    }
)


def _tokens(query: str) -> list[str]:
    words = TOKEN_PATTERN.findall(query.casefold())
    meaningful = [word for word in words if word not in STOPWORDS]
    return (meaningful or words)[:MAX_QUERY_TOKENS]


def _and_tsquery(query: str) -> str:
    """All words must match, with prefix matching for the last word."""
    tokens = _tokens(query)
    return " & ".join(f"{token}:*" for token in tokens)


def _or_tsquery(query: str) -> str:
    """Widening fallback: any word may match. Used without rank ordering."""
    return " | ".join(f"{token}:*" for token in _tokens(query))


def _widen_tokens(query: str) -> list[str]:
    """Use the longest words first for widening.

    Long words are more selective, and every extra OR branch increases the
    number of index entries PostgreSQL must rank. Six words is enough to find
    partial matches without ranking the whole section vocabulary.
    """
    tokens = sorted(_tokens(query), key=lambda token: (-len(token), token))
    return tokens[:MAX_WIDEN_TOKENS]


def _filtered_statement(
    statement: Select[tuple[LegalPassage, LegalSource, LegalSourceVersion]],
    filters: SearchFilters,
) -> Select[tuple[LegalPassage, LegalSource, LegalSourceVersion]]:
    moment = at_date(filters.as_of)
    if filters.version_id:
        statement = statement.where(LegalSourceVersion.id == filters.version_id)
    if filters.source_id:
        statement = statement.where(LegalSource.id == filters.source_id)
    if filters.source_type:
        statement = statement.where(LegalSource.source_type == filters.source_type)
    if filters.jurisdiction:
        statement = statement.where(LegalSource.jurisdiction == filters.jurisdiction)
    if filters.as_of is None and not filters.include_historical:
        statement = statement.where(LegalSourceVersion.version_status == "current")
    elif filters.as_of is not None:
        statement = statement.where(
            or_(
                LegalSourceVersion.effective_from.is_(None),
                LegalSourceVersion.effective_from <= moment,
            ),
            or_(
                LegalSourceVersion.effective_to.is_(None),
                LegalSourceVersion.effective_to > moment,
            ),
        )
    if filters.review_state == "rejected":
        statement = statement.where(LegalPassage.review_state == "rejected")
    else:
        statement = statement.where(LegalPassage.review_state != "rejected")
        if filters.review_state in ("pending", "accepted"):
            statement = statement.where(LegalPassage.review_state == filters.review_state)
    return statement


def passages_by_ids(
    db: Session,
    passage_ids: list[str],
    *,
    filters: SearchFilters | None = None,
) -> list[PassageHit]:
    """Resolve ordered passage ids after applying governed retrieval filters."""
    if not passage_ids:
        return []
    filters = filters or SearchFilters()
    moment = at_date(filters.as_of)
    statement = _filtered_statement(_base_query(), filters).where(LegalPassage.id.in_(passage_ids))
    rows = db.execute(statement).all()
    by_id = {passage.id: (passage, source, version) for passage, source, version in rows}
    hits: list[PassageHit] = []
    for passage_id in passage_ids:
        row = by_id.get(passage_id)
        if row is not None:
            hits.append(_hit(row[0], row[1], row[2], moment))
    return hits


def search_passages(
    db: Session,
    query: str,
    limit: int = 10,
    *,
    filters: SearchFilters | None = None,
    widen: bool = True,
) -> list[PassageHit]:
    filters = filters or SearchFilters(limit=limit)
    cleaned = query.strip()
    if not cleaned:
        return []
    moment = at_date(filters.as_of)
    statement = _filtered_statement(_base_query(), filters)

    if db.get_bind().dialect.name == "postgresql" and _tokens(cleaned):
        vector = SEARCH_VECTOR
        exact = func.to_tsquery("english", _and_tsquery(cleaned))
        rank = func.ts_rank_cd(vector, exact)
        filtered = statement
        exact_statement = (
            filtered.where(vector.op("@@")(exact))
            .add_columns(rank.label("rank"))
            .order_by(
                rank.desc(),
                LegalPassage.page_number,
                LegalPassage.paragraph_number,
            )
        )
        rows = db.execute(exact_statement.offset(filters.offset).limit(filters.limit)).all()
        hits = [
            _hit(passage, source, version, moment, rank_value)
            for passage, source, version, rank_value in rows
        ]
        if widen and len(hits) < filters.limit and filters.offset == 0:
            hits.extend(
                _widen(
                    db,
                    statement_base=filtered,
                    query=" | ".join(f"{token}:*" for token in _widen_tokens(cleaned)),
                    exact_query=_and_tsquery(cleaned),
                    moment=moment,
                    remaining=filters.limit - len(hits),
                )
            )
        return hits[: filters.limit]
    tokens = _tokens(cleaned) or [cleaned]
    token_conditions = [
        or_(
            LegalPassage.text.ilike(f"%{token}%", escape="\\"),
            LegalPassage.citation.ilike(f"%{token}%", escape="\\"),
            LegalPassage.anchor.ilike(f"%{token}%", escape="\\"),
        )
        for token in tokens
    ]
    rows = db.execute(
        statement.where(*token_conditions)
        .order_by(LegalPassage.page_number, LegalPassage.paragraph_number)
        .offset(filters.offset)
        .limit(filters.limit)
    ).all()
    hits = [_hit(passage, source, version, moment) for passage, source, version in rows]
    if widen and len(hits) < filters.limit and filters.offset == 0:
        seen = {hit.passage_id for hit in hits}
        match_count = token_conditions[0].cast(Integer)
        for condition in token_conditions[1:]:
            match_count = match_count + condition.cast(Integer)
        widened = (
            statement.where(or_(*token_conditions))
            .order_by(
                match_count.desc(),
                LegalPassage.page_number,
                LegalPassage.paragraph_number,
            )
            .limit(filters.limit + len(seen))
        )
        for passage, source, version in db.execute(widened).all():
            if passage.id in seen:
                continue
            hits.append(_hit(passage, source, version, moment))
            if len(hits) >= filters.limit:
                break
    return hits[: filters.limit]


def _widen(
    db: Session,
    *,
    statement_base: Select[tuple[LegalPassage, LegalSource, LegalSourceVersion]],
    query: str,
    exact_query: str,
    moment: datetime,
    remaining: int,
) -> list[PassageHit]:
    """Add partial matches when the exact conjunction is too small to fill the page.

    Exact matches are excluded in SQL instead of fetched and filtered in Python,
    so the query returns only new rows. Widening uses at most six selective words
    and the cheaper ``ts_rank``. Exact matches always stay first.
    """
    if remaining <= 0:
        return []
    vector = SEARCH_VECTOR
    broad = func.to_tsquery("english", query)
    exact = func.to_tsquery("english", exact_query)
    rank = func.ts_rank(vector, broad)
    widened = (
        statement_base.where(vector.op("@@")(broad), ~vector.op("@@")(exact))
        .add_columns(rank.label("broad_rank"))
        .order_by(
            rank.desc(),
            LegalPassage.page_number,
            LegalPassage.paragraph_number,
        )
        .limit(remaining)
    )
    return [
        _hit(passage, source, version, moment, broad_rank)
        for passage, source, version, broad_rank in db.execute(widened).all()
    ]


def search_with_abstention(
    db: Session,
    query: str,
    limit: int = 10,
    *,
    min_score: float = 0.0,
    filters: SearchFilters | None = None,
) -> RetrievalOutcome:
    """Return hits only when the best lexical score clears the floor."""
    hits = search_passages(db, query, limit, filters=filters, widen=False)
    if not hits:
        return RetrievalOutcome(hits=[], abstained=True, reason="no_matching_passage")
    best = max(hit.score for hit in hits)
    if best < min_score:
        return RetrievalOutcome(
            hits=[],
            abstained=True,
            reason=f"best_score_below_threshold:{best:.3f}<{min_score:.3f}",
        )
    return RetrievalOutcome(hits=hits, abstained=False, reason="lexical_match")


def _unit_lookup(
    db: Session, source_id: str, anchor: str, *, as_of: date | None
) -> list[PassageHit]:
    version, _ = select_version(db, source_id, as_of=as_of, include_historical=True)
    if version is None:
        return []
    moment = at_date(as_of)
    rows = db.execute(
        _base_query()
        .where(
            LegalPassage.source_version_id == version.id,
            LegalPassage.anchor == anchor,
            LegalPassage.review_state != "rejected",
        )
        .order_by(LegalPassage.page_number, LegalPassage.paragraph_number)
    ).all()
    return [_hit(passage, source, version_row, moment) for passage, source, version_row in rows]


def section_lookup(
    db: Session, source_id: str, section: str, *, as_of: date | None = None
) -> list[PassageHit]:
    return _unit_lookup(db, source_id, f"section:{section.upper()}", as_of=as_of)


def rule_lookup(
    db: Session, source_id: str, rule: str, *, as_of: date | None = None
) -> list[PassageHit]:
    return _unit_lookup(db, source_id, f"rule:{rule}", as_of=as_of)
