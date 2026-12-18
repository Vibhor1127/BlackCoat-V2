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

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from .applicability import (
    ApplicabilityContext,
    assess_candidate,
    metadata_from_hit,
    rank_candidates,
)
from .citations import verify_citation
from .models import LegalPassage, LegalSourceVersion
from .retrieval import PassageHit, SearchFilters, search_with_abstention
from .verification_integration import (
    ENGINE as VERIFIER_ENGINE,
)
from .verification_integration import (
    verify_grounded_passages,
    verify_structured_claim,
)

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
    independent_verification: dict[str, object] = field(default_factory=dict)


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
    independent_claims = []
    for claim in answer.claims:
        check, _meta = verify_structured_claim(
            db,
            claim_id=f"claim:{claim.passage_id}",
            citation=claim.citation,
            passage_id=claim.passage_id,
            quoted_text=claim.text,
            version_sha256=claim.version_sha256,
            as_of=as_of,
        )
        independent_claims.append(check)
    withheld = [item["claim_id"] for item in independent_claims if item["status"] == "withheld"]
    independent = {
        "engine": VERIFIER_ENGINE,
        "claims": independent_claims,
        "withheld_claim_ids": withheld,
        "approval_blocked": bool(withheld),
        "approval_blockers": [
            f"{item['claim_id']}:{issue['code']}"
            for item in independent_claims
            if item["status"] == "withheld"
            for issue in item["issues"]
        ],
        "dimensions": {
            "citation_authenticity": {
                "state": "verified" if not withheld else "failed",
            },
            "professional_approval": {
                "state": "blocked" if withheld else "ready",
                "required": True,
            },
        },
    }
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
        independent_verification=independent,
    )


