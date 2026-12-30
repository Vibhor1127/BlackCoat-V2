"""Objective retrieval evaluation over governed legal passages.

Lexical retrieval must be measured before any semantic layer is added. The
benchmark ranks passages and treats a hit as relevant when its source and
anchor match a curated expectation. Metrics are Recall@K, Precision@K, MRR,
nDCG@K and per-query latency.

Relevance is never inferred from the retrieval score. Precision@K is reported
twice: against K, and against the number of judged relevant passages. With one
label per query, Precision@10 cannot exceed 0.10, so the K-based value measures
the label set as much as the retriever.

A case may also name misleading authorities. Those keys are passages that look
relevant but do not answer the question. They are measured separately, so a
retriever is not rewarded for returning a plausible but wrong provision.
Unanswerable cases have no relevant passage in the corpus. They measure
abstention, not recall: the correct behaviour is to return no evidence.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean

from sqlalchemy.orm import Session

from .retrieval import PassageHit, SearchFilters, search_passages, search_with_abstention

Retriever = Callable[[Session, str, int], list[PassageHit]]
DEFAULT_K = (1, 3, 5, 10)


class BenchmarkError(ValueError):
    """The fixture set or the corpus cannot support a valid measurement."""


@dataclass(frozen=True)
class BenchmarkCase:
    query: str
    expected: tuple[str, ...]
    note: str = ""
    category: str = "statutory_lookup"
    misleading: tuple[str, ...] = ()
    unanswerable: bool = False
    split: str = "dev"

    @property
    def relevant_keys(self) -> set[str]:
        return set(self.expected)

    @property
    def misleading_keys(self) -> set[str]:
        return set(self.misleading)


@dataclass
class QueryResult:
    query: str
    first_ranks: dict[str, int]
    expected: tuple[str, ...]
    latency_ms: float
    retrieved: int
    misleading_ranks: dict[str, int] = field(default_factory=dict)
    category: str = "statutory_lookup"
    unanswerable: bool = False

    @property
    def best_rank(self) -> int | None:
        return min(self.first_ranks.values()) if self.first_ranks else None

    def recall(self, k: int) -> float:
        if not self.expected:
            return 0.0
        found = sum(1 for rank in self.first_ranks.values() if rank <= k)
        return found / len(self.expected)

    def precision(self, k: int) -> float:
        """Standard precision: relevant results divided by K."""
        return len([rank for rank in self.first_ranks.values() if rank <= k]) / k

    def judged_precision(self, k: int) -> float:
        """Precision against the judged set, so few labels cannot cap the score."""
        judged = min(len(self.expected), k)
        if judged == 0:
            return 0.0
        found = len([rank for rank in self.first_ranks.values() if rank <= k])
        return found / judged

    def misleading_hits(self, k: int) -> int:
        return len([rank for rank in self.misleading_ranks.values() if rank <= k])

    @property
    def reciprocal_rank(self) -> float:
        best = self.best_rank
        return 1.0 / best if best else 0.0

    def ndcg(self, k: int) -> float:
        dcg = sum(1.0 / math.log2(rank + 1) for rank in self.first_ranks.values() if rank <= k)
        ideal = min(len(self.expected), k)
        idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal + 1))
        return dcg / idcg if idcg else 0.0


@dataclass
class BenchmarkReport:
    retriever_name: str
    corpus_passages: int
    results: list[QueryResult] = field(default_factory=list)

    @property
    def answerable(self) -> list[QueryResult]:
        return [result for result in self.results if not result.unanswerable]

    def recall_at(self, k: int) -> float:
        rows = self.answerable
        return mean(result.recall(k) for result in rows) if rows else 0.0

    def precision_at(self, k: int) -> float:
        rows = self.answerable
        return mean(result.precision(k) for result in rows) if rows else 0.0

    def judged_precision_at(self, k: int) -> float:
        rows = self.answerable
        return mean(result.judged_precision(k) for result in rows) if rows else 0.0

    def misleading_hits_at(self, k: int = 10) -> int:
        return sum(result.misleading_hits(k) for result in self.results)

    @property
    def mrr(self) -> float:
        rows = self.answerable
        return mean(result.reciprocal_rank for result in rows) if rows else 0.0

    def ndcg_at(self, k: int) -> float:
        rows = self.answerable
        return mean(result.ndcg(k) for result in rows) if rows else 0.0

    @property
    def mean_latency_ms(self) -> float:
        return mean(result.latency_ms for result in self.results) if self.results else 0.0

    @property
    def p95_latency_ms(self) -> float:
        if not self.results:
            return 0.0
        ordered = sorted(result.latency_ms for result in self.results)
        index = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
        return ordered[index]

    @property
    def failed_queries(self) -> list[str]:
        """Answerable queries whose first relevant passage is outside the measured depth."""
        return [
            result.query
            for result in self.answerable
            if result.best_rank is None or result.best_rank > 10
        ]

    def category_recall(self, k: int = 10) -> dict[str, float]:
        groups: dict[str, list[float]] = {}
        for result in self.answerable:
            groups.setdefault(result.category, []).append(result.recall(k))
        return {name: round(mean(values), 4) for name, values in sorted(groups.items())}

    def as_dict(self, k_values: Sequence[int] = DEFAULT_K) -> dict[str, object]:
        return {
            "retriever": self.retriever_name,
            "corpus_passages": self.corpus_passages,
            "queries": len(self.results),
            "answerable_queries": len(self.answerable),
            "unanswerable_queries": len(self.results) - len(self.answerable),
            "mean_latency_ms": round(self.mean_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "mrr": round(self.mrr, 4),
            "recall": {f"@{k}": round(self.recall_at(k), 4) for k in k_values},
            "precision": {f"@{k}": round(self.precision_at(k), 4) for k in k_values},
            "judged_precision": {f"@{k}": round(self.judged_precision_at(k), 4) for k in k_values},
            "ndcg": {f"@{k}": round(self.ndcg_at(k), 4) for k in k_values},
            "recall_by_category": self.category_recall(),
            "misleading_hits_at_10": self.misleading_hits_at(10),
            "failed_queries": self.failed_queries,
        }


@dataclass
class AbstentionReport:
    """How often the retriever answers when no passage supports an answer."""

    cases: int
    abstained: int
    false_answers: list[str] = field(default_factory=list)
    false_abstentions: list[str] = field(default_factory=list)

    @property
    def abstention_rate(self) -> float:
        return self.abstained / self.cases if self.cases else 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            "cases": self.cases,
            "abstained": self.abstained,
            "abstention_rate": round(self.abstention_rate, 4),
            "false_answers": self.false_answers,
            "false_abstentions": self.false_abstentions,
        }


def relevance_key(hit: PassageHit) -> str:
    return f"{hit.source_short_title}|{hit.anchor}"


def load_cases(path: str | Path) -> list[BenchmarkCase]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    cases: list[BenchmarkCase] = []
    for item in payload["cases"]:
        expected = tuple(item["expected"])
        unanswerable = bool(item.get("unanswerable", False))
        if not expected and not unanswerable:
            raise BenchmarkError(f"case {item['query']!r} has no expected key")
        if unanswerable and expected:
            raise BenchmarkError(f"unanswerable case {item['query']!r} has expected keys")
        misleading = tuple(item.get("misleading", ()))
        if set(misleading) & set(expected):
            raise BenchmarkError(
                f"case {item['query']!r} lists a key as both relevant and misleading"
            )
        cases.append(
            BenchmarkCase(
                query=item["query"],
                expected=expected,
                note=item.get("note", ""),
                category=item.get("category", "statutory_lookup"),
                misleading=misleading,
                unanswerable=unanswerable,
                split=item.get("split", "dev"),
            )
        )
    if not cases:
        raise BenchmarkError("the fixture set is empty")
    return cases


def evaluate(
    db: Session,
    cases: Iterable[BenchmarkCase],
    retriever: Retriever | None = None,
    *,
    depth: int = 10,
    name: str = "lexical_fts",
) -> BenchmarkReport:
    """Rank each query and record the first rank of every judged key."""
    ranked = retriever or _lexical_retriever
    case_list = list(cases)
    report = BenchmarkReport(retriever_name=name, corpus_passages=_corpus_size(db))
    for case in case_list:
        started = time.perf_counter()
        hits = ranked(db, case.query, depth)
        elapsed = (time.perf_counter() - started) * 1000.0
        first_ranks: dict[str, int] = {}
        misleading_ranks: dict[str, int] = {}
        for position, hit in enumerate(hits, start=1):
            key = relevance_key(hit)
            if key in case.relevant_keys and key not in first_ranks:
                first_ranks[key] = position
            if key in case.misleading_keys and key not in misleading_ranks:
                misleading_ranks[key] = position
        report.results.append(
            QueryResult(
                query=case.query,
                first_ranks=first_ranks,
                expected=case.expected,
                latency_ms=elapsed,
                retrieved=len(hits),
                misleading_ranks=misleading_ranks,
                category=case.category,
                unanswerable=case.unanswerable,
            )
        )
    return report


def evaluate_abstention(
    db: Session,
    cases: Iterable[BenchmarkCase],
    *,
    min_score: float = 0.0,
) -> AbstentionReport:
    """Measure abstention on unanswerable cases and false abstention on answerable ones."""
    rows = list(cases)
    report = AbstentionReport(cases=len(rows), abstained=0)
    for case in rows:
        outcome = search_with_abstention(
            db,
            case.query,
            10,
            min_score=min_score,
            filters=SearchFilters(limit=10),
        )
        if outcome.abstained:
            report.abstained += 1
            if not case.unanswerable:
                report.false_abstentions.append(case.query)
        elif case.unanswerable:
            report.false_answers.append(case.query)
    return report


def _lexical_retriever(db: Session, query: str, depth: int) -> list[PassageHit]:
    return search_passages(db, query, depth, filters=SearchFilters(limit=depth))


def _corpus_size(db: Session) -> int:
    from sqlalchemy import func, select

    from .models import LegalPassage

    return int(db.scalar(select(func.count()).select_from(LegalPassage)) or 0)


def missing_expectations(db: Session, cases: Iterable[BenchmarkCase]) -> list[str]:
    """Return expected keys that no searchable passage can satisfy."""
    from sqlalchemy import select

    from .models import LegalPassage, LegalSource, LegalSourceVersion

    rows = db.execute(
        select(LegalSource.short_title, LegalPassage.anchor)
        .join(LegalSourceVersion, LegalPassage.source_version_id == LegalSourceVersion.id)
        .join(LegalSource, LegalSourceVersion.source_id == LegalSource.id)
        .where(
            LegalSourceVersion.version_status == "current",
            LegalPassage.review_state != "rejected",
        )
        .distinct()
    ).all()
    available = {f"{short_title}|{anchor}" for short_title, anchor in rows}
    keys = [key for case in cases for key in (*case.expected, *case.misleading)]
    return sorted({key for key in keys if key not in available})
