"""Independent layered legal-answer verifier.

The model that drafts an answer is not trusted to verify itself. This module
re-checks facts, amounts, citation identity, exact passage support, version
applicability, jurisdiction, exceptions, contradictions and remedies using
deterministic rules. Unresolved claims are withheld; adverse authorities stay
visible and are never suppressed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

ClaimKind = Literal["fact", "law", "calculation", "remedy"]
ClaimStatus = Literal["approved", "withheld"]


@dataclass(frozen=True)
class EvidenceFact:
    fact_id: str
    text: str
    evidence_ids: tuple[str, ...] = ()
    verified: bool = False


@dataclass(frozen=True)
class VerifiedPassage:
    passage_id: str
    citation: str
    exact_text: str
    version_sha256: str
    version_status: str = "current"
    jurisdiction: str = ""
    kind: str = "section"
    professional_reviewed: bool = False


@dataclass(frozen=True)
class ProposedClaim:
    claim_id: str
    kind: ClaimKind
    text: str
    fact_ids: tuple[str, ...] = ()
    citation: str | None = None
    passage_id: str | None = None
    quoted_text: str | None = None
    version_sha256: str | None = None
    contradicted_fact_ids: tuple[str, ...] = ()
    stated_amount: Decimal | None = None
    computed_amount: Decimal | None = None
    predicate_claim_ids: tuple[str, ...] = ()
    adverse_authority_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class VerificationIssue:
    claim_id: str
    code: str
    detail: str


@dataclass(frozen=True)
class ClaimResult:
    claim_id: str
    status: ClaimStatus
    checks: tuple[str, ...]
    issues: tuple[VerificationIssue, ...] = ()


@dataclass(frozen=True)
class AuthorityReference:
    """One governed authority relied on by a draft or research answer."""

    authority_id: str
    citation: str
    passage_id: str
    version_sha256: str | None = None
    quoted_text: str | None = None
    claim_text: str = ""


@dataclass(frozen=True)
class VerificationResult:
    claims: tuple[ClaimResult, ...]
    adverse_authorities_preserved: tuple[str, ...]
    professional_review_required: bool = True
    notice: str = "Deterministic verification only; unresolved claims are withheld."


@dataclass
class _Pending:
    claim: ProposedClaim
    checks: list[str] = field(default_factory=list)
    issues: list[VerificationIssue] = field(default_factory=list)


def _normalise(value: str) -> str:
    return " ".join(value.casefold().split())


def _jurisdiction_ok(required: str | None, actual: str) -> bool:
    if not required:
        return True
    wanted = _normalise(required)
    have = _normalise(actual)
    if not have:
        return False
    if wanted == have or wanted in have or have in wanted:
        return True
    return any(marker in have for marker in ("india", "union", "central")) and "state" not in wanted


def verify_answer(
    claims: list[ProposedClaim],
    *,
    passages: list[VerifiedPassage],
    evidence_facts: list[EvidenceFact],
    required_jurisdiction: str | None = None,
    adverse_authority_ids: tuple[str, ...] = (),
) -> VerificationResult:
    """Independently check claims and withhold every unresolved claim."""

    passage_by_id = {item.passage_id: item for item in passages}
    fact_by_id = {item.fact_id: item for item in evidence_facts}
    pending: list[_Pending] = []
    remedy_pending: list[_Pending] = []

    for claim in claims:
        state = _Pending(claim=claim)
        if claim.kind == "remedy":
            remedy_pending.append(state)
            continue
        if claim.kind == "fact":
            _verify_fact(claim, state, fact_by_id)
        elif claim.kind == "law":
            _verify_law(claim, state, passage_by_id, required_jurisdiction)
        elif claim.kind == "calculation":
            _verify_calculation(claim, state)
        pending.append(state)

    by_claim_id: dict[str, _Pending] = {item.claim.claim_id: item for item in pending}
    for state in remedy_pending:
        claim = state.claim
        state.checks.append("remedy_predicates")
        if not claim.predicate_claim_ids:
            state.issues.append(
                VerificationIssue(
                    claim.claim_id, "remedy_predicate_missing", "remedy has no verified predicate"
                )
            )
        for predicate_id in claim.predicate_claim_ids:
            predicate = by_claim_id.get(predicate_id)
            if predicate is None or predicate.issues:
                state.issues.append(
                    VerificationIssue(
                        claim.claim_id,
                        "remedy_predicate_unresolved",
                        f"predicate {predicate_id} is not verified",
                    )
                )
        if "provisional" in _normalise(claim.text) and not any(
            "proviso" in _normalise(item.claim.text) for item in pending
        ):
            state.issues.append(
                VerificationIssue(
                    claim.claim_id,
                    "procedural_requirement_unverified",
                    "provisional remedy needs a stated statutory precondition",
                )
            )
        pending.append(state)

    results: list[ClaimResult] = []
    for state in pending:
        status: ClaimStatus = "withheld" if state.issues else "approved"
        results.append(
            ClaimResult(
                claim_id=state.claim.claim_id,
                status=status,
                checks=tuple(state.checks),
                issues=tuple(state.issues),
            )
        )

    cited_adverse = tuple(
        dict.fromkeys(
            [
                *adverse_authority_ids,
                *(authority for claim in claims for authority in claim.adverse_authority_ids),
            ]
        )
    )
    return VerificationResult(claims=tuple(results), adverse_authorities_preserved=cited_adverse)


def verify_authorities(
    authorities: list[AuthorityReference],
    *,
    passages: list[VerifiedPassage],
    required_jurisdiction: str | None = None,
    adverse_authority_ids: tuple[str, ...] = (),
) -> VerificationResult:
    """Verify governed authority references used by a draft or research answer.

    A reference must resolve to a governed passage, keep the exact version hash,
    be current and jurisdiction-compatible, and carry completed professional
    review. A quoted excerpt, when supplied, must be an exact continuous quote.
    Unresolved references are withheld and block approval.
    """

    passage_by_id = {item.passage_id: item for item in passages}
    results: list[ClaimResult] = []
    for authority in authorities:
        state = _Pending(
            claim=ProposedClaim(
                claim_id=authority.authority_id,
                kind="law",
                text=authority.claim_text or authority.citation,
                citation=authority.citation,
                passage_id=authority.passage_id,
                quoted_text=authority.quoted_text,
                version_sha256=authority.version_sha256,
            )
        )
        _verify_law(
            state.claim,
            state,
            passage_by_id,
            required_jurisdiction,
            require_quote=authority.quoted_text is not None,
        )
        results.append(
            ClaimResult(
                claim_id=authority.authority_id,
                status="withheld" if state.issues else "approved",
                checks=tuple(dict.fromkeys(state.checks)),
                issues=tuple(state.issues),
            )
        )
    return VerificationResult(
        claims=tuple(results),
        adverse_authorities_preserved=tuple(dict.fromkeys(adverse_authority_ids)),
    )


def _verify_fact(
    claim: ProposedClaim, state: _Pending, fact_by_id: dict[str, EvidenceFact]
) -> None:
    state.checks.append("fact_evidence")
    if not claim.fact_ids:
        state.issues.append(
            VerificationIssue(
                claim.claim_id, "fact_without_evidence", "fact claim has no evidence reference"
            )
        )
    for fact_id in claim.fact_ids:
        fact = fact_by_id.get(fact_id)
        if fact is None or not fact.verified or not fact.evidence_ids:
            state.issues.append(
                VerificationIssue(
                    claim.claim_id,
                    "fact_unverified",
                    f"fact {fact_id} is missing, unverified or has no evidence",
                )
            )
    for contradicted_id in claim.contradicted_fact_ids:
        other = fact_by_id.get(contradicted_id)
        if other is not None and other.verified:
            state.issues.append(
                VerificationIssue(
                    claim.claim_id,
                    "contradictory_evidence",
                    f"verified evidence {contradicted_id} contradicts this claim",
                )
            )
    if "admit" in _normalise(claim.text) and any(
        "denied" in _normalise(fact_by_id[fact_id].text)
        for fact_id in claim.fact_ids
        if fact_id in fact_by_id
    ):
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "inappropriate_admission",
                "claim records an admission contradicted by the cited evidence",
            )
        )


def _verify_law(
    claim: ProposedClaim,
    state: _Pending,
    passages: dict[str, VerifiedPassage],
    required_jurisdiction: str | None,
    *,
    require_quote: bool = True,
) -> None:
    state.checks.extend(["citation_identity", "exact_passage_support", "version_applicability"])
    if not claim.citation or not claim.passage_id or (require_quote and not claim.quoted_text):
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "citation_incomplete",
                "law claim needs citation, passage id and exact quoted text",
            )
        )
        return
    passage = passages.get(claim.passage_id)
    if passage is None:
        state.issues.append(
            VerificationIssue(claim.claim_id, "citation_not_found", "cited passage does not exist")
        )
        return
    if _normalise(claim.citation) != _normalise(passage.citation):
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "citation_identity_mismatch",
                f"citation {claim.citation!r} does not match passage citation {passage.citation!r}",
            )
        )
    if claim.quoted_text is not None and _normalise(claim.quoted_text) not in _normalise(
        passage.exact_text
    ):
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "quote_not_in_passage",
                "quoted text is not an exact continuous passage quote",
            )
        )
    if claim.version_sha256 and claim.version_sha256 != passage.version_sha256:
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "version_hash_mismatch",
                "cited version hash does not match the authenticated version",
            )
        )
    if passage.version_status != "current":
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "version_inapplicable",
                f"passage version status is {passage.version_status!r}",
            )
        )
    state.checks.append("jurisdiction")
    if not _jurisdiction_ok(required_jurisdiction, passage.jurisdiction):
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "jurisdiction_mismatch",
                f"passage jurisdiction {passage.jurisdiction!r} does not match "
                f"{required_jurisdiction!r}",
            )
        )
    state.checks.append("professional_review")
    if not passage.professional_reviewed:
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "professional_review_pending",
                "passage has no completed professional review",
            )
        )
    if passage.kind in {"proviso", "explanation"} and "proviso" not in _normalise(claim.text):
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "exception_not_addressed",
                "exception or proviso is applied without addressing the exception",
            )
        )


def _verify_calculation(claim: ProposedClaim, state: _Pending) -> None:
    state.checks.append("financial_reconciliation")
    if claim.stated_amount is None or claim.computed_amount is None:
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "calculation_missing",
                "calculation claim needs stated and computed amounts",
            )
        )
        return
    if claim.stated_amount != claim.computed_amount:
        state.issues.append(
            VerificationIssue(
                claim.claim_id,
                "amount_mismatch",
                f"stated amount {claim.stated_amount} differs from computed "
                f"{claim.computed_amount}",
            )
        )
