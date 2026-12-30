"""Learning-to-rank research framework with blocked training gates.

Only deterministic feature scoring and evaluation are implemented. Supervised
training stays blocked until a professionally judged dataset exists, has
case-family split separation and receives explicit owner approval.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from statistics import mean

TOKEN_RE = re.compile(r"[a-z0-9]+")
FEATURE_WEIGHTS: dict[str, float] = {
    "lexical_overlap": 1.0,
    "embedding_similarity": 1.2,
    "exact_section_match": 2.0,
    "temporal_compatible": 0.6,
    "jurisdiction_match": 0.5,
    "proceeding_match": 0.4,
    "material_fact_similarity": 0.9,
    "verified_citation_support": 1.5,
    "authority_hierarchy": 0.2,
}


class TrainingBlockedError(RuntimeError):
    """Supervised ranking training prerequisites are not satisfied."""


@dataclass(frozen=True)
class RankingFeatures:
    lexical_overlap: float = 0.0
    embedding_similarity: float = 0.0
    exact_section_match: float = 0.0
    temporal_compatible: float = 0.0
    jurisdiction_match: float = 0.0
    proceeding_match: float = 0.0
    material_fact_similarity: float = 0.0
    verified_citation_support: float = 0.0
    authority_hierarchy: float = 0.0


@dataclass(frozen=True)
class RankingExample:
    query_id: str
    passage_id: str
    family: str
    split: str
    features: RankingFeatures
    relevance: int
    review_status: str
    reviewer_id: str | None = None
    adverse: bool = False
    misleading: bool = False


@dataclass(frozen=True)
class RankedJudgment:
    query_id: str
    ranked_ids: tuple[str, ...]
    relevant_ids: frozenset[str]
    misleading_ids: frozenset[str] = frozenset()
    adverse_ids: frozenset[str] = frozenset()


def extract_features(query: str, passage: str, **verified: float) -> RankingFeatures:
    query_tokens = set(TOKEN_RE.findall(query.casefold()))
    passage_tokens = set(TOKEN_RE.findall(passage.casefold()))
    overlap = len(query_tokens & passage_tokens) / len(query_tokens) if query_tokens else 0.0
    values = {
        "lexical_overlap": overlap,
        "embedding_similarity": float(verified.get("embedding_similarity", 0.0)),
        "exact_section_match": float(verified.get("exact_section_match", 0.0)),
        "temporal_compatible": float(verified.get("temporal_compatible", 0.0)),
        "jurisdiction_match": float(verified.get("jurisdiction_match", 0.0)),
        "proceeding_match": float(verified.get("proceeding_match", 0.0)),
        "material_fact_similarity": float(verified.get("material_fact_similarity", 0.0)),
        "verified_citation_support": float(verified.get("verified_citation_support", 0.0)),
        "authority_hierarchy": float(verified.get("authority_hierarchy", 0.0)),
    }
    return RankingFeatures(**values)


def deterministic_score(example: RankingExample) -> float:
    """Transparent baseline score. It ranks but never silently drops a case."""

    values = vars(example.features)
    score = sum(FEATURE_WEIGHTS[name] * float(values[name]) for name in FEATURE_WEIGHTS)
    if not example.adverse:
        if example.features.temporal_compatible == 0.0:
            score -= 2.0
        if example.features.jurisdiction_match == 0.0:
            score -= 1.5
        if example.features.proceeding_match == 0.0:
            score -= 0.75
    if example.misleading:
        score -= 1.0
    return round(score, 6)


def rank_examples(examples: list[RankingExample]) -> list[RankingExample]:
    """Return every example, ordered by score with stable tie-breaks."""

    return sorted(examples, key=lambda item: (-deterministic_score(item), item.passage_id))


def validate_judged_dataset(
    examples: list[RankingExample], *, require_professional_review: bool = True
) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    families: dict[str, set[str]] = {}
    for item in examples:
        key = (item.query_id, item.passage_id)
        if key in seen:
            errors.append(f"duplicate pair {key}")
        seen.add(key)
        if item.split not in {"dev", "validation", "held_out"}:
            errors.append(f"{key}: invalid split {item.split!r}")
        if item.relevance not in {0, 1, 2, 3}:
            errors.append(f"{key}: relevance must be 0..3")
        families.setdefault(item.family, set()).add(item.split)
        if require_professional_review:
            if item.review_status != "professionally_reviewed":
                errors.append(f"{key}: not professionally reviewed")
            if not item.reviewer_id:
                errors.append(f"{key}: missing reviewer_id")
    for family, splits in families.items():
        if len(splits) > 1:
            errors.append(f"family {family!r} leaks across splits {sorted(splits)}")
    return errors


def training_blockers(
    examples: list[RankingExample],
    *,
    owner_approved: bool = False,
    min_reviewed_pairs: int = 50,
) -> list[str]:
    blockers: list[str] = []
    if not owner_approved:
        blockers.append("explicit owner approval is required before training")
    errors = validate_judged_dataset(examples)
    blockers.extend(errors)
    if not errors:
        if len(examples) < min_reviewed_pairs:
            blockers.append(
                f"need at least {min_reviewed_pairs} professionally reviewed pairs; "
                f"have {len(examples)}"
            )
        if not any(item.split == "held_out" for item in examples):
            blockers.append("a held-out split is required")
    return blockers


def train_supervised_ranker(
    examples: list[RankingExample], *, owner_approved: bool = False
) -> None:
    """Fail closed: no paid training, no unreviewed labels, no leakage."""

    blockers = training_blockers(examples, owner_approved=owner_approved)
    if blockers:
        raise TrainingBlockedError("; ".join(blockers))
    raise TrainingBlockedError(
        "No approved training pipeline is implemented in this repository slice."
    )


def _ndcg(ranked: tuple[str, ...], relevant: frozenset[str], k: int) -> float:
    dcg = sum(
        1.0 / math.log2(index + 2) for index, item in enumerate(ranked[:k]) if item in relevant
    )
    ideal = sum(1.0 / math.log2(index + 2) for index in range(min(k, len(relevant))))
    return dcg / ideal if ideal else 0.0


def evaluate_ranking(judgments: list[RankedJudgment], *, k: int = 5) -> dict[str, float]:
    if not judgments:
        return {}
    reciprocal: list[float] = []
    ndcgs: list[float] = []
    recalls: list[float] = []
    misleading_hits: list[float] = []
    adverse_rejections: list[float] = []
    for item in judgments:
        top = item.ranked_ids[:k]
        rank = next((i + 1 for i, pid in enumerate(top) if pid in item.relevant_ids), None)
        reciprocal.append(1.0 / rank if rank else 0.0)
        ndcgs.append(_ndcg(item.ranked_ids, item.relevant_ids, k))
        recalls.append(
            len(set(top) & item.relevant_ids) / len(item.relevant_ids) if item.relevant_ids else 0.0
        )
        if item.misleading_ids:
            misleading_hits.append(1.0 if set(top) & item.misleading_ids else 0.0)
        if item.adverse_ids:
            adverse_rejections.append(1.0 if not (set(top) & item.adverse_ids) else 0.0)
    return {
        "mrr": round(mean(reciprocal), 6),
        "ndcg_at_k": round(mean(ndcgs), 6),
        "recall_at_k": round(mean(recalls), 6),
        "misleading_authority_rate": round(mean(misleading_hits), 6) if misleading_hits else 0.0,
        "adverse_false_rejection_rate": (
            round(mean(adverse_rejections), 6) if adverse_rejections else 0.0
        ),
        "queries": float(len(judgments)),
    }
