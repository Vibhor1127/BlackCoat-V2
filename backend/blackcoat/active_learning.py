"""Governed active-learning selection and uncertainty calibration foundation.

Reviewers choose examples where retrieval confidence is low, authorities
conflict, classifications differ, conclusions are unsupported, drafting quality
is poor or reviewers disagree. Consent, anonymization, provenance and owner
approval are checked before any example can become training eligible. The
module never invents probabilities of success or certainty percentages.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean


@dataclass(frozen=True)
class ReviewCandidate:
    example_id: str
    category: str
    confidence: float | None = None
    conflicting_authorities: bool = False
    classification_disagreement: bool = False
    unsupported_conclusion: bool = False
    drafting_quality: float | None = None
    reviewer_disagreement: bool = False
    consent: bool = False
    anonymized: bool = False
    provenance: str = ""
    reviewer_note: str = ""
    training_eligible_flag: bool = False


@dataclass(frozen=True)
class ReviewTask:
    example_id: str
    priority: float
    reasons: tuple[str, ...]
    training_eligible: bool
    training_blockers: tuple[str, ...]


def _priority(candidate: ReviewCandidate) -> tuple[float, tuple[str, ...]]:
    score = 0.0
    reasons: list[str] = []
    if candidate.confidence is not None:
        if candidate.confidence < 0.5:
            score += 3.0
            reasons.append("low_retrieval_confidence")
        elif candidate.confidence < 0.7:
            score += 1.5
            reasons.append("medium_retrieval_confidence")
    for flag, weight, label in (
        (candidate.conflicting_authorities, 2.5, "conflicting_authorities"),
        (candidate.classification_disagreement, 2.0, "classification_disagreement"),
        (candidate.unsupported_conclusion, 2.5, "unsupported_conclusion"),
        (candidate.reviewer_disagreement, 3.0, "reviewer_disagreement"),
    ):
        if flag:
            score += weight
            reasons.append(label)
    if candidate.drafting_quality is not None and candidate.drafting_quality < 6:
        score += 1.0
        reasons.append("poor_drafting_quality")
    return score, tuple(reasons)


def training_eligibility(
    candidate: ReviewCandidate, *, owner_approved: bool
) -> tuple[bool, tuple[str, ...]]:
    blockers: list[str] = []
    if not owner_approved:
        blockers.append("owner_approval_missing")
    if not candidate.training_eligible_flag:
        blockers.append("example_not_marked_training_eligible")
    if not candidate.consent:
        blockers.append("consent_missing")
    if not candidate.anonymized:
        blockers.append("anonymization_not_recorded")
    if not candidate.provenance.strip():
        blockers.append("provenance_missing")
    if candidate.reviewer_disagreement and not candidate.reviewer_note.strip():
        blockers.append("reviewer_disagreement_requires_explanation")
    return (not blockers, tuple(blockers))


def select_review_tasks(
    candidates: list[ReviewCandidate], *, limit: int = 20, owner_approved: bool = False
) -> list[ReviewTask]:
    """Prioritize examples for professional review; nothing trains automatically."""

    scored = []
    for candidate in candidates:
        priority, reasons = _priority(candidate)
        eligible, blockers = training_eligibility(candidate, owner_approved=owner_approved)
        scored.append(
            ReviewTask(
                example_id=candidate.example_id,
                priority=round(priority, 3),
                reasons=reasons or ("routine_random_audit_sample",),
                training_eligible=eligible,
                training_blockers=blockers,
            )
        )
    scored.sort(key=lambda item: (-item.priority, item.example_id))
    return scored[: max(0, limit)]


def calibration_report(
    observations: list[tuple[float, float]], *, bins: int = 10, conformal_min_samples: int = 200
) -> dict[str, object]:
    """Compute empirical Brier score and ECE for a labelled calibration set."""

    if not observations:
        return {"count": 0, "brier": None, "ece": None, "conformal_ready": False}
    brier = mean((probability - outcome) ** 2 for probability, outcome in observations)
    bucket_rows: dict[int, list[tuple[float, float]]] = {i: [] for i in range(bins)}
    for probability, outcome in observations:
        clipped = min(max(probability, 0.0), 1.0)
        index = min(bins - 1, int(clipped * bins))
        bucket_rows[index].append((clipped, outcome))
    ece = 0.0
    total = len(observations)
    for rows in bucket_rows.values():
        if not rows:
            continue
        bucket_confidence = mean(p for p, _ in rows)
        bucket_accuracy = mean(y for _, y in rows)
        ece += (len(rows) / total) * abs(bucket_accuracy - bucket_confidence)
    return {
        "count": total,
        "brier": round(brier, 6),
        "ece": round(ece, 6),
        "conformal_ready": total >= conformal_min_samples,
        "notice": (
            "Calibration is measured on labelled examples only. It is not a probability of "
            "winning a case or a certainty percentage for an unlabelled matter."
        ),
    }


def selective_prediction_curve(
    observations: list[tuple[float, float]], thresholds: tuple[float, ...] = (0.5, 0.7, 0.8, 0.9)
) -> list[dict[str, float | int | None]]:
    curve: list[dict[str, float | int | None]] = []
    for threshold in thresholds:
        chosen = [row for row in observations if row[0] >= threshold]
        coverage = len(chosen) / len(observations) if observations else 0.0
        accuracy = mean(y for _, y in chosen) if chosen else None
        curve.append(
            {
                "threshold": threshold,
                "coverage": round(coverage, 6),
                "selective_accuracy": round(accuracy, 6) if accuracy is not None else None,
                "selected": len(chosen),
            }
        )
    return curve