def verify_answer(
    db: Session, answer: StructuredAnswer, *, as_of: date | None = None
) -> VerificationReport:
    """Independently re-resolve every claim citation and exact text."""
    checks: list[ClaimCheck] = []
    for claim in answer.claims:
        found = verify_citation(db, claim.citation, as_of=as_of)
        reason = found.reason
        supported = (
            found.passage_id is not None
            and found.passage_id == claim.passage_id
            and found.version_id is not None
        )
        passage = db.get(LegalPassage, claim.passage_id)
        version = db.get(LegalSourceVersion, found.version_id) if found.version_id else None
        if supported and passage is not None and version is not None:
            if claim.version_sha256 and version.sha256 != claim.version_sha256:
                supported = False
                reason = "version_hash_mismatch"
            elif (
                claim.text
                and " ".join(claim.text.split()).casefold()
                not in " ".join(passage.text.split()).casefold()
            ):
                supported = False
                reason = "quote_not_in_passage"
        checks.append(
            ClaimCheck(
                citation=claim.citation,
                passage_id=claim.passage_id,
                status=found.status,
                supported=supported,
                reason=reason,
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
    proposition_checks: tuple[dict[str, object], ...] = ()
    unsupported_propositions: tuple[str, ...] = ()
    propositions_verified: bool = False
    generated_by: str = "deterministic_evidence_boundary"
    independent_verification: dict[str, object] = field(default_factory=dict)
    approval_blocked: bool = True
    approval_blockers: tuple[str, ...] = ()
    retrieval_diagnostics: dict[str, object] = field(default_factory=dict)


def verify_grounded_propositions(
    db: Session,
    propositions: Sequence[dict[str, str]],
    *,
    allowed_passages: tuple[dict[str, object], ...],
    as_of: date | None = None,
) -> tuple[tuple[dict[str, object], ...], tuple[str, ...]]:
    """Reject legal propositions not tied to an exact, verified passage in the answer.

    A proposition must cite a passage returned by the grounded boundary, the
    citation must verify independently, and any statutory section or number in
    the proposition must appear in that exact passage. This is a conservative
    support check, not a merits conclusion.
    """
    allowed = {str(row.get("passage_id")): row for row in allowed_passages}
    checks: list[dict[str, object]] = []
    rejected: list[str] = []
    citation_pattern = re.compile(r"(?i)\b(?:section|sec\.?|rule|s\.)\s*\d{1,3}[A-Z]?")
    number_pattern = re.compile(r"\d+(?:\.\d+)?")
    for item in propositions:
        text = " ".join(str(item.get("text", "")).split())
        citation = " ".join(str(item.get("citation", "")).split())
        reason = "proposition_supported_by_exact_passage"
        passage_id: str | None = None
        supported = False
        if not text or not citation:
            reason = "proposition_or_citation_missing"
        else:
            found = verify_citation(db, citation, as_of=as_of)
            passage_id = found.passage_id
            passage = allowed.get(str(passage_id)) if passage_id else None
            exact_text = str(passage.get("exact_text", "")) if passage else ""
            if passage_id is None or not found.source_authenticated:
                reason = "citation_not_authenticated"
            elif passage is None:
                reason = "passage_not_in_grounded_answer"
            elif not exact_text.strip():
                reason = "exact_passage_missing"
            else:
                prop_refs = {match.group(0).casefold() for match in citation_pattern.finditer(text)}
                passage_refs = {
                    match.group(0).casefold()
                    for match in citation_pattern.finditer(citation + " " + exact_text)
                }
                prop_numbers = set(number_pattern.findall(text))
                passage_numbers = set(number_pattern.findall(exact_text))
                if prop_refs - passage_refs:
                    reason = "proposition_adds_uncited_statutory_reference"
                elif prop_numbers - passage_numbers:
                    reason = "proposition_adds_number_not_in_exact_passage"
                else:
                    supported = True
        checks.append(
            {
                "proposition": text,
                "citation": citation,
                "passage_id": passage_id,
                "supported": supported,
                "reason": reason,
            }
        )
        if not supported:
            rejected.append(text or citation or "empty proposition")
    return tuple(checks), tuple(rejected)


def build_evidence_grounded_answer(
    db: Session,
    question: str,
    *,
    as_of: date | None = None,
    jurisdiction: str | None = None,
    limit: int = MAX_CLAIMS,
    propositions: Sequence[dict[str, str]] = (),
    matter_context: dict[str, object] | None = None,
) -> EvidenceGroundedAnswer:
    """Build the FACT-to-REMEDY boundary from governed passages only.

    Matter facts, evidence and adverse authority are not invented. Missing
    matter input is surfaced as a blocker. The authority chain stops before a
    legal conclusion when the judicial corpus or professional review is absent.
    """
    cleaned = " ".join(question.split())
    if len(cleaned) < 8:
        raise AnswerError("question must contain at least 8 characters")
    context = matter_context or {}
    established_facts = tuple(str(item) for item in context.get("established_facts", ()))
    disputed_facts = tuple(str(item) for item in context.get("disputed_facts", ()))
    relevant_evidence = tuple(context.get("relevant_evidence", ()))
    legal_issues = tuple(str(item) for item in context.get("legal_issues", ()))
    missing_context = tuple(str(item) for item in context.get("missing_information", ()))
    context_supporting = tuple(context.get("supporting_authorities", ()))
    context_adverse = tuple(context.get("adverse_authorities", ()))
    legal_issue = "; ".join(legal_issues) if legal_issues else cleaned
    requested_limit = min(limit, MAX_CLAIMS)
    candidate_limit = min(max(requested_limit * 3, requested_limit), 15)
    filters = SearchFilters(as_of=as_of, jurisdiction=jurisdiction, limit=candidate_limit)
    outcome = search_with_abstention(db, cleaned, candidate_limit, filters=filters)
    if outcome.abstained or not outcome.hits:
        prop_checks, rejected = verify_grounded_propositions(
            db, propositions, allowed_passages=(), as_of=as_of
        )
        return EvidenceGroundedAnswer(
            question=cleaned,
            answer_state="abstained",
            legal_issue=legal_issue,
            established_facts=established_facts,
            disputed_facts=disputed_facts,
            relevant_evidence=relevant_evidence,
            exact_passages=(),
            applicable_legal_period={
                "as_of": as_of.isoformat() if as_of else None,
                "jurisdiction_filter": jurisdiction,
                "note": "No passage was returned, so no applicable period is asserted.",
            },
            jurisdictional_considerations=(jurisdiction,) if jurisdiction else (),
            supporting_authorities=context_supporting,
            adverse_authorities=context_adverse,
            statutory_chain=(),
            missing_information=("No governed provision matched the question.", *missing_context),
            uncertainty=(
                "Abstained because no supporting passage was found.",
                "Matter facts and evidence do not cure missing governed authority.",
            ),
            professional_review_required=True,
            citation_verified=False,
            blockers=("INSUFFICIENT_GOVERNED_EVIDENCE",),
            limitations=LIMITATIONS,
            proposition_checks=prop_checks,
            unsupported_propositions=rejected,
            propositions_verified=False,
            independent_verification={
                "engine": VERIFIER_ENGINE,
                "claims": [],
                "withheld_claim_ids": [],
                "unresolved_claims": [],
                "approval_blocked": True,
                "approval_blockers": ["no_verified_claim"],
                "dimensions": {
                    "factual_verification": {
                        "state": "no_professionally_verified_matter_facts"
                        if not established_facts
                        else "verified_facts_present",
                        "verified_facts": len(established_facts),
                        "unreviewed_facts": len(disputed_facts),
                    },
                    "citation_authenticity": {"state": "not_available_no_passage"},
                    "legal_applicability": {"state": "abstained_no_governed_passage"},
                    "professional_approval": {"state": "blocked", "required": True},
                },
            },
            approval_blocked=True,
            approval_blockers=("INSUFFICIENT_GOVERNED_EVIDENCE",),
            retrieval_diagnostics=outcome.diagnostics,
        )

    ranked = rank_candidates(
        cleaned,
        outcome.hits,
        context=ApplicabilityContext(as_of=as_of, jurisdiction=jurisdiction),
    )
    selected_hits = [item.hit for item in ranked[:requested_limit]]
    exact_passages: list[dict[str, object]] = []
    supporting: list[dict[str, object]] = []
    blockers: list[str] = []
    missing: list[str] = []
    uncertainty: list[str] = []
    verified_all = True
    jurisdictions: set[str] = set()
    periods: set[str] = set()
    for hit in selected_hits:
        found = verify_citation(db, hit.citation, as_of=as_of)
        citation_ok = (
            found.source_id == hit.source_id
            and found.version_id == hit.version_id
            and found.source_authenticated
            and (
                found.passage_id == hit.passage_id
                or (found.anchor is not None and found.anchor == hit.anchor)
            )
        )
        verified_all = verified_all and citation_ok
        applicability = assess_candidate(
            cleaned,
            hit,
            metadata=metadata_from_hit(hit),
            context=ApplicabilityContext(as_of=as_of, jurisdiction=jurisdiction),
        )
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
                "applicability_label": applicability.label,
                "applicability_reasons": list(applicability.reasons),
                "arguably_inapplicable": applicability.inapplicable and applicability.eligible,
                "adverse_authority": applicability.adverse,
            }
        )
        if applicability.inapplicable and applicability.eligible:
            blockers.append("ARGUABLY_INAPPLICABLE_AUTHORITY_RETURNED")
        if applicability.adverse:
            context_adverse = (
                *context_adverse,
                {
                    "kind": "retrieved_adverse_provision",
                    "citation": hit.citation,
                    "passage_id": hit.passage_id,
                    "verification": "source_authenticated"
                    if citation_ok
                    else "failed_verification",
                    "professional_reviewed": hit.professional_reviewed,
                },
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
    if disputed_facts:
        blockers.append("MATTER_FACTS_PARTLY_UNREVIEWED")
    missing.extend(missing_context)
    if not matter_context:
        missing.extend(
            [
                "Matter-specific established and disputed facts are not supplied to this boundary.",
                "Documentary evidence linked to the matter is not supplied to this boundary.",
            ]
        )
    elif not established_facts:
        missing.append("No professionally reviewed fact is recorded for this matter.")
    if not relevant_evidence:
        missing.append("No linked documentary evidence is recorded for the selected facts.")
    missing.extend(
        [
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
            "state": "reviewed_facts_supplied" if established_facts else "blocked",
            "value": (
                f"{len(established_facts)} reviewed fact(s) and {len(disputed_facts)} "
                "unreviewed fact(s) supplied with matter-record provenance."
                if matter_context
                else "No matter-specific established or disputed facts were supplied."
            ),
        },
        {
            "step": "EVIDENCE",
            "state": "governed_passages_only",
            "value": (
                f"{len(exact_passages)} exact governed passage(s) with version hashes; "
                f"{len(relevant_evidence)} linked matter evidence record(s)."
            ),
        },
        {"step": "LEGAL_ISSUE", "state": "framed", "value": legal_issue},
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
            "state": "awaiting_advocate_application" if established_facts else "blocked",
            "value": (
                "Facts and evidence are displayed from the matter record; "
                "no automated application of law to facts is made."
                if established_facts
                else "Not performed because established facts are absent."
            ),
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
    verification = verify_grounded_passages(
        db,
        exact_passages,
        question=cleaned,
        as_of=as_of,
        jurisdiction=jurisdiction,
        adverse_passage_ids=[
            str(item["passage_id"]) for item in exact_passages if item.get("adverse_authority")
        ],
        established_fact_count=len(established_facts),
        disputed_fact_count=len(disputed_facts),
        matter_evidence_count=len(relevant_evidence),
    )
    claim_by_passage = {str(claim.get("passage_id")): claim for claim in verification["claims"]}
    displayable = set(verification["displayable_passage_ids"])
    if len(displayable) != len(exact_passages):
        blockers.append("INDEPENDENT_VERIFICATION_WITHHELD_PASSAGE")
        exact_passages = [item for item in exact_passages if str(item["passage_id"]) in displayable]
        supporting = [item for item in supporting if str(item["passage_id"]) in displayable]
        verified_all = verified_all and bool(exact_passages)
    for item in exact_passages:
        claim = claim_by_passage.get(str(item["passage_id"]))
        if claim is not None:
            item["independent_verification_status"] = claim["status"]
            item["evidence_binding_sha256"] = claim["evidence_binding_sha256"]
            item["verification_issues"] = [issue["code"] for issue in claim["issues"]]
    if verification["withheld_claim_ids"]:
        blockers.append("UNRESOLVED_LEGAL_CLAIM_BLOCKS_APPROVAL")
    prop_checks, rejected = verify_grounded_propositions(
        db, propositions, allowed_passages=tuple(exact_passages), as_of=as_of
    )
    if rejected:
        blockers.append("UNSUPPORTED_PROPOSITION_REJECTED")
    approval_blockers = tuple(
        dict.fromkeys(
            [
                *[str(item) for item in verification["approval_blockers"]],
                *blockers,
            ]
        )
    )
    approval_blocked = bool(verification["approval_blocked"] or blockers or rejected)
    return EvidenceGroundedAnswer(
        question=cleaned,
        answer_state="evidence_boundary",
        legal_issue=legal_issue,
        established_facts=established_facts,
        disputed_facts=disputed_facts,
        relevant_evidence=relevant_evidence,
        exact_passages=tuple(exact_passages),
        applicable_legal_period={
            "as_of": as_of.isoformat() if as_of else None,
            "version_labels": sorted(periods),
            "jurisdictions": sorted(jurisdictions),
            "note": "Applicability is version- and date-controlled, not a merits conclusion.",
        },
        jurisdictional_considerations=tuple(sorted(jurisdictions)),
        supporting_authorities=tuple([*supporting, *context_supporting]),
        adverse_authorities=context_adverse,
        statutory_chain=chain,
        missing_information=tuple(dict.fromkeys(missing)),
        uncertainty=tuple(dict.fromkeys(uncertainty)),
        professional_review_required=True,
        citation_verified=verified_all and bool(exact_passages),
        blockers=tuple(dict.fromkeys(blockers)),
        limitations=limitations,
        proposition_checks=prop_checks,
        unsupported_propositions=rejected,
        propositions_verified=bool(prop_checks) and not rejected,
        independent_verification=verification,
        approval_blocked=approval_blocked,
        approval_blockers=approval_blockers,
        retrieval_diagnostics=outcome.diagnostics,
    )
