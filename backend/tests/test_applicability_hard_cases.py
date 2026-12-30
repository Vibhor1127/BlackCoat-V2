"""Harder synthetic applicability cases from data/evaluation/hard_applicability_cases.json."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from blackcoat.applicability import (
    ApplicabilityContext,
    AuthorityMetadata,
    assess_candidate,
    material_fact_signature,
    metadata_from_hit,
    rank_candidates,
)
from blackcoat.retrieval import PassageHit

CASES = Path(__file__).resolve().parents[2] / "data/evaluation/hard_applicability_cases.json"


def load_cases() -> list[dict[str, object]]:
    import json

    return json.loads(CASES.read_text(encoding="utf-8"))["cases"]


def build_hit(case_id: str, data: dict[str, object]) -> PassageHit:
    return PassageHit(
        passage_id=f"{case_id}-p",
        source_id=f"{case_id}-src",
        source_title="Synthetic Act",
        source_short_title="Synthetic Act 2017",
        source_type="statute",
        citation=str(data.get("citation", "Synthetic Act 2017 s. 16")),
        anchor=str(data.get("anchor", "s16")),
        kind=str(data.get("kind", "section")),
        section_number=str(data.get("section_number", "16")),
        schedule_label=None,
        page_number=1,
        paragraph_number=1,
        text=str(data["text"]),
        version_id="v1",
        version_label="Current",
        version_sha256="a" * 64,
        version_status=str(data.get("version_status", "current")),
        applicability_state=str(data.get("applicability_state", "current")),
        effective_from=None,
        effective_to=None,
        published_at=None,
        amended_at=None,
        retrieved_at=None,
        source_authenticated=True,
        professional_review_state="approved",
        passage_review_state="accepted",
        professional_reviewed=True,
        source_url="https://example.invalid/synthetic",
        score=1.0,
        jurisdiction=str(data.get("jurisdiction", "Synthetic Union")),
        text_sha256="b" * 64,
    )


def build_metadata(hit: PassageHit, overrides: dict[str, object]) -> AuthorityMetadata:
    values: dict[str, object] = {}
    for key, value in overrides.items():
        if key in {"effective_from", "effective_to"} and value:
            values[key] = date.fromisoformat(str(value))
        elif key == "material_facts_text":
            values["material_facts"] = material_fact_signature(str(value))
        elif key == "exceptions":
            values[key] = tuple(str(item) for item in value)  # type: ignore[union-attr]
        else:
            values[key] = value
    return replace(metadata_from_hit(hit), **values)


def build_context(data: dict[str, object]) -> ApplicabilityContext:
    values: dict[str, object] = {}
    for key, value in data.items():
        if key == "as_of" and value:
            values[key] = date.fromisoformat(str(value))
        elif key == "context_material_facts_text":
            values["material_facts"] = material_fact_signature(str(value))
        elif key == "known_instruments":
            values[key] = tuple(str(item) for item in value)  # type: ignore[union-attr]
        else:
            values[key] = value
    return ApplicabilityContext(**values)


@pytest.mark.parametrize("case", load_cases(), ids=lambda item: str(item["id"]))
def test_hard_applicability_case(case: dict[str, object]) -> None:
    hit = build_hit(str(case["id"]), case["passage"])  # type: ignore[arg-type]
    metadata = build_metadata(hit, case.get("metadata", {}))  # type: ignore[arg-type]
    context = build_context(case.get("context", {}))  # type: ignore[arg-type]
    decision = assess_candidate(str(case["question"]), hit, metadata=metadata, context=context)
    assert decision.label == case["expected_label"]
    assert decision.eligible is case["expected_eligible"]
    assert decision.adverse is case["expected_adverse"]
    if "expected_inapplicable" in case:
        assert decision.inapplicable is case["expected_inapplicable"]
    if "expected_review_pending" in case:
        assert decision.review_pending is case["expected_review_pending"]
    assert decision.reasons


def test_adverse_authority_stays_visible_and_ranks_before_hard_ineligible() -> None:
    cases = {str(item["id"]): item for item in load_cases()}
    adverse_case = cases["adverse_authority_relevant"]
    superseded_case = cases["superseded_version"]
    adverse_hit = build_hit("adverse", adverse_case["passage"])  # type: ignore[arg-type]
    superseded_hit = build_hit("superseded", superseded_case["passage"])  # type: ignore[arg-type]
    metadata = {
        adverse_hit.passage_id: build_metadata(
            adverse_hit,
            adverse_case.get("metadata", {}),  # type: ignore[arg-type]
        ),
        superseded_hit.passage_id: replace(metadata_from_hit(superseded_hit), superseded=True),
    }
    ranked = rank_candidates(
        str(adverse_case["question"]),
        [superseded_hit, adverse_hit],
        context=ApplicabilityContext(position="supports_taxpayer"),
        metadata_by_passage_id=metadata,
    )
    assert {item.hit.passage_id for item in ranked} == {
        adverse_hit.passage_id,
        superseded_hit.passage_id,
    }
    assert ranked[0].hit.passage_id == adverse_hit.passage_id
    assert ranked[0].decision.adverse is True
    assert ranked[0].decision.eligible is True
    assert ranked[1].decision.eligible is False
