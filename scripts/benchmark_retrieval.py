"""Measure lexical legal retrieval against a curated fixture set.

Usage:
    BLACKCOAT_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/blackcoat_bench \
        python scripts/benchmark_retrieval.py --min-recall-at-10 0.7

The script is read-only. It fails when a fixture expectation does not exist in
the searchable corpus, or when recall at the gate is below the given floor.
"""

import argparse
import json
from pathlib import Path

from blackcoat.config import get_settings
from blackcoat.database import get_session_factory
from blackcoat.retrieval_eval import DEFAULT_K, evaluate, load_cases, missing_expectations

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "data" / "legal_sources" / "retrieval_benchmark.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", default=str(FIXTURES))
    parser.add_argument("--depth", type=int, default=10)
    parser.add_argument("--min-recall-at-10", type=float, default=None)
    parser.add_argument("--json-out", help="optional path for the machine-readable report")
    args = parser.parse_args()

    cases = load_cases(args.fixtures)
    with get_session_factory()() as db:
        missing = missing_expectations(db, cases)
        if missing:
            print("FAIL: fixture expectations not present in the searchable corpus:")
            for key in missing:
                print(f"  {key}")
            return 1
        report = evaluate(db, cases, depth=args.depth)
        payload = report.as_dict(DEFAULT_K)

    print(f"retriever: {payload['retriever']}")
    print(f"corpus: {payload['corpus_passages']} passages; queries: {payload['queries']}")
    for k in DEFAULT_K:
        print(
            f"  @{k:<2} recall={payload['recall'][f'@{k}']:.3f} "
            f"precision={payload['precision'][f'@{k}']:.3f} "
            f"ndcg={payload['ndcg'][f'@{k}']:.3f}"
        )
    print(f"  MRR={payload['mrr']:.3f}")
    print(
        f"  latency mean={payload['mean_latency_ms']:.2f} ms p95={payload['p95_latency_ms']:.2f} ms"
    )
    if payload["failed_queries"]:
        print("  missed at 10: " + "; ".join(payload["failed_queries"]))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"report written to {args.json_out}")

    if args.min_recall_at_10 is not None:
        recall = payload["recall"]["@10"]
        if recall < args.min_recall_at_10:
            print(f"FAIL: recall@10 {recall:.3f} is below the gate {args.min_recall_at_10:.3f}")
            return 1
        print(f"gate ok: recall@10 {recall:.3f} >= {args.min_recall_at_10:.3f}")
    print(f"database dialect: {get_settings().database_url.split(':', 1)[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
