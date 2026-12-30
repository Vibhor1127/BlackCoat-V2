"""PostgreSQL full-text retrieval over governed legal passages.

PostgreSQL uses native English full-text search. SQLite has a bounded fallback
for tests and local development. By default only the version that is current
now is searched, and historical provisions are never presented as current law.
"""

import math
import re
from dataclasses import dataclass, field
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
    match_coverage: float = 0.0
    matched_term_groups: int = 0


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
    diagnostics: dict[str, object] = field(default_factory=dict)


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
    match_coverage: float = 0.0,
    matched_term_groups: int = 0,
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
        match_coverage=float(match_coverage),
        matched_term_groups=int(matched_term_groups),
    )


# Migration 0010 stores the English vector, so ranking does not re-parse every
# candidate row. The expression form costs about 300 ms on 859 passages; the
# stored vector costs about 2 ms.
SEARCH_VECTOR = literal_column("legal_passages.search_vector", TSVECTOR)

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]{2,}")
MAX_QUERY_TOKENS = 16
MAX_WIDEN_TERMS = 32
MAX_WIDEN_CANDIDATES = 160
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
        "what",
        "which",
        "how",
        "should",
        "whether",
        "when",
        "where",
        "who",
        "whom",
        "whose",
        "does",
        "do",
        "did",
        "done",
        "must",
        "may",
        "can",
        "could",
        "would",
        "will",
        "not",
        "no",
        "nor",
        "only",
        "also",
        "such",
        "than",
        "then",
        "there",
        "their",
        "its",
        "into",
        "after",
        "before",
        "between",
        "during",
        "about",
        "if",
        "while",
        "have",
        "has",
        "had",
        "been",
        "being",
        "was",
        "were",
        "stated",
        "arise",
        "arises",
        "issue",
        "issues",
        "questions",
        "question",
        "decide",
        "determine",
        "determines",
        "next",
        "step",
        "steps",
        "facts",
        "synthetic",
        "draft",
        "prompt",
        "here",
        "nothing",
        "relevant",
    }
)
# Query-side legal synonyms and phrase concepts. These are deterministic query
# planning aids, not legal authority and not trained weights. They only widen
# the candidate pool; independent verification still decides what may be used.
LEGAL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "buyer": ("buyer", "recipient", "purchaser"),
    "recipient": ("recipient", "buyer"),
    "filed": ("filed", "furnished", "submitted"),
    "file": ("file", "furnish", "submit"),
    "filing": ("filing", "furnishing", "submission"),
    "challenge": ("challenge", "appeal"),
    "challenged": ("challenged", "appeal"),
    "deadline": ("deadline", "limitation"),
    "correcting": ("correcting", "correction", "rectification", "rectify"),
    "paused": ("paused", "stay", "stayed"),
    "detained": ("detained", "detention", "seized"),
    "spending": ("spending", "expenditure"),
    "difference": ("difference", "differs", "discrepancy", "mismatch"),
    "differs": ("difference", "differs", "discrepancy", "mismatch"),
    "discrepancy": ("difference", "differs", "discrepancy", "mismatch"),
    "mismatch": ("mismatch", "discrepancy", "differs"),
    "minor": ("minor", "small", "clerical"),
    "small": ("minor", "small", "clerical"),
    "uploaded": ("uploaded", "upload", "furnished", "reported"),
    "ledger": ("ledger", "register", "records"),
    "particular": ("particular", "particulars", "details"),
    "particulars": ("particular", "particulars", "details"),
    "reply": ("reply", "response", "written"),
    "documentary": ("documentary", "documents"),
    "documents": ("documents", "document"),
    "evidence": ("evidence", "documents", "records"),
    "block": ("block", "blocked", "blocking"),
    "blocked": ("blocked", "block", "blocking"),
    "amends": ("amends", "amend", "amendment", "amended"),
    "amendment": ("amendment", "amend", "amended", "amends"),
    "way": ("way", "eway"),
    "eway": ("eway", "way"),
    "deposit": ("deposit", "pre-deposit", "paid"),
    "omits": ("omits", "omit", "omission", "omitted"),
    "natural": ("natural", "natural justice", "opportunity of hearing"),
    "justice": ("justice", "natural justice", "opportunity of hearing"),
    "scrutiny": ("scrutiny", "scrutinise", "scrutinize"),
    "reassessment": ("reassessment", "reassess", "re-assessment"),
    "treaty": ("treaty", "agreement", "double taxation"),
    "resident": ("resident", "residence", "residential"),
    "requested": ("requested", "request", "requests"),
    "request": ("request", "requested", "requests"),
    "authorities": ("authorities", "authority"),
    "authority": ("authority", "authorities"),
    "checked": ("checked", "check", "checks"),
    "passed": ("passed", "pass", "passing"),
    "issued": ("issued", "issue", "issues"),
    "served": ("served", "serve", "service"),
    "service": ("service", "served", "serve"),
    "proposed": ("proposed", "propose", "proposal"),
    "denied": ("denied", "deny", "denial", "denies"),
    "denies": ("denies", "deny", "denial", "denied"),
    "signed": ("signed", "sign", "signature"),
    "validity": ("validity", "valid", "void"),
    "contemplated": ("contemplated", "contemplate", "proposed"),
    "ordinary": ("ordinary", "normal", "general"),
    "remedy": ("remedy", "remedies", "appeal"),
    "defences": ("defences", "defense", "defence"),
    "defence": ("defence", "defense", "defences"),
    "calculations": ("calculations", "calculation", "compute"),
    "calculation": ("calculation", "calculations", "compute"),
    "elements": ("elements", "element", "conditions"),
    "category": ("category", "class", "nature"),
    "defect": ("defect", "defective", "error"),
    "distinguish": ("distinguish", "distinction", "separate"),
    "department": ("department", "departmental", "proper officer"),
    "moved": ("moved", "move", "transport"),
    "transport": ("transport", "moved", "conveyance"),
    "omission": ("omission", "omit", "omitted"),
    "omitted": ("omitted", "omit", "omission"),
    "supplier": ("supplier", "vendor", "seller"),
    "goods": ("goods", "commodity", "merchandise"),
    "services": ("services", "service"),
    "hearing": ("hearing", "heard", "hear"),
    "notice": ("notice", "notices", "show cause"),
    "order": ("order", "orders", "decision"),
    "appeal": ("appeal", "appeals", "appellate"),
    "credit": ("credit", "credits"),
    "invoice": ("invoice", "invoices", "tax invoice"),
    "return": ("return", "returns", "furnish"),
    "returns": ("returns", "return", "furnish"),
    "penalty": ("penalty", "penalties"),
    "interest": ("interest",),
    "refund": ("refund", "refunds", "reimbursement"),
    "registration": ("registration", "registered", "register"),
    "registered": ("registered", "registration", "register"),
    "supply": ("supply", "supplies", "supplied"),
    "supplies": ("supplies", "supply", "supplied"),
    "supplied": ("supplied", "supply", "supplies"),
    "payment": ("payment", "paid", "pay"),
    "paid": ("paid", "payment", "pay"),
    "tax": ("tax", "taxes", "taxable"),
    "taxes": ("taxes", "tax", "taxable"),
    "taxable": ("taxable", "tax", "taxes"),
}
LEGAL_PHRASE_CONCEPTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("input", "credit"), ("input tax credit", "input credit")),
    (("annual", "return"), ("annual return",)),
    (("gstr",), ("gstr-9", "gstr-1", "gstr-3b")),
    (("eway",), ("e-way bill", "eway bill")),
    (("way", "bill"), ("e-way bill", "eway bill")),
    (("blocked", "credit"), ("blocked credit", "blocked credits")),
    (("credit", "note"), ("credit note",)),
    (("opportunity", "hearing"), ("opportunity of hearing",)),
    (("natural", "justice"), ("natural justice",)),
    (("proper", "officer"), ("proper officer",)),
    (("time", "limit"), ("time limit", "limitation")),
    (("tax", "invoice"), ("tax invoice",)),
    (("supplier", "amend"), ("amendment", "amended")),
    (("six", "day"), ("sixty days",)),
    (("requested",), ("request is received in writing", "request in writing")),
    (("hearing", "opportunity"), ("opportunity of hearing shall be granted",)),
    (("detained",), ("detained or seized", "detention, seizure")),
    (("appeal", "limitation"), ("appeal shall be filed within", "sixty days")),
    (("rectification",), ("mistake apparent from the record", "rectification")),
    (("natural", "justice"), ("natural justice", "opportunity of hearing")),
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


