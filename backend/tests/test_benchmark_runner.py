"""Reproducible benchmark runner tests without fabricated comparative scores."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from blackcoat.benchmark_runner import (
    BenchmarkRunError,
    build_blinded_review_package,
    comparative_summary,
    corpus_fingerprint,
    run_benchmark,
)
from blackcoat.citations import citation_key
from blackcoat.competitive_eval import BenchmarkQuestion
from blackcoat.models import Base, LegalPassage, LegalSource, LegalSourceVersion
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


def _db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    source = LegalSource(
        source_key="in:test:benchmark",
        source_type="statute",
        title="Synthetic Benchmark Act, 2026",
        short_title="Synthetic Benchmark Act, 2026",
        issuing_authority="Test",
        jurisdiction="India (Central)",
        citation="Synthetic Benchmark Act, 2026",
        citation_key="",
        verification_state="source_authentic",
    )
    db.add(source)
    db.flush()
    source.citation_key = citation_key(source.citation)
    version = LegalSourceVersion(
        source_id=source.id,
        version_label="v1",
        sha256="a" * 64,
        source_url="https://example.test/source.pdf",
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
        version_status="current",
        verification_state="source_authentic",
        professional_review_state="pending",
    )
    db.add(version)
    db.flush()
    for index, (text, section) in enumerate(
        [
            ("A registered person may claim input tax credit when the invoice is held.", "16"),
            ("A credit note reduces the tax payable by the issuer.", "34"),
        ],
        start=1,
    ):
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=1,
                paragraph_number=index,
                anchor=f"section:{section}",
                citation=f"Synthetic Benchmark Act, 2026, s. {section}",
                text=text,
                char_count=len(text),
                text_sha256=__import__("hashlib").sha256(text.encode()).hexdigest(),
                source_verified=True,
                source_authenticated=True,
                kind="section",
                section_number=section,
                review_state="pending",
            )
        )
    db.commit()
    return db, version


def _questions() -> list[BenchmarkQuestion]:
    return [
        BenchmarkQuestion(
            question_id="dev-1",
            category="itc",
            difficulty="easy",
            split="dev",
            family="family-1",
            question="claim input tax credit when the invoice is held",
        ),
        BenchmarkQuestion(
            question_id="dev-2",
            category="credit_note",
            difficulty="easy",
            split="dev",
            family="family-2",
            question="credit note reduces the tax payable by the issuer",
        ),
    ]


def test_runner_executes_supported_systems_and_records_reproducible_config() -> None:
    db, _version = _db()
    first = run_benchmark(db, _questions(), dataset_version="test-v1")
    second = run_benchmark(db, _questions(), dataset_version="test-v1")
    assert first["summary"]["lexical_retrieval"]["completed"] == 2
    assert first["summary"]["applicability_ranked_retrieval"]["completed"] == 2
    assert first["summary"]["verifier_guided_legal_answers"]["completed"] == 2
    assert first["summary"]["semantic_retrieval"]["completed"] == 0
    assert first["summary"]["hybrid_rag"]["completed"] == 0
    assert first["summary"]["taxonation_ai_authorized_usage"]["completed"] == 0
    assert (
        first["summary"]["lexical_retrieval"]["legal_answer_correctness"]
        == "not_measured_no_professionally_reviewed_reference_answers"
    )
    assert first["corpus"]["passage_count"] == 2
    assert first["corpus"]["sha256"] == second["corpus"]["sha256"]
    first_by_key = {
        (run["system_id"], run["question_id"]): run["result_sha256"] for run in first["runs"]
    }
    second_by_key = {
        (run["system_id"], run["question_id"]): run["result_sha256"] for run in second["runs"]
    }
    for key, digest in first_by_key.items():
        assert digest == second_by_key[key]
    configs = {item["system_id"]: item for item in first["configurations"]}
    assert configs["lexical_retrieval"]["configuration"]["limit"] == 5
    assert configs["hybrid_rag"]["status"].startswith("unavailable")
    assert first["taxonation_arm"]["comparative_scores_generated"] is False
    assert "No Taxonation.ai response" in first["taxonation_arm"]["notice"]
    verifier_run = next(
        run
        for run in first["runs"]
        if run["system_id"] == "verifier_guided_legal_answers" and run["question_id"] == "dev-1"
    )
    assert verifier_run["citation_support_rate"] == 0.0  # pending review withholds approval
    assert verifier_run["withheld_claim_count"] == 1
    assert verifier_run["failure_category"] == "missing_professional_review"
    assert "stages" in verifier_run
    assert "retrieval" in verifier_run["stages"]
    assert "citation_verification" in verifier_run["stages"]
    applicability_summary = first["summary"]["applicability_ranked_retrieval"]
    assert 0.0 <= applicability_summary["misleading_authority_rate_mean"] <= 1.0
    assert applicability_summary["adverse_coverage_status"] == (
        "not_measured_no_professional_labels"
    )
    assert "stage_summary" in first
    assert "failure_categories" in first["summary"]["verifier_guided_legal_answers"]


def test_corpus_changes_alter_fingerprint_and_held_out_is_refused() -> None:
    db, version = _db()
    before = corpus_fingerprint(db)["sha256"]
    version.sha256 = "b" * 64
    db.commit()
    assert corpus_fingerprint(db)["sha256"] != before
    held_out = [
        BenchmarkQuestion(
            question_id="held-1",
            category="itc",
            difficulty="hard",
            split="held_out",
            family="held-family",
            question="held out synthetic question",
        )
    ]
    with pytest.raises(BenchmarkRunError, match="held-out"):
        run_benchmark(db, held_out, dataset_version="test-v1")
    allowed = run_benchmark(db, held_out, dataset_version="test-v1", allow_held_out=True)
    assert allowed["held_out_policy"]["allow_held_out"] is True


def test_taxonation_arm_requires_authorization_and_blinding_keeps_no_fake_scores() -> None:
    db, _version = _db()
    questions = _questions()
    run = run_benchmark(db, questions, dataset_version="test-v1")
    responses = {
        item.question_id: f"Synthetic external answer for {item.question_id}" for item in questions
    }
    with pytest.raises(BenchmarkRunError, match="authorized"):
        run_benchmark(db, questions, dataset_version="test-v1", taxonation_responses=responses)
    authorized = run_benchmark(
        db,
        questions,
        dataset_version="test-v1",
        taxonation_responses=responses,
        taxonation_authorization={"authorized": True, "basis": "owner approved normal usage"},
    )
    supplied = [
        item for item in authorized["runs"] if item["system_id"] == "taxonation_ai_authorized_usage"
    ]
    assert len(supplied) == 2
    assert all(
        item["status"] == "supplied_authorized_response_pending_blind_review" for item in supplied
    )
    assert authorized["summary"]["taxonation_ai_authorized_usage"][
        "legal_answer_correctness"
    ].startswith("not_measured")
    outputs = {
        "lexical_retrieval": {item.question_id: "Lexical answer" for item in questions},
        "taxonation_ai_authorized_usage": responses,
    }
    package = build_blinded_review_package(
        run,
        system_outputs=outputs,
        authorization={"authorized": True, "basis": "owner approved normal usage"},
    )
    assert package["status"] == "blinded_package_for_independent_manual_scoring"
    assert all("system_id" not in record for record in package["records"])
    assert len(package["sealed_mapping"]) == 4
    with pytest.raises(BenchmarkRunError, match="authorized"):
        build_blinded_review_package(run, system_outputs=outputs, authorization={})
    scores = [
        {
            "question_id": "dev-1",
            "system_id": "lexical_retrieval",
            "category": "itc",
            "difficulty": "easy",
            "reviewer_id": "r1",
            "blinded": True,
            "scores": {"legal_answer_correctness": 5},
        },
        {
            "question_id": "dev-1",
            "system_id": "taxonation_ai_authorized_usage",
            "category": "itc",
            "difficulty": "easy",
            "reviewer_id": "r1",
            "blinded": True,
            "scores": {"legal_answer_correctness": 4},
        },
    ]
    summary = comparative_summary(
        scores, system_a="lexical_retrieval", system_b="taxonation_ai_authorized_usage"
    )
    assert summary["comparison"]["interpretation"] == (
        "difference_estimate_only_not_a_superiority_claim"
    )
    unblinded = [{**scores[0], "blinded": False}]
    with pytest.raises(Exception, match="blinded"):
        comparative_summary(
            [*unblinded, scores[1]],
            system_a="lexical_retrieval",
            system_b="taxonation_ai_authorized_usage",
        )
