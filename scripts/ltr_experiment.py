"""Report Learning-to-Rank readiness without training on unreviewed data.

Run from the repository root:
    PYTHONPATH=backend ./.venv/Scripts/python.exe scripts/ltr_experiment.py \
        --output data/evaluation/ltr_framework_status.json
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from blackcoat.ranking_research import (
    RankedJudgment,
    RankingExample,
    RankingFeatures,
    evaluate_ranking,
    training_blockers,
)


def load_dataset(path: Path) -> list[RankingExample]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("examples", payload) if isinstance(payload, dict) else payload
    examples: list[RankingExample] = []
    for item in records:
        features = item.get("features", {})
        examples.append(
            RankingExample(
                query_id=str(item["query_id"]),
                passage_id=str(item["passage_id"]),
                family=str(item["family"]),
                split=str(item["split"]),
                features=RankingFeatures(**features),
                relevance=int(item["relevance"]),
                review_status=str(item.get("review_status", "")),
                reviewer_id=item.get("reviewer_id"),
                adverse=bool(item.get("adverse", False)),
                misleading=bool(item.get("misleading", False)),
            )
        )
    return examples


def lightweight_smoke_ranking() -> dict[str, object]:
    """Synthetic smoke check of the deterministic baseline metric code only."""

    examples = [
        RankingExample(
            query_id="synthetic-smoke",
            passage_id="p1",
            family="synthetic-smoke",
            split="dev",
            features=RankingFeatures(lexical_overlap=1.0, verified_citation_support=1.0),
            relevance=2,
            review_status="synthetic_metric_smoke_not_professional_label",
            reviewer_id=None,
        )
    ]
    ranked = [
        RankedJudgment("synthetic-smoke", (examples[0].passage_id,), frozenset({"p1"}))
    ]
    metrics = evaluate_ranking(ranked, k=5)
    return {
        "purpose": "metric_code_smoke_only_not_a_research_result",
        "mrr": metrics.get("mrr", 0.0),
        "queries": len(examples),
        "real_judgments": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset", type=Path, default=Path("data/evaluation/ltr_judged_dataset.json")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("data/evaluation/ltr_framework_status.json")
    )
    args = parser.parse_args()
    examples = load_dataset(args.dataset)
    blockers = training_blockers(examples, owner_approved=False)
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "dataset_path": str(args.dataset),
        "dataset_present": args.dataset.exists(),
        "professionally_reviewed_pairs": len(examples) if examples else 0,
        "training_status": "blocked" if blockers else "ready_but_no_pipeline",
        "blockers": blockers,
        "deterministic_metric_smoke": lightweight_smoke_ranking(),
        "notice": "No supervised training was run. No fabricated professional labels were used.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
