"""Research pipeline readiness and synthetic smoke tests."""

from blackcoat.research_pipelines import (
    contrastive_retrieval_experiment,
    deterministic_ranking_experiment,
    legal_ner_experiment,
    load_curated_relevance_examples,
    passage_classifier_experiment,
    research_status,
    supervised_ltr_experiment,
    synthetic_pipeline_smoke,
    transfer_notice_classifier_experiment,
)


def test_curated_relevance_connects_to_ltr_without_becoming_professional_labels() -> None:
    examples, info = load_curated_relevance_examples()
    assert info["present"] is True
    assert info["records"] > 0
    assert info["label_status"] == "curated_statutory_relevance_not_professional_ltr_labels"
    assert all(
        item.review_status == "curated_statutory_retrieval_not_professional_ltr_label"
        for item in examples
    )
    status = deterministic_ranking_experiment()
    assert status.status == "functional_baseline_on_curated_dev_records_not_training"
    assert status.metrics is not None
    assert status.metrics["queries"] > 0
    assert "mrr" in status.metrics
    assert any("not a professionally reviewed LTR label" in item for item in status.blockers)


def test_all_real_training_runners_fail_closed_without_reviewed_data_or_owner() -> None:
    supervised = supervised_ltr_experiment(owner_approved=False)
    assert supervised.status == "blocked"
    assert any("owner approval" in item for item in supervised.blockers)
    assert supervised.metrics is not None and supervised.metrics["training_triggered"] is False
    for status in (
        contrastive_retrieval_experiment(),
        transfer_notice_classifier_experiment(),
        legal_ner_experiment(),
        passage_classifier_experiment(),
    ):
        assert status.status == "blocked"
        assert any("owner approval" in item for item in status.blockers)
        assert any("professionally reviewed dataset" in item for item in status.blockers)


def test_synthetic_smoke_is_explicitly_not_legal_performance() -> None:
    smoke = synthetic_pipeline_smoke()
    assert smoke["purpose"] == "pipeline_functional_smoke_only_not_legal_performance"
    assert smoke["real_training_triggered"] is False
    assert "not real legal data" in smoke["notice"]
    assert smoke["deterministic_ranking_smoke"]["queries"] == 2
    status = research_status()
    assert status["real_training_enabled"] is False
    names = {item["name"] for item in status["experiments"]}
    assert {
        "deterministic_ranking_baseline",
        "supervised_learning_to_rank",
        "contrastive_retrieval_with_hard_negatives",
        "transfer_learning_notice_classification",
        "legal_named_entity_recognition",
        "domain_specific_passage_classification",
    } == names
