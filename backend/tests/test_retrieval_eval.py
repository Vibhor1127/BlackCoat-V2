"""Retrieval benchmark metrics, fixture validation and abstention tests."""

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from blackcoat.models import Base, LegalPassage, LegalSource, LegalSourceVersion
from blackcoat.retrieval import SearchFilters, search_with_abstention
from blackcoat.retrieval_eval import (
    BenchmarkCase,
    BenchmarkError,
    BenchmarkReport,
    QueryResult,
    evaluate,
    load_cases,
    missing_expectations,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
FIXTURES = (
    Path(__file__).resolve().parents[2] / "data" / "legal_sources" / "retrieval_benchmark.json"
)


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


def _result(ranks: dict[str, int], expected: tuple[str, ...]) -> QueryResult:
    return QueryResult(
        query="q",
        first_ranks=ranks,
        expected=expected,
        latency_ms=5.0,
        retrieved=10,
    )


def test_metrics_follow_standard_definitions() -> None:
    result = _result({"a|section:1": 1, "a|section:2": 3}, ("a|section:1", "a|section:2"))
    assert result.recall(1) == 0.5
    assert result.recall(3) == 1.0
    assert result.precision(1) == 1.0
    assert result.precision(3) == pytest.approx(2 / 3)
    assert result.reciprocal_rank == 1.0
    assert result.ndcg(3) == pytest.approx(1.5 / (1 + 1 / 1.584962500721156))
    assert result.ndcg(1) == pytest.approx(1.0)

    missing = _result({}, ("a|section:1",))
    assert missing.recall(10) == 0.0
    assert missing.ndcg(10) == 0.0
    assert missing.reciprocal_rank == 0.0


def test_report_aggregates_and_reports_misses() -> None:
    report = BenchmarkReport(
        retriever_name="synthetic",
        corpus_passages=4,
        results=[
            _result({"a|section:1": 1}, ("a|section:1",)),
            _result({}, ("a|section:2",)),
        ],
    )
    assert report.recall_at(1) == 0.5
    assert report.mrr == 0.5
    assert report.failed_queries == ["q"]
    payload = report.as_dict((1, 3))
    assert payload["recall"]["@3"] == 0.5
    assert payload["precision"]["@1"] == 0.5


def test_fixture_file_loads_and_rejects_empty_expectations(tmp_path: Path) -> None:
    cases = load_cases(FIXTURES)
    assert len(cases) == 25
    assert all(case.expected for case in cases)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"cases": [{"query": "x", "expected": []}]}), encoding="utf-8")
    with pytest.raises(BenchmarkError):
        load_cases(bad)


def _seed(db: Session) -> None:
    source = LegalSource(
        source_key="in:parliament:test-act:2026",
        source_type="statute",
        title="Test Act, 2026",
        short_title="Test Act, 2026",
        issuing_authority="Test",
        jurisdiction="India",
        citation="Test Act, 2026",
        citation_key="test act 2026",
        canonical_url="https://example.test",
        verification_state="source_authentic",
    )
    db.add(source)
    db.flush()
    version = LegalSourceVersion(
        source_id=source.id,
        version_label="v1",
        sha256="c" * 64,
        source_url="https://example.test",
        version_status="current",
        verification_state="source_authentic",
        professional_review_state="pending",
    )
    db.add(version)
    db.flush()
    for number, text in (
        ("9", "There shall be levied a tax called the central goods and services tax."),
        ("10", "A registered person may pay tax under the composition levy scheme."),
        ("54", "Any person may claim refund of tax paid on zero rated supplies."),
    ):
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=1,
                paragraph_number=int(number),
                anchor=f"section:{number}",
                citation=f"Test Act, 2026, s. {number}",
                text=text,
                char_count=len(text),
                text_sha256="d" * 64,
                source_verified=True,
                source_authenticated=True,
                section_number=number,
                review_state="pending",
            )
        )
    db.commit()


def test_benchmark_runs_against_a_synthetic_corpus() -> None:
    with TestingSession() as db:
        _seed(db)
        cases = [
            BenchmarkCase("composition levy", ("Test Act, 2026|section:10",)),
            BenchmarkCase("refund of tax paid", ("Test Act, 2026|section:54",)),
        ]
        assert missing_expectations(db, cases) == []
        report = evaluate(db, cases)
        assert report.corpus_passages == 3
        assert report.recall_at(10) == 1.0
        assert report.mrr == 1.0
        assert (
            evaluate(db, [BenchmarkCase("levy", ("Test Act, 2026|section:99",))]).recall_at(10)
            == 0.0
        )


def test_missing_expectations_are_detected() -> None:
    with TestingSession() as db:
        _seed(db)
        cases = [BenchmarkCase("levy", ("Test Act, 2026|section:404",))]
        assert missing_expectations(db, cases) == ["Test Act, 2026|section:404"]


def test_sqlite_search_requires_every_word_not_the_literal_phrase() -> None:
    from blackcoat.retrieval import search_passages

    with TestingSession() as db:
        _seed(db)
        hits = search_passages(db, "levied tax called", 10)
        assert [hit.anchor for hit in hits][:1] == ["section:9"]
        assert hits[0].source_short_title == "Test Act, 2026"
        assert hits[0].score == 0.0


def test_abstention_is_explicit_and_separate_from_review() -> None:
    with TestingSession() as db:
        _seed(db)
        empty = search_with_abstention(db, "nothing relevant here", 10)
        assert empty.abstained is True
        assert empty.hits == []
        assert empty.reason == "no_matching_passage"

        found = search_with_abstention(db, "composition", 10, filters=SearchFilters(limit=10))
        assert found.abstained is False
        assert found.reason == "lexical_match"
        assert found.hits[0].anchor == "section:10"
        assert found.hits[0].professional_reviewed is False

        guarded = search_with_abstention(db, "composition", 10, min_score=0.5)
        assert guarded.abstained is True
        assert guarded.reason.startswith("best_score_below_threshold")
        assert guarded.hits == []
