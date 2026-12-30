"""Deterministic legal applicability labels, filtering and ranking."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from blackcoat.applicability import (
    ApplicabilityContext,
    AuthorityMetadata,
    assess_candidate,
    material_fact_signature,
    metadata_from_hit,
    rank_candidates,
)
from blackcoat.retrieval import PassageHit


def _hit(**overrides) -> PassageHit:
    base = PassageHit(
        passage_id="p1",
        source_id="s1",
        source_title="Synthetic Central Tax Code, 2026",
        source_short_title="Synthetic Central Tax Code",
        source_type="synthetic_evaluation",
        citation="Synthetic Central Tax Code, 2026, s. 22",
        anchor="section:22",
        kind="section",
        section_number="22",
        schedule_label=None,
        page_number=1,
        paragraph_number=1,
        text="Rectification is limited to a mistake apparent from the record.",
        version_id="v1",
        version_label="current",
        version_sha256="a" * 64,
        version_status="current",
        applicability_state="current",
        effective_from="2026-04-01",
        effective_to=None,
        published_at=None,
        amended_at=None,
        retrieved_at=None,
        source_authenticated=True,
        professional_review_state="pending",
        passage_review_state="pending",
        professional_reviewed=False,
        source_url="",
        score=5.0,
        jurisdiction="Synthetic Union",
    )
    return replace(base, **overrides)


def test_metadata_is_derived_from_governed_hit_fields() -> None:
    meta = metadata_from_hit(_hit())
    assert meta.instrument == "Synthetic Central Tax Code"
    assert meta.section == "22"
    assert meta.effective_from == date(2026, 4, 1)
    assert meta.superseded is False


def test_superseded_and_out_of_period_provisions_are_hard_ineligible() -> None:
    hit = _hit(
        passage_id="old",
        version_status="superseded",
        applicability_state="historical",
        effective_to="2026-04-01",
    )
    decision = assess_candidate("rectification mistake apparent from record", hit)
    assert decision.label == "superseded_or_out_of_period"
    assert decision.eligible is False
    assert decision.inapplicable is True

    upcoming = _hit(effective_from="2030-01-01")
    assert assess_candidate("rectification", upcoming).label == "superseded_or_out_of_period"


def test_jurisdiction_and_instrument_mismatch_are_labelled_not_silently_lost() -> None:
    state = _hit(
        passage_id="state",
        source_short_title="Synthetic State Tax Code",
        jurisdiction="Synthetic State",
        text="A tax invoice under this synthetic state code must state the invoice date.",
        citation="Synthetic State Tax Code, 2026, s. 10",
        section_number="10",
        anchor="section:10",
    )
    context = ApplicabilityContext(jurisdiction="Synthetic Union")
    decision = assess_candidate("tax invoice particulars", state, context=context)
    assert decision.label == "different_jurisdiction"
    assert decision.eligible is False

    central = _hit(passage_id="central")
    named = ApplicabilityContext(known_instruments=("Synthetic State Tax Code",))
    instrument = assess_candidate("state tax invoice particulars", central, context=named)
    assert instrument.label in {"different_instrument", "different_jurisdiction"}
    assert instrument.eligible is False


def test_explicit_section_reference_marks_other_sections_off_point() -> None:
    hit = _hit()
    decision = assess_candidate("rectification under section 22", hit)
    assert decision.eligible is True
    assert decision.label == "professional_review_pending"
    other = assess_candidate("appeal under section 23", hit)
    assert other.label == "off_point_provision"
    assert other.eligible is False


def test_authentic_but_arguably_inapplicable_and_adverse_authorities_stay_visible() -> None:
    appeal = _hit(
        passage_id="appeal",
        anchor="section:23",
        section_number="23",
        citation="Synthetic Central Tax Code, 2026, s. 23",
        text="An appeal must be filed within sixty days of service of the order.",
    )
    ranked = rank_candidates(
        "rectification mistake apparent from record",
        [appeal, _hit()],
    )
    top = ranked[0]
    assert top.hit.passage_id == "p1"
    appeal_row = next(item for item in ranked if item.hit.passage_id == "appeal")
    assert appeal_row.decision.label == "arguably_inapplicable"
    assert appeal_row.decision.eligible is True
    assert len(ranked) == 2  # nothing is suppressed

    adverse = _hit(passage_id="adverse")
    adverse_meta = AuthorityMetadata(
        instrument="Synthetic Central Tax Code",
        section="22",
        professional_review_state="approved",
        passage_review_state="accepted",
        authority_role="adverse",
    )
    decision = assess_candidate(
        "rectification mistake apparent from record",
        adverse,
        metadata=adverse_meta,
        context=ApplicabilityContext(position="supports_taxpayer"),
    )
    assert decision.label == "adverse_authority"
    assert decision.adverse is True
    assert decision.eligible is True


def test_material_facts_and_provisos_are_soft_labels() -> None:
    meta = AuthorityMetadata(
        instrument="Synthetic Central Tax Code",
        section="22",
        professional_review_state="approved",
        passage_review_state="accepted",
        material_facts=material_fact_signature("offshore service export refund"),
        kind="proviso",
    )
    hit = _hit()
    decision = assess_candidate(
        "rectification mistake apparent from record",
        hit,
        metadata=meta,
        context=ApplicabilityContext(
            material_facts=material_fact_signature("domestic invoice credit")
        ),
    )
    assert decision.eligible is True
    assert decision.label == "arguably_inapplicable"
    assert any("material facts overlap" in reason for reason in decision.reasons)


def test_question_concept_without_any_match_is_arguably_inapplicable() -> None:
    unrelated = _hit(
        passage_id="other",
        text="A return mismatch notice must identify the reported information.",
        anchor="section:20",
        section_number="20",
    )
    decision = assess_candidate("rectification mistake apparent from record", unrelated)
    assert decision.label == "arguably_inapplicable"
    assert decision.inapplicable is True
    assert decision.eligible is True


def test_unreviewed_authority_is_labelled_review_pending() -> None:
    decision = assess_candidate("rectification mistake apparent from record", _hit())
    assert decision.label == "professional_review_pending"
    assert decision.review_pending is True
    assert decision.eligible is True


def test_hard_ineligible_candidates_sort_after_eligible_ones() -> None:
    old = _hit(passage_id="old", version_status="superseded", applicability_state="historical")
    ranked = rank_candidates("rectification mistake apparent from record", [old, _hit()])
    assert ranked[0].hit.passage_id == "p1"
    assert ranked[-1].hit.passage_id == "old"
    assert ranked[-1].decision.eligible is False