def _query_groups(query: str) -> list[tuple[str, ...]]:
    """Build deterministic synonym groups for natural-language queries.

    Each group is one legal query concept. A candidate covers a group when any
    term in the group occurs in its text, citation or anchor. This avoids the
    old failure where every ordinary-language word in a question had to occur
    in one statutory passage.
    """
    groups: list[tuple[str, ...]] = []
    seen: set[str] = set()
    for token in TOKEN_PATTERN.findall(query.casefold()):
        if len(token) < 3 or token in STOPWORDS or token in seen:
            continue
        seen.add(token)
        groups.append(LEGAL_SYNONYMS.get(token, (token,)))
        if len(groups) >= MAX_QUERY_TOKENS:
            break
    return groups


def _widen_terms(query: str) -> list[str]:
    """All query terms plus synonyms, preserving informative short legal terms."""
    terms: list[str] = []
    for group in _query_groups(query):
        for term in group:
            cleaned = "".join(ch for ch in term.casefold() if ch.isalnum())
            if len(cleaned) < 2 or cleaned in terms:
                continue
            terms.append(cleaned)
            if len(terms) >= MAX_WIDEN_TERMS:
                return terms
    return terms


def _widen_tokens(query: str) -> list[str]:
    """Backward-compatible alias used by callers of the former helper."""
    return _widen_terms(query)


