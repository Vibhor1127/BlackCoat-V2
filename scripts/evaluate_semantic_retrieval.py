"""Evaluate lexical, semantic and hybrid retrieval on the synthetic corpus.

Usage:
    BLACKCOAT_EVAL_POSTGRES_URL=postgresql+psycopg://postgres@127.0.0.1:55433/blackcoat_eval \
        ./.venv/Scripts/python.exe scripts/evaluate_semantic_retrieval.py --confirm-live

The corpus is synthetic and has no legal authority. Embeddings are generated
through the guarded NIM provider with public/synthetic trial policy. The script
stores native 2048-dimension vectors in the versioned table and records Recall,
MRR, nDCG, judged precision, misleading-authority hits, abstention and latency.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from blackcoat.config import Settings  # noqa: E402
from blackcoat.embeddings import REGISTRY as EMBEDDING_REGISTRY  # noqa: E402
from blackcoat.embeddings import build_embedding_text  # noqa: E402
from blackcoat.guard import DataCategory  # noqa: E402
from blackcoat.hybrid_retrieval import hybrid_search, semantic_passages  # noqa: E402
from blackcoat.models import (  # noqa: E402
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
)
from blackcoat.nim import NvidiaNimProvider  # noqa: E402
from blackcoat.retrieval import SearchFilters, search_passages  # noqa: E402
from blackcoat.retrieval_eval import BenchmarkCase, evaluate, load_cases  # noqa: E402
from blackcoat.vector_store import save_embedding, vector_storage_available  # noqa: E402
from pydantic import SecretStr  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

FIXTURE = ROOT / "data" / "evaluation" / "semantic_retrieval_benchmark_v2.json"
OUTPUT = ROOT / "data" / "evaluation" / "semantic_retrieval_report_v2.json"


def _dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _seed(db, fixture: dict) -> list[LegalPassage]:
    passage_rows: list[LegalPassage] = []
    now = datetime.now(UTC)
    for source_spec in fixture["sources"]:
        existing = db.query(LegalSource).filter(LegalSource.source_key == source_spec["key"]).one_or_none()
        if existing is not None:
            db.query(LegalSource).filter(LegalSource.id == existing.id).delete()
            db.flush()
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
                passage_hash = hashlib.sha256(passage_spec["text"].encode()).hexdigest()
                passage = LegalPassage(
                    id=passage_spec["id"],
                    source_version_id=version.id,
                    page_number=1,
                    paragraph_number=position,
                    anchor=passage_spec["anchor"],
                    citation=passage_spec["citation"],
                    text=passage_spec["text"],
                    char_count=len(passage_spec["text"]),
                    text_sha256=passage_hash,
                    source_verified=True,
                    source_authenticated=True,
                    extraction_state="synthetic_fixture",
                    kind="section",
                    section_number=passage_spec["anchor"].split(":")[-1],
                    review_state="pending",
                    professional_reviewed=False,
                    created_at=now,
                )
                db.add(passage)
                passage_rows.append(passage)
    db.commit()
    return passage_rows


def _seed_embeddings(provider, db, passages: list[LegalPassage]) -> tuple[int, int, dict]:
    tokens = {"prompt_tokens": 0, "total_tokens": 0}
    requests = 0
    model = EMBEDDING_REGISTRY["nvidia/nemotron-3.5-embed-1b"]
    for passage in passages:
        text_to_embed = build_embedding_text(passage.citation, passage.text)
        result = provider.embed(
            text_to_embed,
            input_type="passage",
            data_category=DataCategory.SYNTHETIC,
            matter_id="synthetic-retrieval-eval",
        )
        requests += 1
        tokens["prompt_tokens"] += result.prompt_tokens
        tokens["total_tokens"] += result.total_tokens
        if result.dimensions != 2048:
            raise RuntimeError(f"expected 2048 dimensions, received {result.dimensions}")
        save_embedding(
            db,
            passage_id=passage.id,
            model_key=model.key,
            text_sha256=passage.text_sha256,
            vector=result.vector,
        )
    db.commit()
    return requests, sum(tokens.values()) // 2 or tokens["total_tokens"], tokens


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument(
        "--database-url", default=os.environ.get("BLACKCOAT_EVAL_POSTGRES_URL", "")
    )
    parser.add_argument("--semantic-threshold", type=float, default=0.25)
    parser.add_argument("--output", default=str(OUTPUT))
    args = parser.parse_args()
    if not args.confirm_live:
        print("Dry run. Pass --confirm-live to embed the synthetic corpus and evaluate.")
        return 0
    if not args.database_url:
        print("BLACKCOAT_EVAL_POSTGRES_URL or --database-url is required")
        return 2
    if not any(token in args.database_url.lower() for token in ("test", "eval")):
        print("Refusing to use a database whose name does not contain test or eval")
        return 2
    settings = Settings()
    key = (
        settings.nim_api_key.get_secret_value()
        if settings.nim_api_key is not None
        else os.environ.get("NVIDIA_API_KEY", "")
    )
    if not key:
        print("No server-side key is available.")
        return 1
    settings = Settings(
        nim_api_key=SecretStr(key),
        nim_trial_mode=True,
        environment="development",
    )
    provider = NvidiaNimProvider(settings)
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases: list[BenchmarkCase] = load_cases(FIXTURE)

    engine = create_engine(args.database_url)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    Session = sessionmaker(bind=engine)
    with Session() as db:
        if not vector_storage_available(db):
            print("Vector storage v2 is unavailable in this database")
            return 1
        passages = _seed(db, fixture)
        requests, _total, passage_tokens = _seed_embeddings(provider, db, passages)
        model = EMBEDDING_REGISTRY["nvidia/nemotron-3.5-embed-1b"]
        query_vectors: dict[str, tuple[float, ...]] = {}
        query_tokens: dict[str, int] = {}
        query_latency: list[float] = []
        for case in cases:
            started = time.perf_counter()
            result = provider.embed(
                case.query,
                input_type="query",
                data_category=DataCategory.SYNTHETIC,
                matter_id="synthetic-retrieval-eval",
            )
            query_latency.append(round((time.perf_counter() - started) * 1000, 1))
            requests += 1
            query_vectors[case.query] = result.vector
            query_tokens[case.query] = result.prompt_tokens

        def lexical_retriever(db_session, query: str, depth: int):
            return search_passages(db_session, query, depth, filters=SearchFilters(limit=depth))

        def semantic_retriever(db_session, query: str, depth: int):
            return semantic_passages(
                db_session,
                model=model,
                query_vector=query_vectors[query],
                limit=depth,
                filters=SearchFilters(limit=depth),
            )

        def hybrid_retriever(db_session, query: str, depth: int):
            return hybrid_search(
                db_session,
                query=query,
                query_vector=query_vectors[query],
                model=model,
                limit=depth,
            ).hits

        lexical = evaluate(db, cases, lexical_retriever, depth=10, name="lexical_fts")
        semantic = evaluate(db, cases, semantic_retriever, depth=10, name="semantic_embed_1b")
        hybrid = evaluate(db, cases, hybrid_retriever, depth=10, name="hybrid_rrf_lexical_semantic")
        split_cases = {
            name: [case for case in cases if case.split == name]
            for name in sorted({case.split for case in cases})
        }
        split_metrics: dict[str, object] = {}
        for split_name, split_items in split_cases.items():
            split_metrics[split_name] = {
                "queries": len(split_items),
                "diagnostic_only": split_name != "dev",
                "lexical": evaluate(
                    db, split_items, lexical_retriever, depth=10, name="lexical_fts"
                ).as_dict(),
                "semantic": evaluate(
                    db, split_items, semantic_retriever, depth=10, name="semantic_embed_1b"
                ).as_dict(),
                "hybrid": evaluate(
                    db, split_items, hybrid_retriever, depth=10, name="hybrid_rrf_lexical_semantic"
                ).as_dict(),
            }
        misleading_details: list[dict[str, object]] = []
        for split_name, split_items in split_cases.items():
            for retriever_name, report_obj in (
                ("lexical", evaluate(db, split_items, lexical_retriever, depth=10, name="lexical_fts")),
                ("semantic", evaluate(db, split_items, semantic_retriever, depth=10, name="semantic_embed_1b")),
                ("hybrid", evaluate(db, split_items, hybrid_retriever, depth=10, name="hybrid_rrf_lexical_semantic")),
            ):
                for result in report_obj.results:
                    if result.misleading_hits(10):
                        misleading_details.append(
                            {
                                "split": split_name,
                                "retriever": retriever_name,
                                "query": result.query,
                                "misleading_hits_at_10": result.misleading_hits(10),
                            }
                        )

        # Abstention and threshold calibration: report best semantic similarity per case.
        similarities: dict[str, float] = {}
        for case in cases:
            hits = semantic_retriever(db, case.query, 10)
            similarities[case.query] = round(max((hit.score for hit in hits), default=0.0), 4)
        def _threshold_summary(threshold: float) -> dict:
            return {
                "threshold": threshold,
                "abstained_unanswerable": [
                    case.query
                    for case in cases
                    if case.unanswerable and similarities[case.query] < threshold
                ],
                "false_abstentions": [
                    case.query
                    for case in cases
                    if not case.unanswerable and similarities[case.query] < threshold
                ],
            }

        semantic_abstention = {
            "threshold": args.semantic_threshold,
            "cases": len(cases),
            "abstained_unanswerable": [
                case.query
                for case in cases
                if case.unanswerable and similarities[case.query] < args.semantic_threshold
            ],
            "false_abstentions": [
                case.query
                for case in cases
                if not case.unanswerable and similarities[case.query] < args.semantic_threshold
            ],
            "best_similarity_by_query": similarities,
            "calibration": {
                str(value): _threshold_summary(value) for value in (0.25, 0.40)
            },
        }

        temporal = fixture["temporal_checks"]
        historical_version_checks = []
        for check in temporal.get("historical_version_checks", []):
            check_date = date.fromisoformat(check["historical_date"])
            hist_hits = search_passages(
                db,
                check["query"],
                10,
                filters=SearchFilters(
                    as_of=check_date,
                    jurisdiction=temporal["jurisdiction"],
                    limit=10,
                ),
            )
            cur_hits = search_passages(
                db,
                check["query"],
                10,
                filters=SearchFilters(
                    as_of=date(2026, 12, 17),
                    jurisdiction=temporal["jurisdiction"],
                    limit=10,
                ),
            )
            historical_version_checks.append(
                {
                    "query": check["query"],
                    "historical_date": check["historical_date"],
                    "historical_hits": [hit.passage_id for hit in hist_hits],
                    "current_hits": [hit.passage_id for hit in cur_hits],
                    "historical_filter_passed": bool(hist_hits)
                    and hist_hits[0].passage_id == check["expected_passage_id"],
                    "current_filter_passed": bool(cur_hits)
                    and cur_hits[0].passage_id == check["current_expected_passage_id"],
                    "no_historical_marked_current": all(
                        hit.applicability_state == "historical" for hit in hist_hits
                    ),
                }
            )
        jurisdiction_hits = search_passages(
            db,
            "tax invoice particulars and taxable value",
            10,
            filters=SearchFilters(jurisdiction=temporal["jurisdiction"], limit=10),
        )
        historical_hits = search_passages(
            db,
            "tax invoice invoice date",
            10,
            filters=SearchFilters(
                as_of=date.fromisoformat(temporal["historical_date"]),
                jurisdiction=temporal["jurisdiction"],
                limit=10,
            ),
        )
        historical_semantic = semantic_passages(
            db,
            model=model,
            query_vector=query_vectors["tax invoice particulars and taxable value"],
            limit=10,
            filters=SearchFilters(
                as_of=date.fromisoformat(temporal["historical_date"]),
                jurisdiction=temporal["jurisdiction"],
                limit=10,
            ),
        )
        metadata_temporal = {
            "historical_version_checks": historical_version_checks,
            "jurisdiction_filter_excludes_other_jurisdiction": all(
                hit.jurisdiction == temporal["jurisdiction"] for hit in jurisdiction_hits
            ),
            "jurisdiction_hits": [hit.passage_id for hit in jurisdiction_hits],
            "historical_as_of_lexical": [hit.passage_id for hit in historical_hits],
            "historical_as_of_semantic": [hit.passage_id for hit in historical_semantic],
            "historical_expected_passage_id": temporal["historical_expected_passage_id"],
            "current_expected_passage_id": temporal["current_expected_passage_id"],
            "historical_filter_passed": bool(historical_hits)
            and historical_hits[0].passage_id == temporal["historical_expected_passage_id"],
            "no_historical_marked_current": all(
                hit.applicability_state == "historical" for hit in historical_hits
            ),
        }

    engine.dispose()
    report = {
        "status": "completed",
        "checked_at": datetime.now(UTC).isoformat(),
        "notice": fixture["notice"],
        "model": {
            "key": model.key,
            "revision": model.revision,
            "dimension": model.dimension,
            "fingerprint": model.fingerprint(),
        },
        "corpus": {"passages": len(passages), "queries": len(cases)},
        "usage": {
            "embedding_requests": requests,
            "passage_tokens": passage_tokens,
            "query_prompt_tokens": sum(query_tokens.values()),
            "mean_query_embedding_latency_ms": round(
                sum(query_latency) / len(query_latency), 1
            )
            if query_latency
            else 0.0,
        },
        "metrics": {
            "lexical": lexical.as_dict(),
            "semantic": semantic.as_dict(),
            "hybrid": hybrid.as_dict(),
        },
        "splits": split_metrics,
        "critical_failures": {
            "definition": (
                "Misleading-authority retrieval at depth 10 is a critical evaluation failure. "
                "Held-out scores are diagnostic and are not used to tune thresholds. "
                "Unsupported legal conclusions are measured separately by the grounded-answer "
                "proposition checks, not by this retrieval-only benchmark."
            ),
            "misleading_authority_cases": misleading_details,
            "heldout_misleading_authority_cases": [
                item for item in misleading_details if item["split"] == "heldout"
            ],
        },
        "semantic_abstention": semantic_abstention,
        "metadata_temporal": metadata_temporal,
        "decision": (
            "Keep lexical FTS as default unless hybrid shows a clear measured gain on "
            "reviewed cases. Hybrid remains selectable, not silently promoted."
        ),
    }
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": report["status"],
                "usage": report["usage"],
                "lexical_recall@10": report["metrics"]["lexical"]["recall"]["@10"],
                "semantic_recall@10": report["metrics"]["semantic"]["recall"]["@10"],
                "hybrid_recall@10": report["metrics"]["hybrid"]["recall"]["@10"],
                "lexical_mrr": report["metrics"]["lexical"]["mrr"],
                "semantic_mrr": report["metrics"]["semantic"]["mrr"],
                "hybrid_mrr": report["metrics"]["hybrid"]["mrr"],
                "metadata_temporal": metadata_temporal["historical_filter_passed"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
