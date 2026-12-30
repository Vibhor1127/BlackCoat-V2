"""Tests for the learning-to-rank research framework and training gates."""

from blackcoat.ranking_research import (
    RankedJudgment,
    RankingExample,
    RankingFeatures,
    TrainingBlockedError,
    deterministic_score,
    evaluate_ranking,
    extract_features,
    rank_examples,
    train_supervised_ranker,
    training_blockers,
    validate_judged_dataset,
)


def example(**overrides: object) -> RankingExample:
    base = {
        "query_id": "q1",
        "passage_id": "p1",
        "family": "case-family-1",
        "split": "dev",
        "features": RankingFeatures(
            lexical_overlap=1.0,
            embedding_similarity=0.8,
            exact_section_match=1.0,
            temporal_compatible=1.0,
            jurisdiction_match=1.0,
            proceeding_match=1.0,
            material_fact_similarity=0.9,
            verified_citation_support=1.0,
            authority_hierarchy=0.8,
        ),
        "relevance": 3,
        "review_status": "professionally_reviewed",
        "reviewer_id": "advocate-1",
        "adverse": False,
        "misleading": False,
    }
    base.update(overrides)
    return RankingExample(**base)


def test_feature_extraction_is_deterministic() -> None:
    features = extract_features(
        "input tax credit refund invoice",
        "Input tax credit requires a tax invoice and payment.",
        exact_section_match=1.0,
    )
    assert features.lexical_overlap == 0.8
    assert features.exact_section_match == 1.0
    assert features.temporal_compatible == 0.0
    assert extract_features("input tax credit", "input tax credit") == extract_features(
        "input tax credit", "input tax credit"
    )


def test_training_is_blocked_until_reviewed_held_out_data_and_owner_approval_exist() -> None:
    small = [example()]
    blockers = training_blockers(small)
    assert any("owner approval" in blocker for blocker in blockers)
    assert any("held-out" in blocker for blocker in blockers)
    assert any("at least 50" in blocker for blocker in blockers)

    unreviewed = [example(review_status="model_generated", reviewer_id=None)]
    assert any(
        "not professionally reviewed" in item for item in validate_judged_dataset(unreviewed)
    )

    held_out = example(
        query_id="q2",
        passage_id="p2",
        family="case-family-2",
        split="held_out",
    )
    ready = training_blockers([example(), held_out], owner_approved=True, min_reviewed_pairs=2)
    assert ready == []
    try:
        train_supervised_ranker([example(), held_out], owner_approved=True)
    except TrainingBlockedError as exc:
        assert "at least 50" in str(exc) or "pipeline" in str(exc)
    else:
        raise AssertionError("training ran without an approved pipeline")


def test_family_leakage_and_invalid_labels_are_rejected() -> None:
    leaked = [example(), example(passage_id="p2", split="held_out")]
    assert any("leaks across splits" in error for error in validate_judged_dataset(leaked))
    bad_label = [example(relevance=7)]
    assert any("relevance" in error for error in validate_judged_dataset(bad_label))


def test_ranking_keeps_adverse_authorities_visible() -> None:
    good = example()
    adverse = example(
        passage_id="p-adverse",
        adverse=True,
        features=RankingFeatures(
            lexical_overlap=0.4,
            temporal_compatible=0.0,
            jurisdiction_match=0.0,
            proceeding_match=0.0,
            verified_citation_support=1.0,
            authority_hierarchy=0.8,
        ),
    )
    misleading = example(passage_id="p-misleading", misleading=True, relevance=0)
    ranked = rank_examples([good, adverse, misleading])
    assert ranked[0].passage_id == "p1"
    assert {item.passage_id for item in ranked} == {"p1", "p-adverse", "p-misleading"}
    assert deterministic_score(adverse) > deterministic_score(
        example(
            passage_id="p-irrelevant",
            features=RankingFeatures(
                lexical_overlap=0.4,
                verified_citation_support=1.0,
            ),
        )
    )


def test_ranking_metrics_include_misleading_and_adverse_false_rejection() -> None:
    judgments = [
        RankedJudgment("q1", ("p1", "p2"), frozenset({"p1"})),
        RankedJudgment(
            "q2",
            ("p2", "p1"),
            frozenset({"p1"}),
            misleading_ids=frozenset({"p2"}),
            adverse_ids=frozenset({"p3"}),
        ),
    ]
    metrics = evaluate_ranking(judgments, k=2)
    assert metrics["mrr"] == 0.75
    assert metrics["recall_at_k"] == 1.0
    assert metrics["misleading_authority_rate"] == 1.0
    assert metrics["adverse_false_rejection_rate"] == 1.0
    assert metrics["queries"] == 2.0
