"""Structured legal applicability and deterministic rule-based ranking.

Semantic or lexical similarity is not legal relevance. This module keeps a
transparent rule layer over governed metadata:

* statutory instrument identity;
* exact section / subsection;
* effective period;
* jurisdiction;
* court hierarchy;
* proceeding type;
* applicable exceptions;
* material facts;
* superseded provisions;
* unresolved professional-review status; and
* supporting versus contrary (adverse) authority.

Rules are deterministic and auditable. A hard label means verified metadata
rules out the candidate for the requested context. A soft label means the
authority is authentic but arguably inapplicable, adversely positioned or not
yet professionally reviewed. Genuine adverse authorities are labelled and
kept visible; they are never silently suppressed. Trained classifiers are not
used.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime

from .retrieval import PassageHit

SOFT_LABELS = frozenset(
    {
        "eligible",
        "adverse_authority",
        "arguably_inapplicable",
        "professional_review_pending",
        "exception_provision",
    }
)
HARD_LABELS = frozenset(
    {
        "superseded_or_out_of_period",
        "different_jurisdiction",
        "different_instrument",
        "off_point_provision",
        "different_proceeding_type",
    }
)


@dataclass(frozen=True)
class MaterialFactSignature:
    """Small set of verified material facts used to compare a precedent."""

    tokens: frozenset[str]


@dataclass(frozen=True)
class AuthorityMetadata:
    """Applicability metadata that is verified or explicitly recorded."""

    instrument: str = ""
    section: str | None = None
    subsection: str | None = None
    kind: str = "section"
    jurisdiction: str = ""
    court: str = ""
    court_level: int | None = None
    proceeding_type: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    version_status: str = "current"
    superseded: bool = False
    professional_review_state: str = "pending"
    passage_review_state: str = "pending"
    material_facts: MaterialFactSignature | None = None
    authority_role: str | None = None  # supports / adverse / unknown
    exceptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApplicabilityContext:
    """The matter or query context used to test applicability."""

    as_of: date | None = None
    jurisdiction: str | None = None
    proceeding_type: str | None = None
    material_facts: MaterialFactSignature | None = None
    position: str | None = None  # supports_taxpayer / supports_department
    known_instruments: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApplicabilityDecision:
    label: str
    eligible: bool
    reasons: tuple[str, ...]
    score_adjustment: float = 0.0
    adverse: bool = False
    inapplicable: bool = False
    review_pending: bool = False


@dataclass(frozen=True)
class RankedCandidate:
    hit: PassageHit
    decision: ApplicabilityDecision
    base_score: float
    ranking_score: float


@dataclass(frozen=True)
class ConceptRule:
    """One transparent legal-concept rule.

    ``query_terms`` trigger the concept from the research question.
    ``passage_terms`` trigger it from a candidate passage. A candidate that
    matches a different legal concept than the question is arguably
    inapplicable; it is labelled, not deleted.
    """

    name: str
    query_terms: tuple[str, ...]
    passage_terms: tuple[str, ...]


# Initial transparent GST concept rules. They are rules, not model weights, and
# are reviewed with the retrieval benchmark in scripts/evaluate_applicability_ranking.py.
CONCEPT_RULES: tuple[ConceptRule, ...] = (
    ConceptRule(
        "invoice_particulars",
        ("tax invoice particulars", "invoice particulars", "particulars and taxable value"),
        ("tax invoice must state", "invoice must state", "tax invoice under this"),
    ),
    ConceptRule(
        "blocked_credit",
        ("cannot be used for input credit", "blocked for input credit", "spending that cannot"),
        ("input credit is blocked", "blocked for", "shall not be available"),
    ),
    ConceptRule(
        "credit_conditions",
        ("documents required to claim", "conditions for claiming", "claim input tax credit"),
        ("may claim input credit only when", "may claim state input credit only when"),
    ),
    ConceptRule(
        "credit_time_limit",
        ("deadline for claiming credit", "time limit to take credit", "credit after invoice"),
        ("must take input credit by", "return due date for the following"),
    ),
    ConceptRule(
        "credit_note",
        ("credit note", "reducing tax by issuing a note", "note to the buyer"),
        ("credit note",),
    ),
    ConceptRule(
        "registration_threshold",
        ("registration becomes mandatory", "turnover threshold", "threshold requires registration"),
        ("threshold requires registration", "aggregate turnover"),
    ),
    ConceptRule(
        "rectification",
        ("correcting an error", "rectification", "mistake apparent from the record"),
        (
            "rectification is limited",
            "mistake apparent from the record",
            "rectification of errors apparent",
            "rectification of any error",
            "rectification of error",
            "rectification of order",
            "rectification shall be done",
        ),
    ),
    ConceptRule(
        "appeal_limitation",
        (
            "time limit to challenge",
            "appeal must be filed",
            "appeal filed within",
            "appellate authority",
        ),
        ("appeal must be filed within", "sixty days of service", "forty-five days of service"),
    ),
    ConceptRule(
        "recovery_stay",
        ("recovery action can be paused", "stay of recovery", "recovery proceedings stay"),
        ("recovery proceedings stay", "stay recorded in writing"),
    ),
    ConceptRule(
        "opportunity_of_hearing",
        ("opportunity of hearing", "ex parte order", "natural justice"),
        (
            "opportunity of hearing",
            "opportunity of being heard",
            "ex parte order",
            "ex parte",
            "natural justice",
        ),
    ),
    ConceptRule(
        "jurisdiction_void",
        ("officer lacking jurisdiction", "without jurisdiction", "notice is void"),
        ("has no jurisdiction", "is void"),
    ),
    ConceptRule(
        "annual_return_clerical",
        ("clerical discrepancy", "annual return", "gstr-9"),
        ("clerical discrepancy", "annual return", "gstr-9", "annual return in form"),
    ),
    ConceptRule(
        "supplier_amendment",
        ("supplier amends invoice", "amendment to a tax invoice", "supplier amendment"),
        ("amendment to a tax invoice", "amended by the supplier", "supplier amendment"),
    ),
    ConceptRule(
        "eway_bill",
        ("e-way bill", "eway bill", "detention of goods"),
        ("e-way bill",),
    ),
    ConceptRule(
        "eway_minor_mismatch",
        ("minor clerical mismatch", "clerical mismatch in e-way"),
        ("minor clerical mismatch in an e-way bill", "minor clerical mismatch in e-way bill"),
    ),
    ConceptRule(
        "credit_denied_no_proof",
        ("cannot prove receipt", "invoice appears on portal", "payment of tax"),
        ("cannot prove receipt", "appears on the portal"),
    ),
    ConceptRule(
        "credit_allowed_with_proof",
        ("did not upload invoice", "proves receipt and tax payment", "proves receipt of goods"),
        (
            "failed to upload",
            "proves receipt of goods and payment of tax",
            "not automatically disallowed",
        ),
    ),
    ConceptRule(
        "deduction_mismatch",
        ("deduction mismatch", "deduction credit mismatch", "tds credit mismatch"),
        ("deduction credit mismatch", "tax deducted at source credit mismatch"),
    ),
    ConceptRule(
        "advance_tax",
        ("advance tax", "quarterly advance", "instalments"),
        ("advance tax", "instalments"),
    ),
    ConceptRule(
        "capital_gains",
        ("listed shares", "period of holding", "short-term"),
        ("listed equity share", "short-term", "period of holding"),
    ),
    ConceptRule(
        "assessment_notice",
        ("assessment notice", "respond to assessment notice"),
        ("assessment notice",),
    ),
    ConceptRule(
        "faceless_assessment",
        ("faceless assessment", "submit documents electronically"),
        ("faceless assessment", "submit documents electronically"),
    ),
)

# Specific concepts refine a broader concept inside the same subject area. When
# a question triggers the specific concept, a candidate that matches only the
# broad parent is arguably inapplicable (for example, e-way bill detention
# mismatch versus e-way bill generation/cancellation).
REFINEMENTS: dict[str, str] = {
    "eway_minor_mismatch": "eway_bill",
}

TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
SECTION_REFERENCE_RE = re.compile(
    r"\b(?:section|sec\.?|s\.?|rule|r\.?)\s*(\d{1,3}[A-Za-z]?)\b", re.IGNORECASE
)
STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "under",
        "must",
        "shall",
        "may",
        "can",
        "when",
        "what",
        "which",
        "where",
        "after",
        "before",
        "does",
        "not",
        "are",
        "was",
        "were",
        "has",
        "have",
        "been",
        "being",
        "its",
        "their",
        "there",
        "than",
        "then",
        "only",
        "also",
        "such",
        "any",
    }
)


def _tokens(text: str) -> frozenset[str]:
    return frozenset(token for token in TOKEN_RE.findall(text.casefold()) if token not in STOPWORDS)


def _normalise(text: str) -> str:
    return " ".join(text.casefold().split())


def _text_tokens(text: str) -> frozenset[str]:
    result: set[str] = set()
    for token in TOKEN_RE.findall(text.casefold()):
        if token in STOPWORDS or len(token) < 3:
            continue
        result.add(token)
        if token.endswith("s") and len(token) > 4:
            result.add(token[:-1])
    return frozenset(result)


def material_fact_signature(text: str) -> MaterialFactSignature:
    return MaterialFactSignature(tokens=_text_tokens(text))


def metadata_from_hit(hit: PassageHit) -> AuthorityMetadata:
    """Derive metadata from one governed passage hit without inventing fields."""

    effective_from = date.fromisoformat(hit.effective_from) if hit.effective_from else None
    effective_to = date.fromisoformat(hit.effective_to) if hit.effective_to else None
    court_level = None
    court = ""
    proceeding_type = None
    if hit.source_type in {"judgment", "judicial_decision", "synthetic_evaluation"} and (
        "digest" in hit.source_short_title.casefold()
        or "holding:" in hit.anchor
        or "judgment" in hit.source_type.casefold()
    ):
        court = hit.source_title
        if "supreme" in hit.source_title.casefold():
            court_level = 1
        elif "high court" in hit.source_title.casefold():
            court_level = 2
        elif (
            "tribunal" in hit.source_title.casefold() or "appellate" in hit.source_title.casefold()
        ):
            court_level = 3
        else:
            court_level = 4
        proceeding_type = "judicial"
    return AuthorityMetadata(
        instrument=hit.source_short_title,
        section=hit.section_number
        or (hit.anchor.split(":", 1)[1] if ":" in hit.anchor else hit.anchor),
        kind=hit.kind,
        jurisdiction=hit.jurisdiction,
        court=court,
        court_level=court_level,
        proceeding_type=proceeding_type,
        effective_from=effective_from,
        effective_to=effective_to,
        version_status=hit.version_status,
        superseded=hit.version_status in {"superseded", "repealed"}
        or hit.applicability_state in {"historical", "repealed", "not_yet_effective"},
        professional_review_state=hit.professional_review_state,
        passage_review_state=hit.passage_review_state,
        exceptions=tuple(
            value
            for value in (
                "proviso" if hit.kind == "proviso" else None,
                "explanation" if hit.kind == "explanation" else None,
            )
            if value
        ),
    )


def _jurisdiction_compatible(context_value: str, candidate_value: str) -> bool:
    wanted = _normalise(context_value)
    have = _normalise(candidate_value)
    if not wanted or not have:
        return True
    if wanted == have or wanted in have or have in wanted:
        return True
    # A Union-wide instrument applies unless the context names a sub-jurisdiction
    # whose own legislation is the subject of the question.
    union_markers = ("synthetic union", "india", "central")
    if any(marker in have for marker in union_markers) and "state" not in wanted:
        return True
    return False


def _effective_state(metadata: AuthorityMetadata, as_of: date | None) -> str | None:
    if metadata.superseded or metadata.version_status in {"superseded", "repealed"}:
        return "superseded_or_out_of_period"
    moment = as_of or datetime.now(UTC).date()
    if metadata.effective_from and moment < metadata.effective_from:
        return "superseded_or_out_of_period"
    if metadata.effective_to and moment >= metadata.effective_to:
        return "superseded_or_out_of_period"
    if metadata.version_status != "current":
        return "superseded_or_out_of_period"
    return None


def _instrument_matches(
    query_normalised: str,
    metadata: AuthorityMetadata,
    context: ApplicabilityContext,
) -> str | None:
    """Return a hard label when the query names a different instrument."""

    candidate_instrument = _normalise(metadata.instrument)
    if not candidate_instrument:
        return None
    named = [
        _normalise(name)
        for name in context.known_instruments
        if name and _normalise(name) in query_normalised
    ]
    if not named:
        # Common short-form qualifiers are still instrument identity signals.
        if "central tax" in query_normalised and "central" not in candidate_instrument:
            if "state" in candidate_instrument:
                return "different_instrument"
        if "state tax" in query_normalised or "state input credit" in query_normalised:
            if "state" not in candidate_instrument:
                return "different_instrument"
        return None
    if any(name in candidate_instrument or candidate_instrument in name for name in named):
        return None
    return "different_instrument"


def _concept_text(text: str) -> str:
    """Normalise hyphenated legal compounds for concept matching only."""
    return " ".join(text.replace("-", " ").split())


def _query_concepts(query_normalised: str) -> set[str]:
    matched: set[str] = set()
    query_text = _concept_text(query_normalised)
    for rule in CONCEPT_RULES:
        if any(_concept_text(term) in query_text for term in rule.query_terms):
            matched.add(rule.name)
    return matched


def _candidate_concepts(text_normalised: str) -> set[str]:
    matched: set[str] = set()
    text = _concept_text(text_normalised)
    for rule in CONCEPT_RULES:
        if any(_concept_text(term) in text for term in rule.passage_terms):
            matched.add(rule.name)
    return matched


def assess_candidate(
    query: str,
    hit: PassageHit,
    *,
    metadata: AuthorityMetadata | None = None,
    context: ApplicabilityContext | None = None,
) -> ApplicabilityDecision:
    """Label one candidate and return its deterministic eligibility decision."""

    context = context or ApplicabilityContext()
    metadata = metadata or metadata_from_hit(hit)
    query_normalised = _normalise(query)
    text_normalised = _normalise(hit.text)
    reasons: list[str] = []
    hard_labels: list[str] = []

    # 1. Superseded or out-of-period provisions.
    temporal = _effective_state(metadata, context.as_of)
    if temporal:
        hard_labels.append(temporal)
        reasons.append("effective period does not cover the requested date")

    # 2. Jurisdiction.
    if context.jurisdiction and not _jurisdiction_compatible(
        context.jurisdiction, metadata.jurisdiction
    ):
        hard_labels.append("different_jurisdiction")
        reasons.append(
            f"source jurisdiction {metadata.jurisdiction!r} does not match {context.jurisdiction!r}"
        )

    # 3. Instrument identity.
    instrument_label = _instrument_matches(query_normalised, metadata, context)
    if instrument_label:
        hard_labels.append(instrument_label)
        reasons.append("query names a different statutory instrument")

    # 4. Exact section / subsection reference in the query.
    section_refs = {
        match.group(1).upper()
        for match in SECTION_REFERENCE_RE.finditer(query_normalised)
        if match.group(1)
    }
    if section_refs and metadata.section:
        candidate_section = re.sub(r"\D", "", metadata.section).upper()
        if candidate_section and candidate_section not in {
            re.sub(r"\D", "", ref) for ref in section_refs
        }:
            hard_labels.append("off_point_provision")
            reasons.append("query cites a different section or rule number")
    if context.proceeding_type and metadata.proceeding_type:
        if _normalise(context.proceeding_type) != _normalise(metadata.proceeding_type):
            hard_labels.append("different_proceeding_type")
            reasons.append("proceeding type does not match")

    review_pending = metadata.professional_review_state != "approved" or (
        metadata.passage_review_state not in {"accepted", "reviewed"}
    )

    # 5. Adverse authority versus supporting authority.
    adverse = metadata.authority_role == "adverse"
    if context.position and metadata.authority_role in {"supports", "adverse"}:
        if (context.position == "supports_taxpayer" and metadata.authority_role == "adverse") or (
            context.position == "supports_department" and metadata.authority_role == "supports"
        ):
            adverse = True

    # 6. Legal concept applicability.
    query_concepts = _query_concepts(query_normalised)
    candidate_concepts = _candidate_concepts(text_normalised)
    concept_overlap = query_concepts & candidate_concepts
    refinement_missing = any(
        concept not in candidate_concepts for concept in query_concepts if concept in REFINEMENTS
    )
    conflicting = bool(query_concepts) and (not concept_overlap or refinement_missing)
    if conflicting:
        reasons.append("passage matches a different legal concept from the question")

    # 7. Material facts recorded for a precedent.
    materially_weaker: list[str] = []
    if metadata.material_facts is not None and context.material_facts is not None:
        shared = metadata.material_facts.tokens & context.material_facts.tokens
        union = metadata.material_facts.tokens | context.material_facts.tokens
        similarity = (len(shared) / len(union)) if union else 1.0
        if similarity < 0.2:
            reasons.append(f"material facts overlap is only {similarity:.2f}")
            materially_weaker.append("material_facts")

    # 8. Exceptions and provisos.
    is_exception = metadata.kind in {"proviso", "explanation"} or bool(metadata.exceptions)
    query_mentions_exception = any(
        marker in query_normalised for marker in ("proviso", "exception", "explanation")
    )
    if is_exception and not query_mentions_exception:
        reasons.append("candidate is a proviso, explanation or exception to a general rule")

    # Deterministic base ranking signal: lexical overlap plus legal-concept fit.
    query_tokens = _text_tokens(query)
    text_tokens = _text_tokens(hit.text)
    lexical_overlap = len(query_tokens & text_tokens) / len(query_tokens) if query_tokens else 0.0
    score_adjustment = lexical_overlap
    if concept_overlap:
        score_adjustment += 1.5 + 0.5 * len(concept_overlap)
        reasons.append("matches question concept(s): " + ", ".join(sorted(concept_overlap)))
    if conflicting:
        score_adjustment -= 1.25
    if materially_weaker:
        score_adjustment -= 0.4
    if is_exception and not query_mentions_exception:
        score_adjustment -= 0.2
    if metadata.court_level is not None:
        # Higher courts rank first when other signals are equal.
        score_adjustment += max(0.0, 4 - metadata.court_level) * 0.05
    if "state" in _normalise(metadata.instrument) and "state" not in query_normalised:
        # A State instrument is specific. It stays visible but ranks after the
        # general Union instrument when the question is silent on jurisdiction.
        score_adjustment -= 0.15
        reasons.append("state-specific instrument when the question is silent on jurisdiction")
        materially_weaker.append("state_specific")

    if adverse:
        reasons.append("adverse authority remains legally relevant and is not suppressed")
    if review_pending:
        reasons.append("professional review of the source or passage is pending")

    if hard_labels:
        label = hard_labels[0]
        return ApplicabilityDecision(
            label=label,
            eligible=False,
            reasons=tuple(reasons),
            score_adjustment=2.0,  # ineligible candidates sort after eligible ones
            adverse=adverse,
            inapplicable=True,
            review_pending=review_pending,
        )

    if conflicting or materially_weaker:
        label = "arguably_inapplicable"
        inapplicable = True
    elif adverse:
        label = "adverse_authority"
        inapplicable = False
    elif is_exception and not query_mentions_exception:
        label = "exception_provision"
        inapplicable = False
    elif review_pending:
        label = "professional_review_pending"
        inapplicable = False
    else:
        label = "eligible"
        inapplicable = False
    return ApplicabilityDecision(
        label=label,
        eligible=True,
        reasons=tuple(reasons),
        score_adjustment=score_adjustment,
        adverse=adverse,
        inapplicable=inapplicable,
        review_pending=review_pending,
    )


def rank_candidates(
    query: str,
    hits: Iterable[PassageHit],
    *,
    context: ApplicabilityContext | None = None,
    metadata_by_passage_id: dict[str, AuthorityMetadata] | None = None,
) -> list[RankedCandidate]:
    """Rank candidates with deterministic applicability rules.

    Every supplied candidate is returned. Hard-ineligible candidates are placed
    after eligible candidates instead of being erased, so an advocate can see
    why a passage was rejected. Adverse authority is labelled and stays in the
    eligible set.
    """

    metadata_by_passage_id = metadata_by_passage_id or {}
    ranked: list[RankedCandidate] = []
    for hit in hits:
        metadata = metadata_by_passage_id.get(hit.passage_id)
        decision = assess_candidate(query, hit, metadata=metadata, context=context)
        base = float(hit.score)
        # Eligible candidates always sort above hard-ineligible ones; ineligible
        # candidates keep their lexical ordering within the tail.
        if decision.eligible:
            ranking_score = base + decision.score_adjustment
        else:
            ranking_score = decision.score_adjustment + max(0.0, base) * 0.01
        ranked.append(
            RankedCandidate(
                hit=hit,
                decision=decision,
                base_score=base,
                ranking_score=ranking_score,
            )
        )

    def _tier(item: RankedCandidate) -> int:
        if not item.decision.eligible:
            return 2
        if item.decision.inapplicable:
            return 1
        return 0

    ranked.sort(
        key=lambda item: (
            _tier(item),
            -item.ranking_score,
            item.hit.page_number,
            item.hit.paragraph_number,
            item.hit.passage_id,
        )
    )
    return ranked


def applicable_hits(
    query: str,
    hits: Iterable[PassageHit],
    *,
    context: ApplicabilityContext | None = None,
    metadata_by_passage_id: dict[str, AuthorityMetadata] | None = None,
    include_ineligible_tail: bool = True,
) -> list[RankedCandidate]:
    """Convenience wrapper that can optionally drop hard-ineligible candidates."""

    ranked = rank_candidates(
        query,
        hits,
        context=context,
        metadata_by_passage_id=metadata_by_passage_id,
    )
    if include_ineligible_tail:
        return ranked
    return [item for item in ranked if item.decision.eligible]


def authority_assessment_summary(ranked: Iterable[RankedCandidate]) -> dict[str, object]:
    """Summarise labels so evaluation and UI never confuse labels with scores."""

    counts: dict[str, int] = {}
    adverse: list[str] = []
    inapplicable: list[str] = []
    for item in ranked:
        label = item.decision.label
        counts[label] = counts.get(label, 0) + 1
        if item.decision.adverse:
            adverse.append(item.hit.passage_id)
        if item.decision.inapplicable:
            inapplicable.append(item.hit.passage_id)
    return {
        "labels": counts,
        "adverse_passage_ids": adverse,
        "arguably_or_hard_inapplicable_ids": inapplicable,
    }
