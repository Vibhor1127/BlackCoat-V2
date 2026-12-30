"""Tests for the competitive benchmark framework."""

from blackcoat.competitive_eval import (
    BenchmarkQuestion,
    BenchmarkValidationError,
    ScoreRecord,
    compare_systems,
    compute_system_metrics,
    paired_bootstrap_interval,
    validate_question_bank,
)


def question(**overrides: object) -> BenchmarkQuestion:
    base = {
        "question_id": "q1",
        "category": "itc_mismatch",
        "difficulty": "medium",
        "split": "dev",
        "family": "matter-family-1",
        "question": "Synthetic development question?",
        "reference_answer": "Synthetic reviewed reference.",
        "expert_reviewed": False,
        "reviewer_ids": (),
    }
    base.update(overrides)
    return BenchmarkQuestion(**base)


def score(system: str, question_id: str, **overrides: object) -> ScoreRecord:
    base = {
        "question_id": question_id,
        "system_id": system,
        "category": "itc_mismatch",
        "difficulty": "medium",
        "reviewer_id": "reviewer-1",
        "blinded": True,
        "scores": {
            "legal_answer_correctness": 0.8,
            "material_omission": False,
            "citation_authenticity": True,
            "citation_claim_support": True,
            "temporal_applicability": True,
            "jurisdictional_applicability": True,
            "financial_calculation_accuracy": None,
            "adverse_authority_coverage": True,
            "unsupported_proposition": False,
            "correct_abstention": None,
            "answer_coverage": 0.75,
            "drafting_quality": 8,
        },
        "cost_usd": 0.02,
        "latency_ms": 1200.0,
    }
    base.update(overrides)
    return ScoreRecord(**base)


def test_question_bank_rejects_split_leakage_and_unreviewed_held_out() -> None:
    bank = [
        question(question_id="q1", family="fam-1", split="dev"),
        question(question_id="q2", family="fam-2", split="validation"),
        question(
            question_id="q3",
            family="fam-3",
            split="held_out",
            expert_reviewed=True,
            reference_answer="Synthetic reference.",
            reviewer_ids=("reviewer-1",),
        ),
    ]
    assert validate_question_bank(bank) == []
    assert any(
        "two independent reviewers" in error
        for error in validate_question_bank(bank, require_professional_review=True)
    )
    leaked = [bank[0], question(question_id="q4", family="fam-1", split="held_out")]
    assert any("multiple splits" in error for error in validate_question_bank(leaked))
    duplicate = [bank[0], question(question_id="q1", family="fam-9")]
    assert any("duplicate" in error for error in validate_question_bank(duplicate))


def test_metrics_are_blinded_and_grouped_by_category_and_difficulty() -> None:
    rows = [
        score("lexical", "q1"),
        score(
            "lexical",
            "q2",
            category="blocked_credit",
            difficulty="hard",
            scores={
                "legal_answer_correctness": 0.4,
                "material_omission": True,
                "citation_authenticity": False,
                "citation_claim_support": False,
                "temporal_applicability": True,
                "jurisdictional_applicability": True,
                "adverse_authority_coverage": False,
                "unsupported_proposition": True,
                "answer_coverage": 0.5,
                "drafting_quality": 4,
            },
        ),
    ]
    metrics = compute_system_metrics(rows, system_id="lexical")
    assert metrics.question_count == 2
    assert metrics.metrics["legal_answer_correctness_mean"] == 0.6
    assert metrics.metrics["material_omission_rate"] == 0.5
    assert metrics.metrics["citation_authenticity_rate"] == 0.5
    assert metrics.by_category["blocked_credit"]["material_omission_rate"] == 1.0
    assert metrics.by_difficulty["hard"]["answer_coverage_mean"] == 0.5
    assert metrics.metrics["financial_calculation_accuracy_rate"] is None
    try:
        compute_system_metrics([score("lexical", "q1", blinded=False)])
    except BenchmarkValidationError as exc:
        assert "blinded" in str(exc)
    else:
        raise AssertionError("unblinded score was accepted")


def test_paired_comparison_reports_uncertainty_without_superiority_claim() -> None:
    rows = [
        score("hybrid", "q1", scores={"legal_answer_correctness": 0.9}),
        score("hybrid", "q2", scores={"legal_answer_correctness": 0.8}),
        score("taxonation", "q1", scores={"legal_answer_correctness": 0.7}),
        score("taxonation", "q2", scores={"legal_answer_correctness": 0.6}),
    ]
    comparison = compare_systems(rows, "hybrid", "taxonation")
    assert comparison["estimate"]["mean_difference"] == 0.2
    assert comparison["estimate"]["pairs"] == 2
    assert comparison["interpretation"] == "difference_estimate_only_not_a_superiority_claim"
    assert any("Taxonation.ai" in limit for limit in comparison["limits"])
    repeated = paired_bootstrap_interval([0.1, 0.2, 0.3], resamples=100)
    assert repeated == paired_bootstrap_interval([0.1, 0.2, 0.3], resamples=100)
    try:
        compare_systems([score("hybrid", "q1", blinded=False)], "hybrid", "taxonation")
    except BenchmarkValidationError as exc:
        assert "blinded" in str(exc)
    else:
        raise AssertionError("unblinded comparison was accepted")
