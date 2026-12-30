"""Tests for governed active-learning selection and calibration."""

from blackcoat.active_learning import (
    ReviewCandidate,
    calibration_report,
    select_review_tasks,
    selective_prediction_curve,
    training_eligibility,
)


def candidate(**overrides: object) -> ReviewCandidate:
    base = {
        "example_id": "ex-1",
        "category": "itc_mismatch",
        "confidence": 0.9,
        "conflicting_authorities": False,
        "classification_disagreement": False,
        "unsupported_conclusion": False,
        "drafting_quality": 8.0,
        "reviewer_disagreement": False,
        "consent": True,
        "anonymized": True,
        "provenance": "synthetic-evaluation:ex-1",
        "reviewer_note": "Synthetic reason.",
        "training_eligible_flag": True,
    }
    base.update(overrides)
    return ReviewCandidate(**base)


def test_selection_prioritizes_uncertainty_conflict_and_disagreement() -> None:
    routine = candidate(example_id="routine")
    low = candidate(example_id="low-confidence", confidence=0.3)
    conflict = candidate(
        example_id="conflict",
        confidence=0.8,
        conflicting_authorities=True,
        reviewer_disagreement=True,
        drafting_quality=4.0,
        reviewer_note="Reviewers disagree on adverse authority treatment.",
    )
    tasks = select_review_tasks([routine, low, conflict], limit=2)
    assert [task.example_id for task in tasks] == ["conflict", "low-confidence"]
    assert "conflicting_authorities" in tasks[0].reasons
    assert "reviewer_disagreement" in tasks[0].reasons
    assert "poor_drafting_quality" in tasks[0].reasons
    assert "routine_random_audit_sample" in select_review_tasks([routine])[0].reasons


def test_training_eligibility_fails_closed_without_consent_provenance_or_owner() -> None:
    eligible, blockers = training_eligibility(candidate(), owner_approved=True)
    assert eligible is True
    assert blockers == ()

    no_consent = candidate(consent=False, anonymized=False, provenance="")
    eligible, blockers = training_eligibility(no_consent, owner_approved=False)
    assert eligible is False
    assert {
        "consent_missing",
        "anonymization_not_recorded",
        "provenance_missing",
        "owner_approval_missing",
    } <= set(blockers)

    disagreement = candidate(reviewer_disagreement=True, reviewer_note="")
    _, blockers = training_eligibility(disagreement, owner_approved=True)
    assert "reviewer_disagreement_requires_explanation" in blockers

    task = select_review_tasks([no_consent], owner_approved=False)[0]
    assert task.training_eligible is False


def test_calibration_and_selective_prediction_do_not_claim_case_certainty() -> None:
    report = calibration_report([(0.9, 1.0), (0.1, 0.0)])
    assert report["count"] == 2
    assert report["brier"] == 0.01
    assert report["ece"] == 0.1
    assert report["conformal_ready"] is False
    assert "not a probability of winning a case" in str(report["notice"])

    empty = calibration_report([])
    assert empty["brier"] is None

    curve = selective_prediction_curve([(0.9, 1.0), (0.4, 0.0)], thresholds=(0.8,))
    assert curve[0]["coverage"] == 0.5
    assert curve[0]["selective_accuracy"] == 1.0
    assert curve[0]["selected"] == 1
