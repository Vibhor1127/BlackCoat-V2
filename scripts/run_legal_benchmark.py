"""Run the reproducible benchmark on a governed database.

Usage:
    PYTHONPATH=backend ./.venv/Scripts/python.exe scripts/run_legal_benchmark.py \
        --database var/dev.db --output data/evaluation/legal_benchmark_report.json

Runs only local extractive/retrieval systems. No external inference, no paid
tokens and no Taxonation.ai access. Legal correctness remains unmeasured until
independently reviewed reference answers exist.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from blackcoat.benchmark_runner import run_benchmark  # noqa: E402
from blackcoat.competitive_eval import BenchmarkQuestion  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=ROOT / "var" / "dev.db")
    parser.add_argument(
        "--questions",
        type=Path,
        default=ROOT / "data" / "evaluation" / "competitive_benchmark_questions.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "evaluation" / "legal_benchmark_report.json",
    )
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    if not args.database.exists():
        raise SystemExit(f"database not found: {args.database}")
    payload = json.loads(args.questions.read_text(encoding="utf-8"))
    questions = [
        BenchmarkQuestion.from_dict(item)
        for item in payload.get("questions", [])
        if item.get("split") == "dev"
    ]
    engine = create_engine(f"sqlite:///{args.database}")
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        report = run_benchmark(
            db,
            questions,
            dataset_version=str(payload.get("version", "unversioned")),
            limit=args.limit,
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "dataset_version": report["dataset_version"],
                "corpus": report["corpus"],
                "summary": report["summary"],
                "notice": report["purpose"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
