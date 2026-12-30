"""Semantic and hybrid retrieval over governed pgvector embeddings.

The lexical baseline stays the default. A hybrid result combines lexical FTS and
semantic pgvector rankings with reciprocal rank fusion. Metadata and temporal
filters are applied before a semantic result is accepted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from .embeddings import EmbeddingError, EmbeddingModel, require_model
from .retrieval import (
    PassageHit,
    RetrievalOutcome,
    SearchFilters,
    passages_by_ids,
    search_passages,
    search_with_abstention,
)
from .vector_store import nearest_passages, reciprocal_rank_fusion


@dataclass(frozen=True)
class HybridOutcome:
    hits: list[PassageHit]
    abstained: bool
    reason: str
    lexical_ids: tuple[str, ...]
    semantic_ids: tuple[str, ...]


def semantic_passages(
    db: Session,
    *,
    model: EmbeddingModel,
    query_vector: Sequence[float],
    limit: int = 10,
    filters: SearchFilters | None = None,
) -> list[PassageHit]:
    """Return governed passage hits ordered by cosine distance."""
    require_model(model.key)
    if len(query_vector) != model.dimension:
        raise EmbeddingError(
            f"query vector has {len(query_vector)} dimensions; model expects {model.dimension}"
        )
    active_filters = filters or SearchFilters(limit=limit)
    candidate_limit = limit
    while candidate_limit <= max(limit * 8, 80):
        records = nearest_passages(
            db, model=model, query_vector=query_vector, limit=candidate_limit
        )
        ids = [record.passage_id for record in records]
        by_id = {hit.passage_id: hit for hit in passages_by_ids(db, ids, filters=active_filters)}
        ordered = [
            _replace_score(by_id[record.passage_id], 1.0 - record.distance)
            for record in records
            if record.passage_id in by_id
        ]
        if len(ordered) >= limit or len(records) < candidate_limit:
            return ordered[:limit]
        candidate_limit *= 2
    return []


def _replace_score(hit: PassageHit, score: float) -> PassageHit:
    from dataclasses import replace

    return replace(hit, score=float(score))


def hybrid_search(
    db: Session,
    *,
    query: str,
    query_vector: Sequence[float],
    model: EmbeddingModel,
    limit: int = 10,
    filters: SearchFilters | None = None,
    rrf_k: int = 60,
) -> HybridOutcome:
    active_filters = filters or SearchFilters(limit=limit)
    lexical = search_passages(db, query, max(limit, 10), filters=active_filters)
    semantic = semantic_passages(
        db, model=model, query_vector=query_vector, limit=max(limit, 10), filters=active_filters
    )
    lexical_ids = [hit.passage_id for hit in lexical]
    semantic_ids = [hit.passage_id for hit in semantic]
    fused = reciprocal_rank_fusion([lexical_ids, semantic_ids], k=rrf_k)
    by_id = {hit.passage_id: hit for hit in [*lexical, *semantic]}
    hits = [
        _replace_score(by_id[passage_id], score)
        for passage_id, score in fused
        if passage_id in by_id
    ][:limit]
    if not hits:
        return HybridOutcome(
            hits=[],
            abstained=True,
            reason="no_lexical_or_semantic_match",
            lexical_ids=tuple(lexical_ids),
            semantic_ids=tuple(semantic_ids),
        )
    return HybridOutcome(
        hits=hits,
        abstained=False,
        reason="reciprocal_rank_fusion",
        lexical_ids=tuple(lexical_ids),
        semantic_ids=tuple(semantic_ids),
    )


def hybrid_with_abstention(
    db: Session,
    *,
    query: str,
    query_vector: Sequence[float],
    model: EmbeddingModel,
    limit: int = 10,
    filters: SearchFilters | None = None,
    min_semantic_similarity: float = 0.0,
    rrf_k: int = 60,
) -> HybridOutcome:
    """Abstain when lexical has no match and the best semantic score is below a floor."""
    lexical_outcome: RetrievalOutcome = search_with_abstention(db, query, limit, filters=filters)
    outcome = hybrid_search(
        db,
        query=query,
        query_vector=query_vector,
        model=model,
        limit=limit,
        filters=filters,
        rrf_k=rrf_k,
    )
    semantic_best = max(
        (hit.score for hit in outcome.hits if hit.passage_id in set(outcome.semantic_ids)),
        default=0.0,
    )
    if lexical_outcome.abstained and semantic_best < min_semantic_similarity:
        return HybridOutcome(
            hits=[],
            abstained=True,
            reason="abstained_below_semantic_threshold",
            lexical_ids=outcome.lexical_ids,
            semantic_ids=outcome.semantic_ids,
        )
    return outcome