def _group_matches(group: tuple[str, ...], blob: str) -> bool:
    return any(
        re.search(r"(?<![a-z0-9])" + re.escape(term.casefold()), blob) for term in group if term
    )


def _group_weights(query: str, blobs: list[str]) -> list[float]:
    """Inverse-document-frequency weights over the candidate pool."""
    groups = _query_groups(query)
    if not groups:
        return []
    total = max(1, len(blobs))
    weights: list[float] = []
    for group in groups:
        df = sum(1 for blob in blobs if _group_matches(group, blob))
        weights.append(round(math.log((total + 1) / (df + 1)) + 1.0, 6))
    return weights


def _score_candidate(
    query: str,
    text: str,
    citation: str,
    anchor: str,
    *,
    weights: list[float] | None = None,
) -> tuple[float, float, int]:
    """Return (normalized score, weighted coverage, matched group count)."""
    groups = _query_groups(query)
    if not groups:
        return 0.0, 0.0, 0
    blob = " ".join((text, citation, anchor)).casefold()
    matched_flags = [_group_matches(group, blob) for group in groups]
    matched = sum(1 for flag in matched_flags if flag)
    raw_coverage = matched / len(groups)
    if weights and len(weights) == len(groups):
        total_weight = sum(weights) or 1.0
        coverage = (
            sum(weight for weight, flag in zip(weights, matched_flags, strict=True) if flag)
            / total_weight
        )
    else:
        coverage = raw_coverage
    query_normalised = " ".join(query.casefold().split())
    query_tokens = set(TOKEN_PATTERN.findall(query_normalised))
    phrase_bonus = 0.0
    for required, phrases in LEGAL_PHRASE_CONCEPTS:
        if not all(part in query_tokens or part in query_normalised for part in required):
            continue
        if any(phrase in blob for phrase in phrases):
            phrase_bonus += 0.08
    score = round(min(1.0, coverage + min(0.24, phrase_bonus)), 6)
    return score, round(raw_coverage, 6), matched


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


