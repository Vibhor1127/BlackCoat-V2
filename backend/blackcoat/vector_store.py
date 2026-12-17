"""pgvector storage and hybrid ranking primitives.

Vectors are stored in a schema version that matches their native dimension.
Model identity, revision, dimension, strategy and content hash travel with every
vector. The legacy 1024-dimension table remains; native 2048-dimension vectors
use ``legal_passage_embeddings_v2``. The HNSW index uses the reviewed
``embedding::halfvec(2048)`` expression because pgvector 1.0.0 cannot index
vector(2048) directly.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from .embeddings import EmbeddingError, EmbeddingModel, require_model

LEGACY_EMBEDDING_TABLE = "legal_passage_embeddings"
EMBEDDING_TABLE = "legal_passage_embeddings_v2"
EMBEDDING_TABLE_V2 = EMBEDDING_TABLE
RRF_K = 60
EMBEDDING_STRATEGY = "canonical_citation_text_v1"
TABLE_BY_DIMENSION = {1024: LEGACY_EMBEDDING_TABLE, 2048: EMBEDDING_TABLE}


@dataclass(frozen=True)
class VectorRecord:
    passage_id: str
    distance: float


def vector_storage_available(db: Session) -> bool:
    """True only on PostgreSQL with the vector extension and a versioned table."""
    if db.get_bind().dialect.name != "postgresql":
        return False
    installed = db.execute(text("select 1 from pg_extension where extname = 'vector'")).scalar()
    if not installed:
        return False
    table = db.execute(
        text("select to_regclass(:name)"),
        {"name": EMBEDDING_TABLE},
    ).scalar()
    return table is not None


def table_for_dimension(dimension: int) -> str:
    table = TABLE_BY_DIMENSION.get(dimension)
    if table is None:
        raise EmbeddingError(f"no reviewed embedding table exists for dimension {dimension}")
    return table


def save_embedding(
    db: Session,
    *,
    passage_id: str,
    model_key: str,
    text_sha256: str,
    vector: Sequence[float],
) -> str:
    """Store one vector for an approved model. Fails closed for every other model."""
    model = require_model(model_key)
    if len(vector) != model.dimension:
        raise EmbeddingError(
            f"vector has {len(vector)} dimensions; {model.key} expects {model.dimension}"
        )
    if len(text_sha256) != 64:
        raise EmbeddingError("a passage text hash is required with every vector")
    table = table_for_dimension(model.dimension)
    record_id = str(uuid4())
    if table == EMBEDDING_TABLE:
        db.execute(
            text(
                f"insert into {table} "  # noqa: S608 - reviewed constant, not user input
                "(id, passage_id, model_fingerprint, model_key, model_revision, dimension, "
                "embedding_strategy, text_sha256, embedding, created_at) "
                "values (:id, :passage_id, :fingerprint, :model_key, :model_revision, "
                ":dimension, :strategy, :text_sha256, :embedding, :created_at) "
                "on conflict (passage_id, model_fingerprint) do update "
                "set text_sha256 = excluded.text_sha256, embedding = excluded.embedding, "
                "created_at = excluded.created_at"
            ),
            {
                "id": record_id,
                "passage_id": passage_id,
                "fingerprint": model.fingerprint(),
                "model_key": model.key,
                "model_revision": model.revision,
                "dimension": model.dimension,
                "strategy": model.strategy,
                "text_sha256": text_sha256,
                "embedding": _vector_literal(vector),
                "created_at": datetime.now(UTC),
            },
        )
    else:
        db.execute(
            text(
                f"insert into {table} "  # noqa: S608 - reviewed constant, not user input
                "(id, passage_id, model_fingerprint, text_sha256, embedding, created_at) "
                "values (:id, :passage_id, :fingerprint, :text_sha256, :embedding, :created_at) "
                "on conflict (passage_id, model_fingerprint) do update "
                "set text_sha256 = excluded.text_sha256, embedding = excluded.embedding, "
                "created_at = excluded.created_at"
            ),
            {
                "id": record_id,
                "passage_id": passage_id,
                "fingerprint": model.fingerprint(),
                "text_sha256": text_sha256,
                "embedding": _vector_literal(vector),
                "created_at": datetime.now(UTC),
            },
        )
    return record_id


def nearest_passages(
    db: Session,
    *,
    model: EmbeddingModel,
    query_vector: Sequence[float],
    limit: int = 10,
) -> list[VectorRecord]:
    """Cosine-distance search over vectors for one exact model fingerprint."""
    if len(query_vector) != model.dimension:
        raise EmbeddingError(
            f"query vector has {len(query_vector)} dimensions; "
            f"{model.key} expects {model.dimension}"
        )
    table = table_for_dimension(model.dimension)
    if table == EMBEDDING_TABLE:
        distance = "embedding::halfvec(2048) <=> CAST(:query AS halfvec(2048))"
    else:
        distance = "embedding <=> CAST(:query AS vector(1024))"
    rows = db.execute(
        text(
            f"select passage_id, {distance} as distance from {table} "  # noqa: S608
            "where model_fingerprint = :fingerprint "
            f"order by {distance} limit :limit"
        ),
        {
            "query": _vector_literal(query_vector),
            "fingerprint": model.fingerprint(),
            "limit": limit,
        },
    ).all()
    return [VectorRecord(passage_id=row[0], distance=float(row[1])) for row in rows]


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]], *, k: int = RRF_K, weights: Sequence[float] | None = None
) -> list[tuple[str, float]]:
    """Fuse ranked id lists without comparing their scores.

    Each list contributes 1 / (k + rank). A passage that appears in both lists
    gains both contributions.
    """
    if k <= 0:
        raise ValueError("k must be positive")
    if weights is not None and len(weights) != len(rankings):
        raise ValueError("weights must match the number of rankings")
    scores: dict[str, float] = {}
    for index, ranking in enumerate(rankings):
        weight = weights[index] if weights is not None else 1.0
        for rank, passage_id in enumerate(ranking, start=1):
            scores[passage_id] = scores.get(passage_id, 0.0) + weight / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"
