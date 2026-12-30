"""Report research pipeline readiness and synthetic smoke checks.

Usage:
    PYTHONPATH=backend ./.venv/Scripts/python.exe scripts/research_pipeline_experiment.py \
        --output data/evaluation/research_pipeline_status.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from blackcoat.research_pipelines import research_status  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "evaluation" / "research_pipeline_status.json",
    )
    args = parser.parse_args()
    report = research_status()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "real_training_enabled": report["real_training_enabled"],
                "experiments": [
                    {"name": item["name"], "status": item["status"]}
                    for item in report["experiments"]
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
