"""Reproducible legal-intelligence benchmark runner.

Runs the supported local systems over governed passages and records exact
configuration, model revisions, corpus hash, dataset hash and outputs. Legal
correctness needs independently reviewed reference answers: it is reported as
not measured unless reviewed labels exist. No comparative score is invented and
the authorized Taxonation.ai arm runs only when authorized response records are
supplied. The final held-out split is refused unless explicitly enabled.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .answers import build_evidence_grounded_answer
from .applicability import ApplicabilityContext, rank_candidates
from .competitive_eval import (
    BenchmarkQuestion,
    ScoreRecord,
    compare_systems,
    compute_system_metrics,
    validate_question_bank,
)
from .embeddings import REGISTRY as EMBEDDING_REGISTRY
from .hybrid_retrieval import hybrid_with_abstention, semantic_passages
from .models import LegalPassage, LegalSource, LegalSourceVersion
from .retrieval import SearchFilters, search_passages, search_with_abstention

SUPPORTED_SYSTEMS = (
    "lexical_retrieval",
    "semantic_retrieval",
    "hybrid_rag",
    "applicability_ranked_retrieval",
    "verifier_guided_legal_answers",
    "taxonation_ai_authorized_usage",
)


class BenchmarkRunError(ValueError):
    """The benchmark cannot be run fairly or reproducibly."""


@dataclass(frozen=True)
class SystemConfiguration:
    system_id: str
    status: str
    configuration: dict[str, Any]


@dataclass(frozen=True)
class QuestionRun:
    system_id: str
    question_id: str
    status: str
    abstained: bool
    answer_state: str
    coverage: int | None
    citation_support_rate: float | None
    misleading_authority_count: int | None
    adverse_authority_count: int | None
    adverse_authority_preserved: bool | None
    withheld_claim_count: int | None
    latency_ms: float
    token_usage: dict[str, int]
    retrieved_passage_ids: list[str]
    reason: str
    failure_category: str | None = None
    citation_identity_verified_rate: float | None = None
    approved_claim_count: int | None = None
    result_sha256: str | None = None
    stages: dict[str, object] = field(default_factory=dict)


def _sha_json(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def corpus_fingerprint(db: Session) -> dict[str, object]:
    rows = db.execute(
        select(LegalPassage, LegalSourceVersion, LegalSource)
        .join(LegalSourceVersion, LegalPassage.source_version_id == LegalSourceVersion.id)
        .join(LegalSource, LegalSourceVersion.source_id == LegalSource.id)
        .order_by(LegalPassage.id)
    ).all()
    payload = [
        [
            passage.id,
            passage.text_sha256,
            passage.review_state,
            passage.kind,
            version.sha256,
            version.version_label,
            version.version_status,
            version.professional_review_state,
            source.id,
            source.citation,
            source.jurisdiction,
        ]
        for passage, version, source in rows
    ]
    return {
        "passage_count": len(payload),
        "source_count": len({row[8] for row in payload}),
        "sha256": _sha_json(payload),
    }


def _question_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _corpus_domain_gap(db: Session, question: str) -> str | None:
    """Name a clear domain gap when the local corpus lacks the asked regime."""
    lowered = question.casefold()
    sources = db.execute(select(LegalSource.title, LegalSource.short_title)).all()
    titles = " ".join(f"{title} {short}" for title, short in sources).casefold()
    asks_income_tax = bool(
        re.search(
            r"income[- ]tax|assessment year|reassessment|re-assess|scrutiny|non-resident|"
            r"residential status|double taxation|treaty",
            lowered,
        )
    )
    if asks_income_tax and "income tax" not in titles and "income-tax" not in titles:
        return "missing_income_tax_corpus"
    asks_judicial = bool(
        re.search(r"natural justice|precedent|judgment|high court|supreme court|tribunal", lowered)
    )
    if asks_judicial and "judgment" not in titles:
        return "missing_judicial_corpus"
    return None


def _issue_counts(claims: list[dict[str, object]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for claim in claims:
        raw_issues = claim.get("issues", [])
        if not isinstance(raw_issues, list):
            continue
        for issue in raw_issues:
            code = issue.get("code") if isinstance(issue, dict) else str(issue)
            if code:
                counts[str(code)] = counts.get(str(code), 0) + 1
    return counts


def _verifier_failure_category(
    *,
    answer_state: str,
    corpus_gap: str | None,
    withheld: int,
    issue_counts: dict[str, int],
    retrieval_diagnostics: dict[str, object],
) -> str:
    if corpus_gap:
        return corpus_gap
    if answer_state == "abstained":
        return str(retrieval_diagnostics.get("failure_category", "insufficient_governed_evidence"))
    citation_codes = {
        "citation_not_found",
        "citation_incomplete",
        "citation_identity_mismatch",
        "citation_identity_not_independently_verified",
        "quote_not_in_passage",
        "version_hash_mismatch",
    }
    applicability_codes = {
        "version_inapplicable",
        "jurisdiction_mismatch",
        "exception_not_addressed",
        "arguably_inapplicable_authority",
    }
    codes = set(issue_counts)
    if withheld and codes and codes <= {"professional_review_pending"}:
        return "missing_professional_review"
    if codes & citation_codes:
        return "citation_verification_failure"
    if codes & applicability_codes:
        return "applicability_failure"
    if withheld:
        return "unresolved_legal_claim"
    return "no_failure_flagged"


def _system_configs(
    *,
    limit: int,
    semantic_available: bool,
    embedding_model: str,
) -> list[SystemConfiguration]:
    model = EMBEDDING_REGISTRY.get(embedding_model)
    return [
        SystemConfiguration(
            "lexical_retrieval",
            "available",
            {"engine": "retrieval.search_with_abstention", "limit": limit, "widen": False},
        ),
        SystemConfiguration(
            "semantic_retrieval",
            "available" if semantic_available else "unavailable_no_local_query_embedder",
            {
                "engine": "hybrid_retrieval.semantic_passages",
                "limit": limit,
                "embedding_model": embedding_model,
                "model_revision": model.revision if model else None,
                "model_dimension": model.dimension if model else None,
                "external_inference_used": False,
            },
        ),
        SystemConfiguration(
            "hybrid_rag",
            "available" if semantic_available else "unavailable_no_local_query_embedder",
            {
                "engine": "hybrid_retrieval.hybrid_with_abstention",
                "limit": limit,
                "rrf_k": 60,
                "embedding_model": embedding_model,
                "model_revision": model.revision if model else None,
                "external_inference_used": False,
            },
        ),
        SystemConfiguration(
            "applicability_ranked_retrieval",
            "available",
            {
                "engine": "applicability.rank_candidates",
                "limit": limit,
                "ruleset": "transparent_concept_rules_v1",
                "trained_model_used": False,
            },
        ),
        SystemConfiguration(
            "verifier_guided_legal_answers",
            "available",
            {
                "engine": "answers.build_evidence_grounded_answer",
                "verifier": "independent_verifier_v2",
                "limit": limit,
                "generation": "extractive_only_no_llm_tokens",
            },
        ),
        SystemConfiguration(
            "taxonation_ai_authorized_usage",
            "not_run_no_authorized_responses",
            {
                "access": "requires_authorized_normal_product_usage_only",
                "equalized_question_conditions_required": True,
                "blind_scoring_required": True,
            },
        ),
    ]


def _question_payload(question: BenchmarkQuestion) -> dict[str, object]:
    return {
        "question_id": question.question_id,
        "question": question.question,
        "as_of": question.as_of,
        "category": question.category,
        "difficulty": question.difficulty,
        "split": question.split,
        "family": question.family,
        "reviewed": question.expert_reviewed,
    }


def _run_lexical(
    db: Session, question: BenchmarkQuestion, *, limit: int
) -> tuple[dict[str, object], list[str]]:
    outcome = search_with_abstention(
        db,
        question.question,
        limit,
        filters=SearchFilters(as_of=_question_date(question.as_of), limit=limit),
    )
    review_pending = sum(1 for hit in outcome.hits if not hit.professional_reviewed)
    review_all = sum(1 for hit in outcome.hits if hit.professional_reviewed)
    domain_gap = _corpus_domain_gap(db, question.question)
    failure = domain_gap or str(
        outcome.diagnostics.get(
            "failure_category",
            "retrieved_evidence_pending_professional_review"
            if review_pending
            else "no_failure_flagged",
        )
    )
    if domain_gap is None and not outcome.abstained and review_pending:
        failure = "retrieved_evidence_pending_professional_review"
    return (
        {
            "status": "completed",
            "abstained": outcome.abstained,
            "answer_state": "abstained" if outcome.abstained else "evidence_found",
            "coverage": 0 if outcome.abstained else 1,
            "reason": outcome.reason,
            "failure_category": failure,
            "stages": {
                "corpus_gap": domain_gap,
                "retrieval": dict(outcome.diagnostics),
                "ranking": {
                    "top_scores": [round(hit.score, 6) for hit in outcome.hits[:5]],
                    "top_match_coverage": [
                        round(hit.match_coverage, 6) for hit in outcome.hits[:5]
                    ],
                },
                "professional_review": {
                    "reviewed_hits": review_all,
                    "pending_hits": review_pending,
                },
            },
            "hits": [
                {
                    "passage_id": hit.passage_id,
                    "citation": hit.citation,
                    "score": hit.score,
                    "match_coverage": hit.match_coverage,
                    "matched_term_groups": hit.matched_term_groups,
                }
                for hit in outcome.hits
            ],
        },
        [hit.passage_id for hit in outcome.hits],
    )


def _run_semantic(
    db: Session,
    question: BenchmarkQuestion,
    *,
    limit: int,
    embedding_model: str,
    query_embedder: Callable[[str], Sequence[float]],
) -> tuple[dict[str, object], list[str]]:
    model = EMBEDDING_REGISTRY.get(embedding_model)
    if model is None or model.status != "approved":
        return (
            {
                "status": "unavailable",
                "abstained": True,
                "answer_state": "not_run",
                "coverage": None,
                "reason": "approved_embedding_model_not_configured",
                "hits": [],
            },
            [],
        )
    vector = query_embedder(question.question)
    hits = semantic_passages(
        db,
        model=model,
        query_vector=vector,
        limit=limit,
        filters=SearchFilters(as_of=_question_date(question.as_of), limit=limit),
    )
    return (
        {
            "status": "completed",
            "abstained": not hits,
            "answer_state": "abstained" if not hits else "evidence_found",
            "coverage": 0 if not hits else 1,
            "reason": "semantic_nearest" if hits else "no_semantic_match",
            "hits": [
                {"passage_id": hit.passage_id, "citation": hit.citation, "score": hit.score}
                for hit in hits
            ],
        },
        [hit.passage_id for hit in hits],
    )


def _run_hybrid(
    db: Session,
    question: BenchmarkQuestion,
    *,
    limit: int,
    embedding_model: str,
    query_embedder: Callable[[str], Sequence[float]],
) -> tuple[dict[str, object], list[str]]:
    model = EMBEDDING_REGISTRY.get(embedding_model)
    if model is None or model.status != "approved":
        return (
            {
                "status": "unavailable",
                "abstained": True,
                "answer_state": "not_run",
                "coverage": None,
                "reason": "approved_embedding_model_not_configured",
                "hits": [],
            },
            [],
        )
    vector = query_embedder(question.question)
    outcome = hybrid_with_abstention(
        db,
        query=question.question,
        query_vector=vector,
        model=model,
        limit=limit,
        filters=SearchFilters(as_of=_question_date(question.as_of), limit=limit),
    )
    return (
        {
            "status": "completed",
            "abstained": outcome.abstained,
            "answer_state": "abstained" if outcome.abstained else "evidence_found",
            "coverage": 0 if outcome.abstained else 1,
            "reason": outcome.reason,
            "hits": [
                {"passage_id": hit.passage_id, "citation": hit.citation, "score": hit.score}
                for hit in outcome.hits
            ],
        },
        [hit.passage_id for hit in outcome.hits],
    )


def _run_applicability(
    db: Session, question: BenchmarkQuestion, *, limit: int
) -> tuple[dict[str, object], list[str]]:
    filters = SearchFilters(as_of=_question_date(question.as_of), limit=max(limit * 4, 20))
    hits = search_passages(db, question.question, max(limit * 4, 20), filters=filters, widen=True)
    ranked = rank_candidates(
        question.question,
        hits,
        context=ApplicabilityContext(as_of=_question_date(question.as_of)),
    )
    top = ranked[:limit]
    hard_ineligible = [item for item in top if not item.decision.eligible]
    arguably_inapplicable = [
        item for item in top if item.decision.eligible and item.decision.inapplicable
    ]
    misleading = [*hard_ineligible, *arguably_inapplicable]
    usable = [item for item in top if item.decision.eligible and not item.decision.inapplicable]
    adverse = [item for item in top if item.decision.adverse]
    domain_gap = _corpus_domain_gap(db, question.question)
    abstained = not usable
    misleading_rate = round(len(misleading) / len(top), 6) if top else None
    label_counts: dict[str, int] = {}
    for item in top:
        label_counts[item.decision.label] = label_counts.get(item.decision.label, 0) + 1
    if domain_gap:
        failure = domain_gap
    elif not top:
        failure = "no_candidate_retrieved"
    elif abstained:
        failure = "no_eligible_authority_after_ranking"
    elif misleading:
        failure = "mixed_precision_includes_misleading_authorities"
    else:
        failure = "no_failure_flagged"
    return (
        {
            "status": "completed",
            "abstained": abstained,
            "answer_state": "abstained" if abstained else "evidence_found",
            "coverage": 0 if abstained else 1,
            "reason": (
                "no_eligible_authority_after_ranking"
                if abstained and top
                else "applicability_ranked"
                if top
                else "no_matching_passage"
            ),
            "failure_category": failure,
            "misleading_authority_count": len(misleading),
            "misleading_authority_rate": misleading_rate,
            "hard_ineligible_authority_count": len(hard_ineligible),
            "arguably_inapplicable_authority_count": len(arguably_inapplicable),
            "usable_authority_count": len(usable),
            "adverse_authority_count": len(adverse),
            "adverse_authority_preserved": None,
            "stages": {
                "corpus_gap": domain_gap,
                "retrieval": {
                    "engine": "search_passages_bounded_or_ranked",
                    "candidate_count": len(hits),
                    "ranked_count": len(ranked),
                    "top_count": len(top),
                },
                "ranking": {
                    "labels": label_counts,
                    "usable_count": len(usable),
                    "hard_ineligible_count": len(hard_ineligible),
                    "arguably_inapplicable_count": len(arguably_inapplicable),
                    "misleading_rate": misleading_rate,
                    "adverse_authority_count": len(adverse),
                    "adverse_coverage_status": "not_measured_no_professional_labels",
                },
                "professional_review": {
                    "pending_hits": sum(1 for item in top if item.decision.review_pending),
                    "reviewed_hits": sum(1 for item in top if not item.decision.review_pending),
                },
            },
            "hits": [
                {
                    "passage_id": item.hit.passage_id,
                    "citation": item.hit.citation,
                    "ranking_score": round(item.ranking_score, 6),
                    "applicability_label": item.decision.label,
                    "eligible": item.decision.eligible,
                    "inapplicable": item.decision.inapplicable,
                    "adverse": item.decision.adverse,
                    "reasons": list(item.decision.reasons),
                }
                for item in top
            ],
        },
        [item.hit.passage_id for item in top],
    )


def _run_verifier_answer(
    db: Session, question: BenchmarkQuestion, *, limit: int
) -> tuple[dict[str, object], list[str]]:
    answer = build_evidence_grounded_answer(
        db,
        question.question,
        as_of=_question_date(question.as_of),
        jurisdiction=None,
        limit=limit,
    )
    verification = answer.independent_verification
    claims = verification.get("claims", []) if isinstance(verification, dict) else []
    claim_list = list(claims) if isinstance(claims, list) else []
    approved = sum(1 for item in claim_list if item.get("status") == "approved")
    support_rate = round(approved / len(claim_list), 6) if claim_list else None
    withheld = (
        len(verification.get("withheld_claim_ids", [])) if isinstance(verification, dict) else 0
    )
    adverse_ids = (
        list(verification.get("adverse_authorities_preserved", []))
        if isinstance(verification, dict)
        else []
    )
    issue_counts = _issue_counts(claim_list)
    passages_returned = len(answer.exact_passages)
    citation_verified_count = sum(
        1 for passage in answer.exact_passages if passage.get("citation_identity_verified")
    )
    citation_identity_rate = (
        round(citation_verified_count / passages_returned, 6) if passages_returned else None
    )
    claim_approval_rate = round(approved / len(claim_list), 6) if claim_list else None
    reviewed_count = sum(
        1 for passage in answer.exact_passages if passage.get("professional_reviewed")
    )
    applicability_labels: dict[str, int] = {}
    misleading = 0
    for passage in answer.exact_passages:
        label = str(passage.get("applicability_label", "unknown"))
        applicability_labels[label] = applicability_labels.get(label, 0) + 1
        if passage.get("arguably_inapplicable"):
            misleading += 1
    domain_gap = _corpus_domain_gap(db, question.question)
    failure = _verifier_failure_category(
        answer_state=answer.answer_state,
        corpus_gap=domain_gap,
        withheld=withheld,
        issue_counts=issue_counts,
        retrieval_diagnostics=dict(answer.retrieval_diagnostics),
    )
    misleading_rate = round(misleading / passages_returned, 6) if passages_returned else None
    return (
        {
            "status": "completed",
            "abstained": answer.answer_state == "abstained",
            "answer_state": answer.answer_state,
            "coverage": 0 if answer.answer_state == "abstained" else 1,
            "reason": answer.answer_state,
            "failure_category": failure,
            "citation_support_rate": support_rate,
            "citation_identity_verified_rate": citation_identity_rate,
            "approved_claim_count": approved,
            "claim_approval_rate": claim_approval_rate,
            "misleading_authority_count": misleading,
            "misleading_authority_rate": misleading_rate,
            "adverse_authority_count": len(adverse_ids),
            "adverse_authority_preserved": None,
            "withheld_claim_count": withheld,
            "approval_blocked": answer.approval_blocked,
            "blockers": list(answer.blockers),
            "stages": {
                "corpus_gap": domain_gap,
                "retrieval": dict(answer.retrieval_diagnostics),
                "citation_verification": {
                    "passages_returned": passages_returned,
                    "citation_identity_verified": citation_verified_count,
                    "citation_identity_verified_rate": citation_identity_rate,
                    "issues": {
                        key: value
                        for key, value in issue_counts.items()
                        if key
                        in {
                            "citation_not_found",
                            "citation_incomplete",
                            "citation_identity_mismatch",
                            "citation_identity_not_independently_verified",
                            "quote_not_in_passage",
                            "version_hash_mismatch",
                        }
                    },
                },
                "applicability": {
                    "labels": applicability_labels,
                    "misleading_rate": misleading_rate,
                    "adverse_coverage_status": "not_measured_no_professional_labels",
                },
                "professional_review": {
                    "reviewed_passages": reviewed_count,
                    "pending_passages": passages_returned - reviewed_count,
                    "issue_counts": issue_counts,
                },
            },
            "claims": [
                {
                    "claim_id": item.get("claim_id"),
                    "status": item.get("status"),
                    "issues": [issue.get("code") for issue in item.get("issues", [])],
                }
                for item in claim_list
            ],
            "hits": [
                {
                    "passage_id": item.get("passage_id"),
                    "citation": item.get("citation"),
                    "citation_identity_verified": item.get("citation_identity_verified"),
                    "applicability_label": item.get("applicability_label"),
                    "professional_reviewed": item.get("professional_reviewed"),
                }
                for item in answer.exact_passages
            ],
        },
        [str(item.get("passage_id")) for item in answer.exact_passages],
    )


def run_benchmark(
    db: Session,
    questions: list[BenchmarkQuestion],
    *,
    dataset_version: str,
    limit: int = 5,
    embedding_model: str = "nvidia/nemotron-3.5-embed-1b",
    query_embedder: Callable[[str], Sequence[float]] | None = None,
    allow_held_out: bool = False,
    taxonation_responses: dict[str, str] | None = None,
    taxonation_authorization: dict[str, object] | None = None,
) -> dict[str, object]:
    """Execute the supported systems and return reproducible records only."""

    errors = validate_question_bank(questions, require_professional_review=False)
    if errors:
        raise BenchmarkRunError("; ".join(errors))
    if not allow_held_out and any(item.split == "held_out" for item in questions):
        raise BenchmarkRunError(
            "held-out questions are reserved for final comparison; enable allow_held_out "
            "only for the final evaluation run"
        )
    if not questions:
        raise BenchmarkRunError("no benchmark questions supplied")
    semantic_available = query_embedder is not None
    configs = _system_configs(
        limit=limit, semantic_available=semantic_available, embedding_model=embedding_model
    )
    started_at = datetime.now(UTC)
    runs: list[QuestionRun] = []
    for question in questions:
        for config in configs:
            if config.status != "available":
                runs.append(
                    QuestionRun(
                        system_id=config.system_id,
                        question_id=question.question_id,
                        status="not_run",
                        abstained=True,
                        answer_state="not_run",
                        coverage=None,
                        citation_support_rate=None,
                        misleading_authority_count=None,
                        adverse_authority_count=None,
                        adverse_authority_preserved=None,
                        withheld_claim_count=None,
                        latency_ms=0.0,
                        token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                        retrieved_passage_ids=[],
                        reason="system_not_available:" + config.status,
                        result_sha256=None,
                    )
                )
                continue
            started = time.perf_counter()
            try:
                if config.system_id == "lexical_retrieval":
                    payload, ids = _run_lexical(db, question, limit=limit)
                elif config.system_id == "semantic_retrieval":
                    assert query_embedder is not None
                    payload, ids = _run_semantic(
                        db,
                        question,
                        limit=limit,
                        embedding_model=embedding_model,
                        query_embedder=query_embedder,
                    )
                elif config.system_id == "hybrid_rag":
                    assert query_embedder is not None
                    payload, ids = _run_hybrid(
                        db,
                        question,
                        limit=limit,
                        embedding_model=embedding_model,
                        query_embedder=query_embedder,
                    )
                elif config.system_id == "applicability_ranked_retrieval":
                    payload, ids = _run_applicability(db, question, limit=limit)
                else:
                    payload, ids = _run_verifier_answer(db, question, limit=limit)
            except Exception as exc:  # noqa: BLE001 - recorded per-question failure
                payload = {
                    "status": "failed",
                    "abstained": True,
                    "answer_state": "failed",
                    "coverage": None,
                    "reason": f"{type(exc).__name__}: {exc}",
                    "failure_category": "execution_error",
                    "hits": [],
                    "stages": {"error": f"{type(exc).__name__}: {exc}"},
                }
                ids = []
            elapsed = round((time.perf_counter() - started) * 1000, 3)
            status = str(payload.get("status", "completed"))
            runs.append(
                QuestionRun(
                    system_id=config.system_id,
                    question_id=question.question_id,
                    status=status,
                    abstained=bool(payload.get("abstained", True)),
                    answer_state=str(payload.get("answer_state", "")),
                    coverage=payload.get("coverage")
                    if isinstance(payload.get("coverage"), int)
                    else None,
                    citation_support_rate=payload.get("citation_support_rate")
                    if isinstance(payload.get("citation_support_rate"), (int, float))
                    else None,
                    misleading_authority_count=payload.get("misleading_authority_count")
                    if isinstance(payload.get("misleading_authority_count"), int)
                    else None,
                    adverse_authority_count=payload.get("adverse_authority_count")
                    if isinstance(payload.get("adverse_authority_count"), int)
                    else None,
                    adverse_authority_preserved=payload.get("adverse_authority_preserved")
                    if isinstance(payload.get("adverse_authority_preserved"), bool)
                    else None,
                    withheld_claim_count=payload.get("withheld_claim_count")
                    if isinstance(payload.get("withheld_claim_count"), int)
                    else None,
                    latency_ms=elapsed,
                    token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    retrieved_passage_ids=ids,
                    reason=str(payload.get("reason", "")),
                    failure_category=(
                        str(payload.get("failure_category"))
                        if payload.get("failure_category") is not None
                        else None
                    ),
                    citation_identity_verified_rate=payload.get("citation_identity_verified_rate")
                    if isinstance(payload.get("citation_identity_verified_rate"), (int, float))
                    else None,
                    approved_claim_count=payload.get("approved_claim_count")
                    if isinstance(payload.get("approved_claim_count"), int)
                    else None,
                    result_sha256=_sha_json(
                        {"question": _question_payload(question), "output": payload}
                    ),
                    stages=dict(payload.get("stages", {}))
                    if isinstance(payload.get("stages"), dict)
                    else {},
                )
            )
        runs.append(
            QuestionRun(
                system_id="taxonation_ai_authorized_usage",
                question_id=question.question_id,
                status="not_run",
                abstained=True,
                answer_state="not_run",
                coverage=None,
                citation_support_rate=None,
                misleading_authority_count=None,
                adverse_authority_count=None,
                adverse_authority_preserved=None,
                withheld_claim_count=None,
                latency_ms=0.0,
                token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                retrieved_passage_ids=[],
                reason="no_authorized_taxonation_response_supplied",
            )
        )

    if taxonation_responses is not None:
        if not taxonation_authorization or not taxonation_authorization.get("authorized"):
            raise BenchmarkRunError(
                "Taxonation.ai responses require an explicit authorized usage record"
            )
        for question in questions:
            response_text = taxonation_responses.get(question.question_id)
            if response_text is None:
                continue
            runs = [
                run
                for run in runs
                if not (
                    run.system_id == "taxonation_ai_authorized_usage"
                    and run.question_id == question.question_id
                )
            ]
            runs.append(
                QuestionRun(
                    system_id="taxonation_ai_authorized_usage",
                    question_id=question.question_id,
                    status="supplied_authorized_response_pending_blind_review",
                    abstained=False,
                    answer_state="external_response",
                    coverage=None,
                    citation_support_rate=None,
                    misleading_authority_count=None,
                    adverse_authority_count=None,
                    adverse_authority_preserved=None,
                    withheld_claim_count=None,
                    latency_ms=0.0,
                    token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    retrieved_passage_ids=[],
                    reason="authorized_response_supplied_no_unblinded_scoring",
                    result_sha256=_sha_json(
                        {"question_id": question.question_id, "response": response_text}
                    ),
                )
            )

    summary: dict[str, dict[str, object]] = {}
    for config in configs:
        rows = [run for run in runs if run.system_id == config.system_id]
        completed = [run for run in rows if run.status == "completed"]
        summary[config.system_id] = {
            "status": config.status,
            "questions": len(rows),
            "completed": len(completed),
            "not_run_or_failed": len(rows) - len(completed),
            "abstention_rate": round(
                sum(1 for run in completed if run.abstained) / len(completed), 6
            )
            if completed
            else None,
            "coverage_rate": round(
                sum((run.coverage or 0) for run in completed) / len(completed), 6
            )
            if completed
            else None,
            "citation_support_rate_mean": _mean(
                [
                    run.citation_support_rate
                    for run in completed
                    if run.citation_support_rate is not None
                ]
            ),
            "citation_identity_verified_rate_mean": _mean(
                [
                    run.citation_identity_verified_rate
                    for run in completed
                    if run.citation_identity_verified_rate is not None
                ]
            ),
            "approved_claim_count_mean": _mean(
                [
                    run.approved_claim_count
                    for run in completed
                    if run.approved_claim_count is not None
                ]
            ),
            "misleading_authority_rate_mean": _mean(
                [
                    (run.misleading_authority_count or 0) / max(1, len(run.retrieved_passage_ids))
                    for run in completed
                    if run.misleading_authority_count is not None
                ]
            ),
            "misleading_authority_count_mean": _mean(
                [
                    (run.misleading_authority_count or 0)
                    for run in completed
                    if run.misleading_authority_count is not None
                ]
            ),
            "adverse_authority_preserved_count": sum(
                1 for run in completed if run.adverse_authority_preserved is True
            ),
            "adverse_coverage_status": "not_measured_no_professional_labels",
            "failure_categories": {
                key: sum(1 for run in completed if run.failure_category == key)
                for key in sorted(
                    {run.failure_category for run in completed if run.failure_category is not None}
                )
            },
            "withheld_claim_count_mean": _mean(
                [
                    run.withheld_claim_count
                    for run in completed
                    if run.withheld_claim_count is not None
                ]
            ),
            "latency_ms_mean": _mean([run.latency_ms for run in completed]),
            "total_tokens": sum(run.token_usage["total_tokens"] for run in completed),
            "legal_answer_correctness": "not_measured_no_professionally_reviewed_reference_answers",
        }
    stage_summary: dict[str, dict[str, int]] = {}
    for config in configs:
        rows = [
            run for run in runs if run.system_id == config.system_id and run.status == "completed"
        ]
        if rows:
            stage_summary[config.system_id] = {
                key: sum(1 for run in rows if run.failure_category == key)
                for key in sorted(
                    {run.failure_category for run in rows if run.failure_category is not None}
                )
            }
    return {
        "runner_version": "benchmark_runner_v2",
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "purpose": "reproducible_execution_not_superiority_claim",
        "dataset_version": dataset_version,
        "dataset_sha256": _sha_json([_question_payload(item) for item in questions]),
        "corpus": corpus_fingerprint(db),
        "configurations": [asdict(item) for item in configs],
        "summary": summary,
        "stage_summary": stage_summary,
        "runs": [asdict(run) for run in runs],
        "taxonation_arm": {
            "status": "requires_authorized_normal_product_usage_and_blind_review",
            "comparative_scores_generated": False,
            "notice": "No Taxonation.ai response, score or superiority claim was fabricated.",
        },
        "held_out_policy": {
            "allow_held_out": allow_held_out,
            "splits_run": sorted({item.split for item in questions}),
            "notice": "Keep held-out questions separate from rule tuning and model development.",
        },
        "limitations": [
            "Local extractive systems use zero external inference tokens.",
            "Semantic and hybrid arms need a local query embedder and pgvector; "
            "they are not run with paid or external calls.",
            "Legal correctness is not measured without independently reviewed reference answers.",
            "Adverse-authority coverage is not measured: no professionally reviewed labels exist.",
            "Reported differences are measurements on the dev question set only.",
        ],
    }


def _mean(values: list[float | int]) -> float | None:
    if not values:
        return None
    return round(sum(float(value) for value in values) / len(values), 6)


def build_blinded_review_package(
    run: dict[str, object],
    *,
    system_outputs: dict[str, dict[str, str]],
    authorization: dict[str, object],
    seed: int = 20261218,
) -> dict[str, object]:
    """Create a blinded package for manual comparison without revealing system ids.

    The caller must supply authorized Taxonation answers and equalized question
    conditions. The returned package contains only randomized labels and the
    answers; the mapping stays in a separate sealed field for later analysis.
    """

    if not authorization.get("authorized"):
        raise BenchmarkRunError("authorized Taxonation usage record is required")
    questions = {str(item["question_id"]) for item in run.get("runs", [])}  # type: ignore[union-attr]
    for system_id, answers in system_outputs.items():
        if system_id not in SUPPORTED_SYSTEMS:
            raise BenchmarkRunError(f"unsupported system id {system_id}")
        missing = questions - set(answers)
        if missing:
            raise BenchmarkRunError(
                f"system {system_id} is missing answers for {len(missing)} question(s)"
            )
    rng = random.Random(seed)  # noqa: S311 - deterministic blinding labels
    package: list[dict[str, object]] = []
    mapping: list[dict[str, str]] = []
    for question_id in sorted(questions):
        labels = list(system_outputs)
        rng.shuffle(labels)
        for index, label in enumerate(labels):
            alias = f"arm-{index + 1}"
            package.append(
                {
                    "question_id": question_id,
                    "blinded_arm": alias,
                    "answer_text": system_outputs[label][question_id],
                }
            )
            mapping.append({"question_id": question_id, "blinded_arm": alias, "system_id": label})
    return {
        "status": "blinded_package_for_independent_manual_scoring",
        "authorization": authorization,
        "records": package,
        "sealed_mapping": mapping,
        "notice": (
            "Do not open the sealed mapping before independent professional scoring. "
            "The package is not a comparative result."
        ),
    }


def load_reviewed_scores(path_or_records: list[dict[str, Any]]) -> list[ScoreRecord]:
    """Load blinded scored records; unblinded or partial records are rejected later."""

    return [ScoreRecord.from_dict(item) for item in path_or_records]


def comparative_summary(
    scores: list[dict[str, Any]], *, system_a: str, system_b: str
) -> dict[str, object]:
    """Aggregate only independently reviewed blinded scores."""

    records = load_reviewed_scores(scores)
    return {
        "system_a": compute_system_metrics(records, system_id=system_a).__dict__,
        "system_b": compute_system_metrics(records, system_id=system_b).__dict__,
        "comparison": compare_systems(records, system_a, system_b),
        "notice": (
            "Scores must come from independent professional reviewers with effective "
            "blinding. These numbers are estimates on the reviewed set, not a "
            "general superiority claim."
        ),
    }
