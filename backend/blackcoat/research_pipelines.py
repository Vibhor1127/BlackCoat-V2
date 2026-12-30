"""Reproducible research experiment runners with fail-closed training gates.

Existing curated statutory relevance records are connected to the LTR dataset
validation framework, but they are not professional Learning-to-Rank labels.
Every real training runner stays blocked until sufficient professionally
reviewed records, leakage-free splits and explicit owner approval exist.
Synthetic smoke experiments test that the pipeline code runs; they are never
evidence of real legal performance.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any

from .ranking_research import (
    RankedJudgment,
    RankingExample,
    RankingFeatures,
    deterministic_score,
    evaluate_ranking,
    extract_features,
    rank_examples,
    training_blockers,
    validate_judged_dataset,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BENCHMARK = ROOT / "data" / "legal_sources" / "retrieval_benchmark.json"


class TrainingGateError(RuntimeError):
    """A real training experiment was requested without its prerequisites."""


@dataclass(frozen=True)
class ExperimentStatus:
    name: str
    status: str
    blockers: tuple[str, ...]
    notice: str
    metrics: dict[str, Any] | None = None


def _false_blockers(kind: str) -> tuple[str, ...]:
    return (
        "no professionally reviewed dataset for this task",
        "explicit owner approval is required before training",
        "final held-out split is required and must stay separate",
        f"{kind} pipeline stays disabled until reviewed data and owner authorization exist",
    )


def load_curated_relevance_examples(
    path: Path = DEFAULT_BENCHMARK,
) -> tuple[list[RankingExample], dict[str, Any]]:
    """Connect existing curated statutory judgments to the LTR record shape.

    These records are curated statutory retrieval relevance, not independent
    professional LTR labels, so they remain ineligible for supervised training.
    """

    if not path.exists():
        return [], {"present": False, "records": 0}
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases", [])
    examples: list[RankingExample] = []
    for index, case in enumerate(cases):
        query = str(case.get("query", ""))
        expected = [str(item) for item in case.get("expected", [])]
        misleading = {str(item) for item in case.get("misleading", [])}
        if case.get("unanswerable") or not expected:
            continue
        family = f"curated-family-{index}"
        for rank, key in enumerate(expected):
            features = extract_features(
                query,
                str(key).replace("|", " "),
                exact_section_match=1.0,
                verified_citation_support=1.0,
                temporal_compatible=1.0,
                jurisdiction_match=1.0,
            )
            examples.append(
                RankingExample(
                    query_id=f"curated-{index}",
                    passage_id=key,
                    family=family,
                    split="dev",
                    features=features,
                    relevance=3 if rank == 0 else 2,
                    review_status="curated_statutory_retrieval_not_professional_ltr_label",
                    reviewer_id=None,
                    misleading=key in misleading,
                )
            )
        for key in sorted(misleading):
            features = extract_features(query, key.replace("|", " "))
            examples.append(
                RankingExample(
                    query_id=f"curated-{index}",
                    passage_id=key,
                    family=family,
                    split="dev",
                    features=features,
                    relevance=0,
                    review_status="curated_statutory_retrieval_not_professional_ltr_label",
                    reviewer_id=None,
                    misleading=True,
                )
            )
    info = {
        "present": True,
        "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "records": len(examples),
        "benchmark_version": payload.get("version"),
        "label_status": "curated_statutory_relevance_not_professional_ltr_labels",
    }
    return examples, info


def deterministic_ranking_experiment(
    path: Path = DEFAULT_BENCHMARK,
) -> ExperimentStatus:
    examples, info = load_curated_relevance_examples(path)
    blockers: list[str] = []
    if not examples:
        blockers.append("no curated relevance records found")
    if examples and any(item.review_status != "professionally_reviewed" for item in examples):
        blockers.append("curated statutory relevance is not a professionally reviewed LTR label")
    grouped: dict[str, list[RankingExample]] = {}
    for item in examples:
        grouped.setdefault(item.query_id, []).append(item)
    judgments: list[RankedJudgment] = []
    for query_id, rows in grouped.items():
        ranked = rank_examples(rows)
        relevant = frozenset(item.passage_id for item in rows if item.relevance >= 2)
        misleading = frozenset(item.passage_id for item in rows if item.misleading)
        judgments.append(
            RankedJudgment(
                query_id=query_id,
                ranked_ids=tuple(item.passage_id for item in ranked),
                relevant_ids=relevant,
                misleading_ids=misleading,
            )
        )
    metrics = evaluate_ranking(judgments, k=5) if judgments else {}
    return ExperimentStatus(
        name="deterministic_ranking_baseline",
        status="functional_baseline_on_curated_dev_records_not_training",
        blockers=tuple(blockers),
        notice=(
            "Deterministic feature weights only. Curated statutory relevance is not a "
            "trained model result and is not evidence of legal correctness."
        ),
        metrics={**metrics, "dataset": info, "queries": len(judgments)},
    )


def supervised_ltr_experiment(
    path: Path = DEFAULT_BENCHMARK, *, owner_approved: bool = False
) -> ExperimentStatus:
    examples, info = load_curated_relevance_examples(path)
    blockers = list(training_blockers(examples, owner_approved=owner_approved))
    blockers.extend(validate_judged_dataset(examples, require_professional_review=True)[:1])
    return ExperimentStatus(
        name="supervised_learning_to_rank",
        status="blocked",
        blockers=tuple(dict.fromkeys(blockers)),
        notice="Supervised ranking training was not run. No unreviewed label was used.",
        metrics={"dataset": info, "examples": len(examples), "training_triggered": False},
    )


def _blocked_experiment(name: str, *, dataset_available: bool = False) -> ExperimentStatus:
    blockers = list(_false_blockers(name))
    if not dataset_available:
        blockers.insert(0, "authorized dataset not present in this repository")
    return ExperimentStatus(
        name=name,
        status="blocked",
        blockers=tuple(blockers),
        notice="Training was not run and no performance result was produced.",
        metrics={"training_triggered": False, "synthetic_smoke_available": True},
    )


def contrastive_retrieval_experiment() -> ExperimentStatus:
    return _blocked_experiment("contrastive_retrieval_with_hard_negatives")


def transfer_notice_classifier_experiment() -> ExperimentStatus:
    return _blocked_experiment("transfer_learning_notice_classification")


def legal_ner_experiment() -> ExperimentStatus:
    return _blocked_experiment("legal_named_entity_recognition")


def passage_classifier_experiment() -> ExperimentStatus:
    return _blocked_experiment("domain_specific_passage_classification")


def synthetic_pipeline_smoke() -> dict[str, Any]:
    """Deterministic smoke checks that pipeline mechanics run on synthetic data.

    These numbers only prove the code paths work. They are not legal
    performance, not calibrated probabilities and not a trained model result.
    """

    rows = [
        ("synthetic credit question", "synthetic passage about input credit", 3, 1.0),
        ("synthetic notice question", "synthetic passage about notice service", 2, 0.4),
        ("synthetic credit question", "synthetic passage about vehicle detention", 0, 0.1),
        ("synthetic notice question", "synthetic passage about refund", 0, 0.2),
    ]
    examples = [
        RankingExample(
            query_id=f"syn-{index // 2}",
            passage_id=f"syn-passage-{index}",
            family=f"syn-family-{index // 2}",
            split="dev",
            features=RankingFeatures(
                lexical_overlap=overlap,
                verified_citation_support=1.0 if relevance >= 2 else 0.0,
                temporal_compatible=1.0,
                jurisdiction_match=1.0,
            ),
            relevance=relevance,
            review_status="synthetic_pipeline_smoke_not_professional_label",
            reviewer_id=None,
            misleading=relevance == 0,
        )
        for index, (_query, _passage, relevance, overlap) in enumerate(rows)
    ]
    grouped: dict[str, list[RankingExample]] = {}
    for item in examples:
        grouped.setdefault(item.query_id, []).append(item)
    judgments = []
    for query_id, group in grouped.items():
        ordered = rank_examples(group)
        judgments.append(
            RankedJudgment(
                query_id=query_id,
                ranked_ids=tuple(item.passage_id for item in ordered),
                relevant_ids=frozenset(item.passage_id for item in group if item.relevance >= 2),
                misleading_ids=frozenset(item.passage_id for item in group if item.misleading),
            )
        )
    baseline = evaluate_ranking(judgments, k=5)

    weights = [0.0, 0.0, 0.0, 0.0]
    for _epoch in range(20):
        for item in examples:
            features = [
                item.features.lexical_overlap,
                item.features.verified_citation_support,
                item.features.temporal_compatible,
                item.features.jurisdiction_match,
            ]
            target = 1.0 if item.relevance >= 2 else 0.0
            prediction = sum(
                weight * value for weight, value in zip(weights, features, strict=True)
            )
            error = target - prediction
            weights = [
                weight + 0.05 * error * value
                for weight, value in zip(weights, features, strict=True)
            ]
    smoke_accuracy = mean(
        1.0
        if (
            sum(
                w * v
                for w, v in zip(
                    weights,
                    [
                        item.features.lexical_overlap,
                        item.features.verified_citation_support,
                        item.features.temporal_compatible,
                        item.features.jurisdiction_match,
                    ],
                    strict=True,
                )
            )
            >= 0.5
        )
        == (item.relevance >= 2)
        else 0.0
        for item in examples
    )
    classifier_scores = [deterministic_score(item) for item in examples]
    return {
        "purpose": "pipeline_functional_smoke_only_not_legal_performance",
        "notice": (
            "Synthetic examples test code paths only. They are not real legal data, "
            "not evidence of model quality and not a probability of case outcome."
        ),
        "deterministic_ranking_smoke": baseline,
        "linear_ranker_smoke_accuracy": round(smoke_accuracy, 6),
        "linear_ranker_smoke_weights": [round(weight, 6) for weight in weights],
        "passage_classifier_smoke_score_range": [
            round(min(classifier_scores), 6),
            round(max(classifier_scores), 6),
        ],
        "transfer_notice_classifier_smoke": {
            "labels": ["notice_intimation", "notice_demand", "order"],
            "result": "pipeline_mechanics_only_no_real_model_trained",
        },
        "legal_ner_smoke": {
            "entity_types": ["statute", "section", "date", "amount"],
            "result": "token_boundary_mechanics_only_no_real_model_trained",
        },
        "real_training_triggered": False,
    }


def research_status(path: Path = DEFAULT_BENCHMARK) -> dict[str, Any]:
    experiments = [
        deterministic_ranking_experiment(path),
        supervised_ltr_experiment(path),
        contrastive_retrieval_experiment(),
        transfer_notice_classifier_experiment(),
        legal_ner_experiment(),
        passage_classifier_experiment(),
    ]
    return {
        "generated_by": "research_pipelines_v1",
        "real_training_enabled": False,
        "experiments": [
            {
                "name": item.name,
                "status": item.status,
                "blockers": list(item.blockers),
                "notice": item.notice,
                "metrics": item.metrics,
            }
            for item in experiments
        ],
        "synthetic_pipeline_smoke": synthetic_pipeline_smoke(),
        "notice": (
            "No model was trained on unreviewed legal data. Synthetic smoke results "
            "are not legal performance evidence."
        ),
    }