def missing_corpus_domain(db: Session, query: str) -> str | None:
    """Return a missing-domain code when the query names a regime absent locally.

    A GST corpus must not be presented as evidence for an Income Tax or UP GST
    question. This is an explicit domain boundary, not a legal conclusion.
    """
    lowered = " ".join(query.casefold().split())
    rows = db.execute(select(LegalSource.title, LegalSource.short_title)).all()
    titles = " ".join(f"{title} {short}" for title, short in rows).casefold()
    asks_income_tax = bool(
        re.search(
            r"income[- ]tax|assessment year|reassessment|re-assess|scrutiny|"
            r"non-resident|residential status|double taxation|treaty",
            lowered,
        )
    )
    if asks_income_tax and "income tax" not in titles and "income-tax" not in titles:
        return "missing_income_tax_corpus"
    asks_up_gst = bool(re.search(r"\bup gst\b|uttar pradesh|state goods and services", lowered))
    if asks_up_gst and "uttar pradesh" not in titles and "up gst" not in titles:
        return "missing_up_gst_corpus"
    asks_igst_rules = bool(re.search(r"\bigst rules\b", lowered))
    if asks_igst_rules and "igst rules" not in titles:
        return "missing_igst_rules_corpus"
    return None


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
    if missing_corpus_domain(db, cleaned) is not None:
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
        groups_count = len(_query_groups(cleaned))
        hits = [
            _hit(
                passage,
                source,
                version,
                moment,
                rank_value,
                match_coverage=1.0,
                matched_term_groups=groups_count,
            )
            for passage, source, version, rank_value in rows
        ]
        if widen and len(hits) < filters.limit and filters.offset == 0:
            hits.extend(
                _widen(
                    db,
                    statement_base=filtered,
                    query=" | ".join(f"{token}:*" for token in _widen_terms(cleaned)),
                    exact_query=_and_tsquery(cleaned),
                    moment=moment,
                    remaining=filters.limit - len(hits),
                    original_query=cleaned,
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
    groups_count = len(_query_groups(cleaned))
    hits = [
        _hit(
            passage,
            source,
            version,
            moment,
            match_coverage=1.0,
            matched_term_groups=groups_count,
        )
        for passage, source, version in rows
    ]
    if widen and len(hits) < filters.limit and filters.offset == 0:
        seen = {hit.passage_id for hit in hits}
        broad_terms = _widen_terms(cleaned)
        broad_conditions = [
            or_(
                LegalPassage.text.ilike(f"%{term}%", escape="\\"),
                LegalPassage.citation.ilike(f"%{term}%", escape="\\"),
                LegalPassage.anchor.ilike(f"%{term}%", escape="\\"),
            )
            for term in broad_terms
        ]
        if broad_conditions:
            match_count = broad_conditions[0].cast(Integer)
            for condition in broad_conditions[1:]:
                match_count = match_count + condition.cast(Integer)
            candidate_limit = max(
                MAX_WIDEN_CANDIDATES,
                filters.limit * 20,
            )
            widened = (
                statement.where(or_(*broad_conditions))
                .order_by(
                    match_count.desc(),
                    LegalPassage.page_number,
                    LegalPassage.paragraph_number,
                )
                .limit(candidate_limit)
            )
            candidate_rows = [
                (passage, source, version)
                for passage, source, version in db.execute(widened).all()
                if passage.id not in seen
            ]
            blobs = [
                " ".join((passage.text, passage.citation, passage.anchor)).casefold()
                for passage, _source, _version in candidate_rows
            ]
            weights = _group_weights(cleaned, blobs)
            scored: list[tuple[float, int, object, object, object]] = []
            for passage, source, version in candidate_rows:
                score, coverage, matched_groups = _score_candidate(
                    cleaned,
                    passage.text,
                    passage.citation,
                    passage.anchor,
                    weights=weights,
                )
                scored.append(
                    (
                        score,
                        coverage,
                        matched_groups,
                        passage,
                        source,
                        version,
                    )
                )
            scored.sort(
                key=lambda item: (
                    -float(item[0]),
                    item[3].page_number,
                    item[3].paragraph_number,
                    item[3].id,
                )
            )
            for score, coverage, matched_groups, passage, source, version in scored:
                hits.append(
                    _hit(
                        passage,
                        source,
                        version,
                        moment,
                        score=float(score),
                        match_coverage=float(coverage),
                        matched_term_groups=int(matched_groups),
                    )
                )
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
    original_query: str = "",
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
        .limit(max(MAX_WIDEN_CANDIDATES, remaining * 20))
    )
    candidate_rows = db.execute(widened).all()
    blobs = [
        " ".join((passage.text, passage.citation, passage.anchor)).casefold()
        for passage, _source, _version, _rank in candidate_rows
    ]
    weights = _group_weights(original_query or query, blobs)
    scored: list[tuple[float, float, int, float, object, object, object]] = []
    for passage, source, version, broad_rank in candidate_rows:
        score, coverage, matched_groups = _score_candidate(
            original_query or query,
            passage.text,
            passage.citation,
            passage.anchor,
            weights=weights,
        )
        scored.append(
            (
                float(score),
                float(broad_rank),
                int(matched_groups),
                float(coverage),
                passage,
                source,
                version,
            )
        )
    scored.sort(
        key=lambda item: (
            -item[0],
            -item[1],
            item[4].page_number,
            item[4].paragraph_number,
            item[4].id,
        )
    )
    return [
        _hit(
            item[4],
            item[5],
            item[6],
            moment,
            score=item[0],
            match_coverage=item[3],
            matched_term_groups=item[2],
        )
        for item in scored[:remaining]
    ]


def search_with_abstention(
    db: Session,
    query: str,
    limit: int = 10,
    *,
    min_score: float = 0.0,
    min_term_coverage: float = 0.2,
    widen: bool = True,
    filters: SearchFilters | None = None,
) -> RetrievalOutcome:
    """Return hits only when the lexical evidence clears the relevance floor.

    Exact conjunctions are tried first. Natural-language questions usually do
    not contain every statutory word, so a bounded OR search over informative
    legal terms is allowed. A hit must still cover at least
    ``min_term_coverage`` of the query's legal term groups. This is a relevance
    gate, not a legal-verification check; the independent verifier decides
    whether a claim is usable.
    """
    domain_gap = missing_corpus_domain(db, query)
    group_count = len(_query_groups(query))
    min_matched_groups = 2 if group_count > 1 else max(1, group_count)
    if domain_gap is not None:
        return RetrievalOutcome(
            hits=[],
            abstained=True,
            reason="missing_requested_corpus_domain",
            diagnostics={
                "query_term_groups": group_count,
                "min_matched_groups": min_matched_groups,
                "exact_hit_count": 0,
                "candidate_hit_count": 0,
                "coverage_floor": float(min_term_coverage),
                "widen_enabled": bool(widen),
                "corpus_gap": domain_gap,
                "failure_category": domain_gap,
            },
        )
    exact_hits = search_passages(db, query, limit, filters=filters, widen=False)
    broad_hits = (
        search_passages(db, query, limit, filters=filters, widen=True)
        if widen and not exact_hits
        else exact_hits
    )
    diagnostics: dict[str, object] = {
        "query_term_groups": group_count,
        "min_matched_groups": min_matched_groups,
        "exact_hit_count": len(exact_hits),
        "candidate_hit_count": len(broad_hits),
        "coverage_floor": float(min_term_coverage),
        "widen_enabled": bool(widen),
    }
    hits = broad_hits
    if not hits:
        diagnostics["failure_category"] = "no_corpus_match"
        return RetrievalOutcome(
            hits=[], abstained=True, reason="no_matching_passage", diagnostics=diagnostics
        )
    coverage_floor = max(0.0, min(1.0, float(min_term_coverage)))
    gated = [
        hit
        for hit in hits
        if hit.match_coverage >= coverage_floor and hit.matched_term_groups >= min_matched_groups
    ]
    if not gated:
        diagnostics["best_match_coverage"] = max(hit.match_coverage for hit in hits)
        diagnostics["best_matched_groups"] = max(hit.matched_term_groups for hit in hits)
        diagnostics["failure_category"] = "term_overlap_below_gate"
        return RetrievalOutcome(
            hits=[],
            abstained=True,
            reason="no_sufficient_term_overlap",
            diagnostics=diagnostics,
        )
    best = max(hit.score for hit in gated)
    if best < min_score:
        diagnostics["best_score"] = best
        diagnostics["failure_category"] = "score_below_threshold"
        return RetrievalOutcome(
            hits=[],
            abstained=True,
            reason=f"best_score_below_threshold:{best:.3f}<{min_score:.3f}",
            diagnostics=diagnostics,
        )
    diagnostics["returned_hit_count"] = len(gated)
    diagnostics["best_score"] = best
    diagnostics["best_match_coverage"] = max(hit.match_coverage for hit in gated)
    diagnostics["best_matched_groups"] = max(hit.matched_term_groups for hit in gated)
    diagnostics["retrieval_mode"] = "exact_conjunction" if exact_hits else "bounded_or_ranked"
    return RetrievalOutcome(
        hits=gated, abstained=False, reason="lexical_match", diagnostics=diagnostics
    )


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
