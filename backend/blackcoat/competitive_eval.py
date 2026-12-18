"""Reproducible competitive legal-answer benchmark framework.

This module defines the data contract and scoring rules for comparing legal
answer systems, including an authorized Taxonation.ai usage arm. It does not
produce comparative results: records must come from independently reviewed,
blinded professional scoring under equalized question conditions.

Development, validation and final held-out examples must be separate, and no
case or document family may cross a split boundary. That prevents leakage and
prevents tuning against the final comparative test set.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

ALLOWED_SPLITS = frozenset({"dev", "validation", "held_out"})
REQUIRED_METRICS = (
    "legal_answer_correctness",
    "material_omission",
    "citation_authenticity",
    "citation_claim_support",
    "temporal_applicability",
    "jurisdictional_applicability",
    "financial_calculation_accuracy",
    "adverse_authority_coverage",
    "unsupported_proposition",
    "correct_abstention",
    "answer_coverage",
    "drafting_quality",
)
RATE_METRICS = (
    "material_omission",
    "citation_authenticity",
    "citation_claim_support",
    "temporal_applicability",
    "jurisdictional_applicability",
    "financial_calculation_accuracy",
    "adverse_authority_coverage",
    "unsupported_proposition",
    "correct_abstention",
)


class BenchmarkValidationError(ValueError):
    """The question bank or scoring record cannot support a fair comparison."""


@dataclass(frozen=True)
class BenchmarkQuestion:
    question_id: str
    category: str
    difficulty: str
    split: str
    family: str
    question: str
    as_of: str | None = None
    evidence: str = ""
    reference_answer: str = ""
    expert_reviewed: bool = False
    reviewer_ids: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> BenchmarkQuestion:
        return cls(
            question_id=str(value.get("question_id", "")),
            category=str(value.get("category", "")),
            difficulty=str(value.get("difficulty", "")),
            split=str(value.get("split", "")),
            family=str(value.get("family", "")),
            question=str(value.get("question", "")),
            as_of=value.get("as_of"),
            evidence=str(value.get("evidence", "")),
            reference_answer=str(value.get("reference_answer", "")),
            expert_reviewed=bool(value.get("expert_reviewed", False)),
            reviewer_ids=tuple(str(item) for item in value.get("reviewer_ids", [])),
        )


@dataclass(frozen=True)
class ScoreRecord:
    question_id: str
    system_id: str
    category: str
    difficulty: str
    reviewer_id: str
    blinded: bool
    scores: dict[str, float | bool | None]
    cost_usd: float = 0.0
    latency_ms: float = 0.0

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ScoreRecord:
        return cls(
            question_id=str(value.get("question_id", "")),
            system_id=str(value.get("system_id", "")),
            category=str(value.get("category", "")),
            difficulty=str(value.get("difficulty", "")),
            reviewer_id=str(value.get("reviewer_id", "")),
            blinded=bool(value.get("blinded", False)),
            scores=dict(value.get("scores", {})),
            cost_usd=float(value.get("cost_usd", 0.0)),
            latency_ms=float(value.get("latency_ms", 0.0)),
        )


def validate_question_bank(
    questions: list[BenchmarkQuestion],
    *,
    require_professional_review: bool = False,
    target_size: int = 200,
) -> list[str]:
    """Return validation errors; an empty list means the bank is usable."""

    errors: list[str] = []
    seen: set[str] = set()
    split_by_family: dict[str, set[str]] = defaultdict(set)
    for index, item in enumerate(questions):
        label = item.question_id or f"index-{index}"
        if not item.question_id:
            errors.append(f"{label}: missing question_id")
        elif item.question_id in seen:
            errors.append(f"{label}: duplicate question_id")
        seen.add(item.question_id)
        if item.split not in ALLOWED_SPLITS:
            errors.append(f"{label}: invalid split {item.split!r}")
        for field_name in ("category", "difficulty", "family", "question"):
            if not getattr(item, field_name).strip():
                errors.append(f"{label}: missing {field_name}")
        split_by_family[item.family].add(item.split)
        if require_professional_review:
            if not item.expert_reviewed:
                errors.append(f"{label}: not professionally reviewed")
            if not item.reference_answer.strip():
                errors.append(f"{label}: missing expert reference answer")
            if item.split == "held_out" and len(set(item.reviewer_ids)) < 2:
                errors.append(f"{label}: held-out item needs two independent reviewers")
    for family, splits in split_by_family.items():
        if family and len(splits) > 1:
            errors.append(f"family {family!r} appears in multiple splits: {sorted(splits)}")
    if len(questions) > target_size:
        errors.append(f"question bank has more than the approved target size {target_size}")
    return errors


def assert_valid_question_bank(
    questions: list[BenchmarkQuestion], *, require_professional_review: bool = False
) -> None:
    errors = validate_question_bank(
        questions, require_professional_review=require_professional_review
    )
    if errors:
        raise BenchmarkValidationError("; ".join(errors))


@dataclass(frozen=True)
class SystemMetrics:
    system_id: str
    question_count: int
    metrics: dict[str, float | None]
    by_category: dict[str, dict[str, float | None]] = field(default_factory=dict)
    by_difficulty: dict[str, dict[str, float | None]] = field(default_factory=dict)


def _average(values: list[float]) -> float | None:
    return round(mean(values), 6) if values else None


def _metric_value(record: ScoreRecord, key: str) -> float | None:
    raw = record.scores.get(key)
    if raw is None:
        return None
    if isinstance(raw, bool):
        return 1.0 if raw else 0.0
    return float(raw)


def _aggregate(records: list[ScoreRecord]) -> dict[str, float | None]:
    aggregated: dict[str, float | None] = {}
    correctness = [
        value
        for value in (_metric_value(record, "legal_answer_correctness") for record in records)
        if value is not None
    ]
    aggregated["legal_answer_correctness_mean"] = _average(correctness)
    coverage = [
        value
        for value in (_metric_value(record, "answer_coverage") for record in records)
        if value is not None
    ]
    aggregated["answer_coverage_mean"] = _average(coverage)
    drafting = [
        value
        for value in (_metric_value(record, "drafting_quality") for record in records)
        if value is not None
    ]
    aggregated["drafting_quality_mean"] = _average(drafting)
    for key in RATE_METRICS:
        values = [
            value
            for value in (_metric_value(record, key) for record in records)
            if value is not None
        ]
        aggregated[f"{key}_rate"] = _average(values)
    aggregated["mean_cost_usd"] = _average([record.cost_usd for record in records])
    aggregated["mean_latency_ms"] = _average([record.latency_ms for record in records])
    return aggregated


def compute_system_metrics(
    scores: list[ScoreRecord], *, system_id: str | None = None
) -> SystemMetrics:
    """Aggregate blinded professional scores by system, category and difficulty."""

    if not scores:
        raise BenchmarkValidationError("no score records supplied")
    chosen_id = system_id or scores[0].system_id
    rows = [row for row in scores if row.system_id == chosen_id]
    if not rows:
        raise BenchmarkValidationError(f"no records for system {chosen_id!r}")
    if any(not row.blinded for row in rows):
        raise BenchmarkValidationError("scores must be blinded before aggregation")
    categories: dict[str, list[ScoreRecord]] = defaultdict(list)
    difficulties: dict[str, list[ScoreRecord]] = defaultdict(list)
    for row in rows:
        categories[row.category].append(row)
        difficulties[row.difficulty].append(row)
    return SystemMetrics(
        system_id=chosen_id,
        question_count=len({row.question_id for row in rows}),
        metrics=_aggregate(rows),
        by_category={key: _aggregate(value) for key, value in sorted(categories.items())},
        by_difficulty={key: _aggregate(value) for key, value in sorted(difficulties.items())},
    )


def paired_bootstrap_interval(
    differences: list[float], *, resamples: int = 2000, seed: int = 20261218
) -> dict[str, float | int]:
    """Deterministic percentile interval for a paired mean difference."""

    if not differences:
        raise BenchmarkValidationError("paired differences must not be empty")
    rng = random.Random(seed)  # noqa: S311 - deterministic non-cryptographic resampling
    size = len(differences)
    observed = mean(differences)
    estimates = sorted(
        mean(differences[rng.randrange(size)] for _ in range(size))
        for _ in range(max(1, resamples))
    )
    low_index = max(0, int(0.025 * len(estimates)) - 1)
    high_index = min(len(estimates) - 1, int(0.975 * len(estimates)))
    return {
        "mean_difference": round(observed, 6),
        "ci_low": round(estimates[low_index], 6),
        "ci_high": round(estimates[high_index], 6),
        "pairs": size,
        "resamples": resamples,
    }


def compare_systems(
    scores: list[ScoreRecord],
    system_a: str,
    system_b: str,
    metric: str = "legal_answer_correctness",
) -> dict[str, Any]:
    """Compare two systems on paired, blinded question-level scores."""

    key = (
        f"{metric}_mean"
        if metric in {"legal_answer_correctness", "answer_coverage", "drafting_quality"}
        else f"{metric}_rate"
    )
    by_question_a: dict[str, float] = {}
    by_question_b: dict[str, float] = {}
    for row in scores:
        if not row.blinded:
            raise BenchmarkValidationError("comparison requires blinded score records")
        value = _metric_value(row, metric)
        if value is None:
            continue
        if row.system_id == system_a:
            by_question_a[row.question_id] = value
        elif row.system_id == system_b:
            by_question_b[row.question_id] = value
    shared = sorted(set(by_question_a) & set(by_question_b))
    if not shared:
        raise BenchmarkValidationError("no paired questions for the two systems")
    differences = [by_question_a[qid] - by_question_b[qid] for qid in shared]
    return {
        "system_a": system_a,
        "system_b": system_b,
        "metric": key,
        "estimate": paired_bootstrap_interval(differences),
        "interpretation": "difference_estimate_only_not_a_superiority_claim",
        "limits": [
            "Requires equalized question wording, dates and evidence.",
            "Requires independent professional review and effective blinding.",
            "Taxonation.ai responses must come only from authorized normal product usage.",
            "Uncertainty is sampling uncertainty over this reviewed set, not legal certainty.",
        ],
    }
