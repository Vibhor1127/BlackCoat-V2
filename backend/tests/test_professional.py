"""The practice layer must stay separate from statutory authority."""

import json
from pathlib import Path

import pytest
from blackcoat.professional import (
    PracticeError,
    ProfessionalFeedback,
    classify_issue,
    fine_tuning_gate,
    load_catalog,
    validate_feedback,
)

CATALOG = Path(__file__).resolve().parents[2] / "data" / "professional" / "practice_catalog.json"


def test_catalog_declares_practice_authority_and_never_law() -> None:
    catalog = load_catalog(CATALOG)
    assert catalog.authority == "professional_experience"
    assert "not law" in catalog.notice
    assert catalog.coverage() == {
        "workflows": 5,
        "issue_categories": 8,
        "drafting_guidelines": 6,
        "reference_examples": 3,
        "feedback_channels": 3,
    }
    assert all(item.review_status == "draft" for item in catalog.items)
    assert all(item.citable_as_law is False for item in catalog.items)


def test_catalog_rejects_statutory_authority_claim(tmp_path: Path) -> None:
    payload = json.loads(CATALOG.read_text(encoding="utf-8"))
    payload["authority"] = "statute"
    bad = tmp_path / "catalog.json"
    bad.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(PracticeError):
        load_catalog(bad)


def test_issue_classification_uses_keywords_and_can_miss() -> None:
    catalog = load_catalog(CATALOG)
    matched = classify_issue(catalog, "Can we take input tax credit on this invoice?")
    assert matched is not None
    assert matched.id == "itc.eligibility"
    assert classify_issue(catalog, "gold jewellery rate") is None


def test_feedback_requires_consent_deidentification_and_a_reviewer_role() -> None:
    valid = ProfessionalFeedback(
        issue_category="itc.eligibility",
        reviewer_role="advocate",
        summary="The reconciliation step should start from the ledger, not the return.",
        consent_to_store=True,
        contains_client_data=False,
    )
    assert validate_feedback(valid) == valid
    for bad in (
        ProfessionalFeedback("itc.eligibility", "intern", valid.summary, True, False),
        ProfessionalFeedback("itc.eligibility", "advocate", valid.summary, False, False),
        ProfessionalFeedback("itc.eligibility", "advocate", valid.summary, True, True),
        ProfessionalFeedback("itc.eligibility", "advocate", "too short", True, False),
    ):
        with pytest.raises(PracticeError):
            validate_feedback(bad)


def test_fine_tuning_gate_stays_closed_without_reviewed_data() -> None:
    gate = fine_tuning_gate(load_catalog(CATALOG), feedback_entries=3, benchmark_recall_at_10=0.94)
    assert gate.ready is False
    assert gate.reviewed_examples == 0
    assert any("approved practice items" in reason for reason in gate.reasons)
    assert any("feedback entries" in reason for reason in gate.reasons)
    assert not any("recall@10" in reason for reason in gate.reasons)
