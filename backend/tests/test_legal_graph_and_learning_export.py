"""Legal knowledge-graph traversal and gated learning-data export."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
import test_drafting_and_reports as base
from blackcoat.config import get_settings
from blackcoat.database import get_db
from blackcoat.learning_export import export_learning_records
from blackcoat.main import app
from blackcoat.models import Base, LearningExample, Matter


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(base.engine)
    Base.metadata.create_all(base.engine)
    app.dependency_overrides[get_db] = base.override_db
    app.dependency_overrides[get_settings] = lambda: base.SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def test_legal_graph_traverses_existing_relationships_and_reports_gaps() -> None:
    ids = base.seed()
    record = base.add_reviewed_record(ids)
    owner, headers = base.session("owner-draft@example.test")
    viewer, viewer_headers = base.session("viewer-draft@example.test")
    outsider, outsider_headers = base.session("outsider-draft@example.test")
    url = f"{base.BASE}/matters/{ids['matter']}/legal-graph"
    response = owner.get(url, headers=headers)
    assert response.status_code == 200, response.text
    graph = response.json()
    assert graph["engine"] == "postgres_relational_legal_graph_v1"
    kinds = {item["kind"] for item in graph["nodes"]}
    assert {
        "matter",
        "finding",
        "evidence",
        "document",
        "document_version",
        "authority_link",
        "legal_passage",
        "legal_source_version",
        "legal_source",
        "authority_assessment",
    }.issubset(kinds)
    relations = {edge["relation"] for edge in graph["edges"]}
    assert {
        "matter_has_finding",
        "evidence_supports_finding",
        "finding_relies_on_evidence",
        "evidence_from_version",
        "subject_cites_authority",
        "link_points_to_passage",
        "link_bound_to_version",
        "authority_has_assessment",
    }.issubset(relations)
    assert graph["counts"]["reviewed_findings"] >= 4
    assert graph["counts"]["adverse_authorities"] == 1
    assert graph["adverse_authorities"][0]["treatment_known"] is True
    gap_kinds = {gap["kind"] for gap in graph["gaps"]}
    assert "finding_without_evidence" in gap_kinds
    assert graph["excluded_authorities"] == []
    node_ids = {item["id"] for item in graph["nodes"]}
    assert f"finding:{record['issue']}" in node_ids
    assert f"authority_link:{record['adverse']}" in node_ids
    for edge in graph["edges"]:
        assert edge["source"] in node_ids
        assert edge["target"] in node_ids
    assert viewer.get(url, headers=viewer_headers).status_code == 200
    assert outsider.get(url, headers=outsider_headers).status_code == 404


def _add_example(
    ids: dict[str, str],
    *,
    example_id: str,
    eligible: bool = True,
    consent: bool = True,
    anonymized: bool = True,
    provenance: bool = True,
    decision: str = "corrected",
) -> None:
    with base.TestingSession() as db:
        db.add(
            LearningExample(
                matter_id=ids["matter"],
                regime="matter_active_learning",
                subject_type="active_learning_review",
                subject_reference=example_id,
                original_factual_interpretation="Draft claimed the invoice was missing.",
                original_ai_suggestion="Draft claimed the invoice was missing.",
                staff_correction="Staff said invoice absent.",
                advocate_correction="Advocate corrected: invoice, payment and receipt on record.",
                correction_reason="Reviewed evidence bundle page one.",
                missing_evidentiary_link="",
                correctness_kind=decision,
                learning_category="drafting_correction",
                anonymized=anonymized,
                training_eligible=eligible,
                data_authorization=consent,
                data_authorization_note=(
                    "provenance=synthetic:packet:1; eligible=true; blockers=none"
                    if provenance
                    else "none"
                ),
                created_by_id=ids["owner"],
                created_at=datetime.now(UTC),
            )
        )
        db.commit()


def test_learning_export_is_gated_and_prepares_three_views() -> None:
    ids = base.seed()
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        assert matter is not None
        matter.data_classification = "synthetic_evaluation"
        matter.data_classification_approved_by_id = ids["owner"]
        matter.data_classification_approved_at = datetime(2026, 12, 19, tzinfo=UTC)
        matter.data_classification_basis = "Synthetic evaluation export test."
        db.commit()
    _add_example(ids, example_id="draft_comment:eligible-1")
    _add_example(ids, example_id="draft_comment:no-consent", consent=False)
    _add_example(ids, example_id="draft_comment:not-eligible", eligible=False)
    owner, headers = base.session("owner-draft@example.test")
    url = f"{base.BASE}/matters/{ids['matter']}/learning/export"
    response = owner.get(url, headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["export_version"] == "learning_export_v1"
    assert data["gates"]["training_triggered"] is False
    assert data["counts"] == {"considered": 3, "exported": 1, "excluded": 2}
    views = data["views"]
    assert len(views["instruction_tuning"]) == 1
    row = views["instruction_tuning"][0]
    assert row["target_output"].startswith("Advocate corrected")
    assert row["authority_effect"] == "none"
    assert views["contrastive_retrieval"][0]["positive"].startswith("Advocate corrected")
    assert views["contrastive_retrieval"][0]["negative"] == "Staff said invoice absent."
    assert views["learning_to_rank"][0]["relevance"] == 1
    excluded = {item["example_id"]: item["reasons"] for item in data["excluded"]}
    assert "consent_missing" in excluded["draft_comment:no-consent"]
    assert "not_training_eligible" in excluded["draft_comment:not-eligible"]
    assert data["notice"].startswith("Prepared learning data only")


def test_confidential_matter_export_requires_override_and_approval() -> None:
    ids = base.seed()
    _add_example(ids, example_id="draft_comment:confidential-1")
    _add_example(ids, example_id="draft_comment:confidential-unanonymized", anonymized=False)
    owner, headers = base.session("owner-draft@example.test")
    url = f"{base.BASE}/matters/{ids['matter']}/learning/export"
    default = owner.get(url, headers=headers)
    assert default.status_code == 200
    assert default.json()["counts"]["exported"] == 0
    assert all(
        "confidential_matter_excluded_by_default" in item["reasons"]
        for item in default.json()["excluded"]
    )
    override = owner.get(f"{url}?allow_anonymized_confidential=true", headers=headers)
    assert override.status_code == 409
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        assert matter is not None
        matter.data_classification_approved_by_id = ids["owner"]
        matter.data_classification_approved_at = datetime(2026, 12, 19, tzinfo=UTC)
        matter.data_classification_basis = "Anonymized training-data approval for test."
        db.commit()
    approved = owner.get(f"{url}?allow_anonymized_confidential=true", headers=headers)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["gates"]["confidential_override_used"] is True
    assert body["counts"]["exported"] == 1
    assert body["excluded"][0]["example_id"] == "draft_comment:confidential-unanonymized"
    assert "anonymization_not_recorded" in body["excluded"][0]["reasons"]


def test_export_records_pure_function_excludes_missing_provenance() -> None:
    ids = base.seed()
    with base.TestingSession():
        row = LearningExample(
            matter_id=ids["matter"],
            subject_reference="x",
            correctness_kind="corrected",
            training_eligible=True,
            data_authorization=True,
            anonymized=True,
            data_authorization_note="none",
            created_by_id=ids["owner"],
        )
        result = export_learning_records([row], matter_classification="synthetic_evaluation")
    assert result["counts"]["exported"] == 0
    assert "provenance_missing" in result["excluded"][0]["reasons"]
    assert result["gates"]["training_triggered"] is False
    assert result["views"]["instruction_tuning"] == []
