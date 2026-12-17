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


@dataclass(frozen=True)
class EvidenceGroundedAnswer:
    """Structured legal response with explicit blockers and no invented conclusion."""

    question: str
    answer_state: str
    legal_issue: str
    established_facts: tuple[str, ...]
    disputed_facts: tuple[str, ...]
    relevant_evidence: tuple[dict[str, object], ...]
    exact_passages: tuple[dict[str, object], ...]
    applicable_legal_period: dict[str, object]
    jurisdictional_considerations: tuple[str, ...]
    supporting_authorities: tuple[dict[str, object], ...]
    adverse_authorities: tuple[dict[str, object], ...]
    statutory_chain: tuple[dict[str, object], ...]
    missing_information: tuple[str, ...]
    uncertainty: tuple[str, ...]
    professional_review_required: bool
    citation_verified: bool
    blockers: tuple[str, ...]
    limitations: tuple[str, ...]
    generated_by: str = "deterministic_evidence_boundary"


def build_evidence_grounded_answer(
    db: Session,
    question: str,
    *,
    as_of: date | None = None,
    jurisdiction: str | None = None,
    limit: int = MAX_CLAIMS,
) -> EvidenceGroundedAnswer:
    """Build the FACT-to-REMEDY boundary from governed passages only.

    Matter facts, evidence and adverse authority are not invented. Missing
    matter input is surfaced as a blocker. The authority chain stops before a
    legal conclusion when the judicial corpus or professional review is absent.
    """
    cleaned = " ".join(question.split())
    if len(cleaned) < 8:
        raise AnswerError("question must contain at least 8 characters")
    filters = SearchFilters(as_of=as_of, jurisdiction=jurisdiction, limit=min(limit, MAX_CLAIMS))
    outcome = search_with_abstention(db, cleaned, min(limit, MAX_CLAIMS), filters=filters)
    if outcome.abstained or not outcome.hits:
        return EvidenceGroundedAnswer(
            question=cleaned,
            answer_state="abstained",
            legal_issue=cleaned,
            established_facts=(),
            disputed_facts=(),
            relevant_evidence=(),
            exact_passages=(),
            applicable_legal_period={
                "as_of": as_of.isoformat() if as_of else None,
                "jurisdiction_filter": jurisdiction,
                "note": "No passage was returned, so no applicable period is asserted.",
            },
            jurisdictional_considerations=(jurisdiction,) if jurisdiction else (),
            supporting_authorities=(),
            adverse_authorities=(),
            statutory_chain=(),
            missing_information=("No governed provision matched the question.",),
            uncertainty=("Abstained because no supporting passage was found.",),
            professional_review_required=True,
            citation_verified=False,
            blockers=("INSUFFICIENT_GOVERNED_EVIDENCE",),
            limitations=LIMITATIONS,
        )

    exact_passages: list[dict[str, object]] = []
    supporting: list[dict[str, object]] = []
    blockers: list[str] = []
    missing: list[str] = []
    uncertainty: list[str] = []
    verified_all = True
    jurisdictions: set[str] = set()
    periods: set[str] = set()
    for hit in outcome.hits[: min(limit, MAX_CLAIMS)]:
        found = verify_citation(db, hit.citation, as_of=as_of)
        citation_ok = (
            found.passage_id is not None
            and found.passage_id == hit.passage_id
            and found.version_id == hit.version_id
            and found.source_authenticated
        )
        verified_all = verified_all and citation_ok
        exact_passages.append(
            {
                "passage_id": hit.passage_id,
                "citation": hit.citation,
                "source_title": hit.source_title,
                "anchor": hit.anchor,
                "version_label": hit.version_label,
                "version_sha256": hit.version_sha256,
                "applicability_state": hit.applicability_state,
                "effective_from": hit.effective_from,
                "effective_to": hit.effective_to,
                "exact_text": hit.text,
                "citation_identity_verified": citation_ok,
                "professional_reviewed": hit.professional_reviewed,
                "jurisdiction": hit.jurisdiction,
            }
        )
        if hit.jurisdiction:
            jurisdictions.add(hit.jurisdiction)
        period_label = hit.version_label or hit.effective_from or "not stated"
        periods.add(period_label)
        supporting.append(
            {
                "kind": "statutory_provision",
                "citation": hit.citation,
                "passage_id": hit.passage_id,
                "verification": "source_authenticated" if citation_ok else "failed_verification",
                "professional_reviewed": hit.professional_reviewed,
            }
        )
        if not hit.professional_reviewed:
            blockers.append("PROFESSIONAL_REVIEW_INCOMPLETE")
        if hit.applicability_state != "current" and as_of is None:
            blockers.append("NON_CURRENT_PROVISION")

    blockers.extend(
        [
            "NO_VERIFIED_JUDICIAL_AUTHORITY_LINKED",
            "ADVERSE_AUTHORITY_SEARCH_INCOMPLETE",
            "FACTS_NOT_ESTABLISHED_FOR_APPLICATION",
        ]
    )
    missing.extend(
        [
            "Matter-specific established and disputed facts are not supplied to this boundary.",
            "Documentary evidence linked to the matter is not supplied to this boundary.",
            "A professionally reviewed adversarial authority search is not complete.",
            "The judicial corpus remains incomplete; no judgment or conclusion is invented.",
        ]
    )
    uncertainty.extend(
        [
            "Each passage is quoted exactly; this is not an interpretation of how it applies.",
            "Supporting authority here means a hash-authenticated statutory passage only.",
            "Missing or contrary authority may change the legal position.",
        ]
    )
    chain = (
        {
            "step": "FACT",
            "state": "blocked",
            "value": "No matter-specific established or disputed facts were supplied.",
        },
        {
            "step": "EVIDENCE",
            "state": "governed_passages_only",
            "value": f"{len(exact_passages)} exact governed passage(s) with version hashes.",
        },
        {"step": "LEGAL_ISSUE", "state": "framed", "value": cleaned},
        {
            "step": "STATUTORY_PROVISION",
            "state": "source_authenticated" if verified_all else "verification_failed",
            "citations": [hit.citation for hit in outcome.hits],
        },
        {
            "step": "VERIFIED_AUTHORITY",
            "state": "blocked",
            "value": "Statutory text is authenticated; no verified judgment is linked.",
        },
        {
            "step": "APPLICATION_TO_FACTS",
            "state": "blocked",
            "value": "Not performed because established facts are absent.",
        },
        {
            "step": "COUNTERARGUMENT",
            "state": "blocked",
            "value": "Adverse authority analysis is incomplete.",
        },
        {
            "step": "REMEDY",
            "state": "blocked",
            "value": "No remedy is proposed by this boundary.",
        },
    )
    limitations = LIMITATIONS + (
        "This structured boundary abstains from legal conclusions without reviewed facts "
        "and authority.",
        "A lawyer must apply the law to verified facts and approve any draft or filing.",
    )
    return EvidenceGroundedAnswer(
        question=cleaned,
        answer_state="evidence_boundary",
        legal_issue=cleaned,
        established_facts=(),
        disputed_facts=(),
        relevant_evidence=(),
        exact_passages=tuple(exact_passages),
        applicable_legal_period={
            "as_of": as_of.isoformat() if as_of else None,
            "version_labels": sorted(periods),
            "jurisdictions": sorted(jurisdictions),
            "note": "Applicability is version- and date-controlled, not a merits conclusion.",
        },
        jurisdictional_considerations=tuple(sorted(jurisdictions)),
        supporting_authorities=tuple(supporting),
        adverse_authorities=(),
        statutory_chain=chain,
        missing_information=tuple(dict.fromkeys(missing)),
        uncertainty=tuple(dict.fromkeys(uncertainty)),
        professional_review_required=True,
        citation_verified=verified_all and bool(exact_passages),
        blockers=tuple(dict.fromkeys(blockers)),
        limitations=limitations,
    )
