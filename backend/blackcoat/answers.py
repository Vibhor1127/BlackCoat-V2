"""Structured legal answers with an independent citation-verification boundary.

An answer is built only from governed passages that retrieval returned. Each
claim quotes one passage exactly and carries its citation. A second, separate
step re-resolves every citation against the source registry and checks that it
points to the same passage. A claim that fails that check is reported as
unsupported, and the answer is not verified.

The drafting path is extractive. No generative model runs: live NVIDIA NIM
inference stays disabled until credentials, model approval and data
authorization exist. The limitations list travels with every answer, so a caller
cannot present the output as verified legal advice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from .citations import verify_citation
from .retrieval import PassageHit, SearchFilters, search_with_abstention

MAX_CLAIMS = 5
MAX_QUOTE_CHARS = 1600

LIMITATIONS = (
    "This is an evidence extract, not legal advice.",
    "Each claim quotes machine-extracted text; professional review may be incomplete.",
    "Statutory text is not an interpretation of how it applies to your facts.",
    "Rates, due dates and procedural extensions are often set by notification and are not covered.",
)


class AnswerError(ValueError):
    """The question or the answer cannot pass the answer boundary."""


@dataclass(frozen=True)
class AnswerClaim:
    text: str
    citation: str
    passage_id: str
    version_sha256: str
    verified: bool
    reason: str


@dataclass(frozen=True)
class AnswerSource:
    passage_id: str
    citation: str
    source_title: str
    anchor: str
    page_number: int
    version_label: str
    version_sha256: str
    applicability_state: str
    professional_reviewed: bool


@dataclass(frozen=True)
class StructuredAnswer:
    question: str
    answer_state: str
    summary: str
    claims: tuple[AnswerClaim, ...]
    sources: tuple[AnswerSource, ...]
    limitations: tuple[str, ...]
    citation_verified: bool
    professional_reviewed: bool
    generated_by: str
    reason: str


@dataclass(frozen=True)
class ClaimCheck:
    citation: str
    passage_id: str
    status: str
    supported: bool
    reason: str


@dataclass(frozen=True)
class VerificationReport:
    verified: bool
    claims: tuple[ClaimCheck, ...]
    unsupported: tuple[str, ...]


def _claim_from_hit(hit: PassageHit) -> AnswerClaim:
    quote = hit.text.strip()
    if len(quote) > MAX_QUOTE_CHARS:
        quote = quote[:MAX_QUOTE_CHARS].rstrip()
    return AnswerClaim(
        text=quote,
        citation=hit.citation,
        passage_id=hit.passage_id,
        version_sha256=hit.version_sha256,
        verified=False,
        reason="not yet independently checked",
    )


def draft_answer(
    db: Session,
    question: str,
    *,
    as_of: date | None = None,
    limit: int = MAX_CLAIMS,
    min_score: float = 0.0,
) -> StructuredAnswer:
    """Build an extractive answer and attach the result of independent checks."""
    cleaned = " ".join(question.split())
    if len(cleaned) < 8:
        raise AnswerError("question must contain at least 8 characters")
    outcome = search_with_abstention(
        db,
        cleaned,
        min(limit, MAX_CLAIMS),
        min_score=min_score,
        filters=SearchFilters(as_of=as_of, limit=min(limit, MAX_CLAIMS)),
    )
    if outcome.abstained or not outcome.hits:
        return StructuredAnswer(
            question=cleaned,
            answer_state="abstained",
            summary="No governed passage supports an answer to this question.",
            claims=(),
            sources=(),
            limitations=LIMITATIONS,
            citation_verified=False,
            professional_reviewed=False,
            generated_by="extractive_baseline",
            reason=outcome.reason,
        )
    hits = outcome.hits[: min(limit, MAX_CLAIMS)]
    sources = tuple(
        AnswerSource(
            passage_id=hit.passage_id,
            citation=hit.citation,
            source_title=hit.source_title,
            anchor=hit.anchor,
            page_number=hit.page_number,
            version_label=hit.version_label,
            version_sha256=hit.version_sha256,
            applicability_state=hit.applicability_state,
            professional_reviewed=hit.professional_reviewed,
        )
        for hit in hits
    )
    answer = StructuredAnswer(
        question=cleaned,
        answer_state="evidence_found",
        summary=(
            f"{len(sources)} governed passage(s) match the question. "
            "Each claim quotes one passage exactly."
        ),
        claims=tuple(_claim_from_hit(hit) for hit in hits),
        sources=sources,
        limitations=LIMITATIONS,
        citation_verified=False,
        professional_reviewed=all(source.professional_reviewed for source in sources),
        generated_by="extractive_baseline",
        reason=outcome.reason,
    )
    report = verify_answer(db, answer, as_of=as_of)
    claims = tuple(
        AnswerClaim(
            text=claim.text,
            citation=claim.citation,
            passage_id=claim.passage_id,
            version_sha256=claim.version_sha256,
            verified=check.supported,
            reason=check.reason,
        )
        for claim, check in zip(answer.claims, report.claims, strict=True)
    )
    return StructuredAnswer(
        question=answer.question,
        answer_state=answer.answer_state,
        summary=answer.summary,
        claims=claims,
        sources=answer.sources,
        limitations=answer.limitations,
        citation_verified=report.verified,
        professional_reviewed=answer.professional_reviewed,
        generated_by=answer.generated_by,
        reason=answer.reason,
    )


def verify_answer(
    db: Session, answer: StructuredAnswer, *, as_of: date | None = None
) -> VerificationReport:
    """Independently re-resolve every claim citation. Never trusts claim fields."""
    checks: list[ClaimCheck] = []
    for claim in answer.claims:
        found = verify_citation(db, claim.citation, as_of=as_of)
        supported = (
            found.passage_id is not None
            and found.passage_id == claim.passage_id
            and found.version_id is not None
        )
        checks.append(
            ClaimCheck(
                citation=claim.citation,
                passage_id=claim.passage_id,
                status=found.status,
                supported=supported,
                reason=found.reason,
            )
        )
    unsupported = tuple(check.citation for check in checks if not check.supported)
    return VerificationReport(
        verified=bool(checks) and not unsupported,
        claims=tuple(checks),
        unsupported=unsupported,
    )
