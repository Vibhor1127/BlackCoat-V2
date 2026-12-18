"""Offline comparison: lexical baseline versus deterministic applicability ranking.

Runs against the synthetic benchmark v2 on a throwaway SQLite database. It
makes no network calls and uses no paid provider. Held-out cases are reported
separately and are never used to tune rules in this script.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from blackcoat.applicability import (  # noqa: E402
    ApplicabilityContext,
    authority_assessment_summary,
    rank_candidates,
)
from blackcoat.models import Base, LegalPassage, LegalSource, LegalSourceVersion  # noqa: E402
from blackcoat.retrieval import SearchFilters, search_passages  # noqa: E402
from blackcoat.retrieval_eval import BenchmarkCase, evaluate, load_cases  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

FIXTURE = ROOT / "data" / "evaluation" / "semantic_retrieval_benchmark_v2.json"
OUTPUT = ROOT / "data" / "evaluation" / "applicability_ranking_report.json"
EXISTING = ROOT / "data" / "evaluation" / "semantic_retrieval_report_v2.json"
CANDIDATE_DEPTH = 25


def _dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def seed(db, fixture: dict) -> None:
    now = datetime.now(UTC)
    for source_spec in fixture["sources"]:
        source = LegalSource(
            id=f"eval-{hashlib.sha256(source_spec['key'].encode()).hexdigest()[:8]}",
            source_key=source_spec["key"],
            source_type=source_spec["source_type"],
            title=source_spec["title"],
            short_title=source_spec["short_title"],
            issuing_authority="Synthetic evaluation fixture",
            jurisdiction=source_spec["jurisdiction"],
            citation=source_spec["title"],
            citation_key=hashlib.sha256(source_spec["short_title"].encode()).hexdigest(),
            canonical_url="urn:blackcoat:synthetic:evaluation",
            license_status="synthetic",
            reuse_allowed=True,
            verification_state="source_authentic",
            created_at=now,
            updated_at=now,
        )
        db.add(source)
        db.flush()
        for version_spec in source_spec["versions"]:
            version = LegalSourceVersion(
                id=version_spec["id"],
                source_id=source.id,
                version_label=version_spec["label"],
                sha256=version_spec["sha256"],
                media_type="text/plain",
                byte_size=0,
                source_url="urn:blackcoat:synthetic:evaluation",
                retrieved_at=now,
                published_at=_dt(version_spec["effective_from"]),
                effective_from=_dt(version_spec["effective_from"]),
                effective_to=_dt(version_spec["effective_to"]),
                acquisition_method="synthetic_fixture",
                verification_state="source_authentic",
                professional_review_state="pending",
                version_status=version_spec["version_status"],
                created_at=now,
            )
            db.add(version)
            db.flush()
            for position, passage_spec in enumerate(version_spec["passages"], start=1):
                db.add(
                    LegalPassage(
                        id=passage_spec["id"],
                        source_version_id=version.id,
                        page_number=1,
                        paragraph_number=position,
                        anchor=passage_spec["anchor"],
                        citation=passage_spec["citation"],
                        text=passage_spec["text"],
                        char_count=len(passage_spec["text"]),
                        text_sha256=hashlib.sha256(passage_spec["text"].encode()).hexdigest(),
                        source_verified=True,
                        source_authenticated=True,
                        extraction_state="synthetic_fixture",
                        kind="section",
                        section_number=passage_spec["anchor"].split(":")[-1],
                        review_state="pending",
                        professional_reviewed=False,
                        created_at=now,
                    )
                )
    db.commit()


def context_for_query(query: str, instruments: tuple[str, ...]) -> ApplicabilityContext:
    normalized = query.casefold()
    jurisdiction = None
    if (
        "state input credit" in normalized
        or "state invoice" in normalized
        or "state tax" in normalized
    ):
        jurisdiction = "Synthetic State"
    elif "central" in normalized:
        jurisdiction = "Synthetic Union"
    return ApplicabilityContext(jurisdiction=jurisdiction, known_instruments=instruments)


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases: list[BenchmarkCase] = load_cases(FIXTURE)
    instruments = tuple(source["short_title"] for source in fixture["sources"])
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    label_counts: dict[str, int] = {}
    sample_labels: list[dict[str, object]] = []
    with Session() as db:
        seed(db, fixture)
        for case in cases:
            ranked = rank_candidates(
                case.query,
                search_passages(
                    db, case.query, CANDIDATE_DEPTH, filters=SearchFilters(limit=CANDIDATE_DEPTH)
                ),
                context=context_for_query(case.query, instruments),
            )
            summary = authority_assessment_summary(ranked)
            label_counts[case.split] = label_counts.get(case.split, 0) + len(ranked)
            if case.query in {
                "minor clerical mismatch in e-way bill during detention of goods",
                "tax invoice particulars and taxable value",
                "supplier amends invoice after recipient claimed input credit",
            }:
                sample_labels.append({"query": case.query, "split": case.split, **summary})

        def lexical_retriever(db_session, query: str, depth: int):
            return search_passages(db_session, query, depth, filters=SearchFilters(limit=depth))

        def ranked_retriever(db_session, query: str, depth: int):
            candidates = search_passages(
                db_session, query, CANDIDATE_DEPTH, filters=SearchFilters(limit=CANDIDATE_DEPTH)
            )
            ranked = rank_candidates(
                query, candidates, context=context_for_query(query, instruments)
            )
            # Deterministic eligibility filter: arguably inapplicable candidates
            # stay labelled and inspectable through rank_candidates, but are not
            # returned as legal support. Adverse authorities stay eligible.
            eligible = [item for item in ranked if not item.decision.inapplicable]
            return [item.hit for item in eligible[:depth]]

        splits = {
            name: [c for c in cases if c.split == name] for name in sorted({c.split for c in cases})
        }
        results: dict[str, object] = {}
        for split_name, split_cases in splits.items():
            lexical = evaluate(db, split_cases, lexical_retriever, depth=10, name="lexical_fts")
            ranked_report = evaluate(
                db, split_cases, ranked_retriever, depth=10, name="lexical_plus_applicability_rules"
            )
            results[split_name] = {
                "queries": len(split_cases),
                "lexical": lexical.as_dict(),
                "applicability_ranked": ranked_report.as_dict(),
            }
        lexical_all = evaluate(db, cases, lexical_retriever, depth=10, name="lexical_fts")
        ranked_all = evaluate(
            db, cases, ranked_retriever, depth=10, name="lexical_plus_applicability_rules"
        )
    engine.dispose()
    existing = None
    if EXISTING.exists():
        report = json.loads(EXISTING.read_text(encoding="utf-8"))
        existing = {
            name: {
                "recall@10": report["splits"]["heldout"][name]["recall"]["@10"],
                "misleading_hits_at_10": report["splits"]["heldout"][name]["misleading_hits_at_10"],
            }
            for name in ("lexical", "semantic", "hybrid")
        }
    payload = {
        "status": "completed",
        "checked_at": datetime.now(UTC).isoformat(),
        "notice": (
            "Synthetic evaluation only. Deterministic legal applicability rules, not trained "
            "classifiers. Held-out scores are diagnostic and were not used to tune rules. "
            "No network calls and no paid usage."
        ),
        "corpus": {"passages": 33, "queries": len(cases)},
        "rules": "backend/blackcoat/applicability.py",
        "overall": {
            "lexical": lexical_all.as_dict(),
            "applicability_ranked": ranked_all.as_dict(),
        },
        "splits": results,
        "existing_v2_heldout_baselines": existing,
        "label_samples": sample_labels,
        "decision": (
            "Adopt deterministic applicability labels for explanation and ranking experiments. "
            "Keep lexical FTS as default until reviewed legal metadata covers production sources. "
            "Genuine adverse authorities are labelled and kept; misleading/off-point candidates "
            "are demoted or labelled, not treated as legal support."
        ),
    }
    OUTPUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "heldout_lexical_recall@10": results["heldout"]["lexical"]["recall"]["@10"],
                "heldout_ranked_recall@10": results["heldout"]["applicability_ranked"]["recall"][
                    "@10"
                ],
                "heldout_lexical_misleading@10": results["heldout"]["lexical"][
                    "misleading_hits_at_10"
                ],
                "heldout_ranked_misleading@10": results["heldout"]["applicability_ranked"][
                    "misleading_hits_at_10"
                ],
                "dev_lexical_recall@10": results["dev"]["lexical"]["recall"]["@10"],
                "dev_ranked_recall@10": results["dev"]["applicability_ranked"]["recall"]["@10"],
                "dev_lexical_misleading@10": results["dev"]["lexical"]["misleading_hits_at_10"],
                "dev_ranked_misleading@10": results["dev"]["applicability_ranked"][
                    "misleading_hits_at_10"
                ],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
