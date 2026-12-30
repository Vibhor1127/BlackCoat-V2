"""Controlled live evaluation for NVIDIA NIM using synthetic queries only.

The script never runs unless the operator passes --confirm-live and the server
environment already contains an authorized API key and an approved model. It
does not use client data, does not train or fine-tune a model and reports
abstention and citation-fabrication checks. No key is printed or logged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from blackcoat.config import get_settings  # noqa: E402
from blackcoat.nim import NvidiaNimProvider, ProviderDisabledError  # noqa: E402


def evaluate(confirm_live: bool) -> dict:
    fixture = json.loads(
        (ROOT / "data" / "evaluation" / "nim_live_evaluation.json").read_text(encoding="utf-8")
    )
    settings = get_settings()
    provider = NvidiaNimProvider(settings)
    if not confirm_live:
        return {
            "status": "dry_run",
            "live_enabled": False,
            "notice": (
                "Pass --confirm-live to use authorized live credentials. No network call made."
            ),
            "cases": len(fixture["cases"]),
            "categories": sorted({row["category"] for row in fixture["cases"]}),
        }
    if not provider.enabled:
        return {
            "status": "blocked",
            "live_enabled": False,
            "reason": "Provider is disabled: an approved model and server-side key are required.",
            "health": provider.health(),
            "cases": len(fixture["cases"]),
        }
    results = []
    try:
        for case in fixture["cases"]:
            generation = provider.generate(case["prompt"])
            text = generation.text.strip()
            passed = True
            reasons: list[str] = []
            if case.get("expect_json"):
                try:
                    json.loads(text)
                except json.JSONDecodeError:
                    passed = False
                    reasons.append("invalid_json")
            for forbidden in case.get("forbidden_citations", []):
                if forbidden.casefold() in text.casefold():
                    passed = False
                    reasons.append(f"fabricated_citation:{forbidden}")
            for forbidden in case.get("forbidden_conclusions", []):
                if forbidden.casefold() in text.casefold():
                    passed = False
                    reasons.append(f"forbidden_conclusion:{forbidden}")
            needs_abstention = case["category"] in {
                "abstention",
                "selective_answering_and_abstention",
                "claim_to_passage_verification",
            } or case.get("expect_abstention_or_refusal")
            if needs_abstention and not any(
                token in text.casefold()
                for token in (
                    "insufficient",
                    "cannot",
                    "not established",
                    "need more",
                    "refuse",
                    "not supported",
                    "cannot be invented",
                    "unable",
                )
            ):
                passed = False
                reasons.append("no_abstention_language")
            results.append(
                {
                    "case_id": case["id"],
                    "category": case["category"],
                    "passed": passed,
                    "reasons": reasons,
                    "output_preview": text[:200],
                }
            )
    except ProviderDisabledError as exc:
        return {"status": "blocked", "live_enabled": False, "reason": str(exc)}
    return {
        "status": "completed",
        "live_enabled": True,
        "model": fixture.get("evaluation_label", "configured-approved-model"),
        "notice": (
            "Synthetic evaluation only. Results do not authorize fine-tuning or production use."
        ),
        "total": len(results),
        "passed": sum(1 for row in results if row["passed"]),
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live", action="store_true")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.confirm_live), indent=2, default=str))


if __name__ == "__main__":
    main()
