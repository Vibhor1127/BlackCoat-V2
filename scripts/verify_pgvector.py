"""Verify pgvector storage and cosine search on a real PostgreSQL 17 database.

Usage:
    BLACKCOAT_PGVECTOR_URL=postgresql+psycopg://postgres@127.0.0.1:55433/blackcoat_vec \
        python scripts/verify_pgvector.py

The script creates the schema with Alembic, seeds three passages with clearly
synthetic 1024-dimension vectors, checks nearest-neighbour order, and removes
the seeded rows. Synthetic vectors prove the storage and query path only; they
are not model output and carry no retrieval quality claim.
"""

import os
import sys
from datetime import UTC, datetime

from alembic import command
from alembic.config import Config
from blackcoat.embeddings import EmbeddingModel
from blackcoat.vector_store import EMBEDDING_TABLE, nearest_passages, reciprocal_rank_fusion
from sqlalchemy import create_engine, inspect, text


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def _probe_vector(principal: int, residual: int, weight: float) -> list[float]:
    """A synthetic unit vector with a chosen cosine distance to the probe."""
    vector = [0.0] * 1024
    vector[principal] = weight
    vector[residual] = (1.0 - weight**2) ** 0.5
    return vector


def main() -> int:
    url = os.environ.get("BLACKCOAT_PGVECTOR_URL")
    if not url:
        print("BLACKCOAT_PGVECTOR_URL is required")
        return 2
    engine = create_engine(url)
    config = Config("alembic.ini")
    config.set_main_option("script_location", "migrations")

    with engine.begin() as connection:
        version = connection.execute(
            text("select extversion from pg_extension where extname = 'vector'")
        ).scalar()
        if version is None:
            fail("the vector extension is not installed in this database")
        print(f"pgvector extension version: {version}")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")

    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if EMBEDDING_TABLE not in tables:
            fail(f"{EMBEDDING_TABLE} was not created")
        column_type = connection.execute(
            text(
                "select format_type(atttypid, atttypmod) from pg_attribute "
                "where attrelid = 'legal_passage_embeddings'::regclass and attname = 'embedding'"
            )
        ).scalar()
        if column_type != "vector(1024)":
            fail(f"embedding column type is {column_type!r}")
        indexes = {
            row[0]
            for row in connection.execute(
                text("select indexname from pg_indexes where tablename = :table"),
                {"table": EMBEDDING_TABLE},
            )
        }
        if "ix_legal_passage_embeddings_hnsw" not in indexes:
            fail(f"HNSW index is missing: {sorted(indexes)}")
        print(f"embedding table and HNSW index ok: {sorted(indexes)}")

        now = datetime.now(UTC)
        connection.execute(
            text(
                "insert into legal_sources (id, source_key, source_type, title, short_title, "
                "issuing_authority, jurisdiction, citation, citation_key, canonical_url, "
                "license_status, reuse_allowed, verification_state, created_at, updated_at) "
                "values ('vec-src', 'vec:source', 'statute', 'Vector Check Act', 'Vector Check', "
                "'Test', 'India', 'Vector Check Act', 'vec', '', 'test', false, "
                "'source_authentic', :now, :now) on conflict (id) do nothing"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "insert into legal_source_versions (id, source_id, version_label, sha256, "
                "media_type, byte_size, source_url, retrieved_at, effective_from, "
                "version_status, verification_state, professional_review_state, "
                "acquisition_method, created_at) "
                "values ('vec-ver', 'vec-src', 'v1', :sha, 'application/pdf', 0, '', :now, "
                ":now, 'current', 'source_authentic', 'pending', 'verification', :now) "
                "on conflict (id) do nothing"
            ),
            {"sha": "e" * 64, "now": now},
        )
        for number in (1, 2, 3):
            connection.execute(
                text(
                    "insert into legal_passages (id, source_version_id, page_number, "
                    "paragraph_number, anchor, citation, text, char_count, text_sha256, "
                    "source_verified, source_authenticated, kind, review_state, "
                    "professional_reviewed, created_at) values (:id, 'vec-ver', 1, :number, "
                    ":anchor, :citation, :text, 20, :text_sha, true, true, 'section', "
                    "'pending', false, :now) on conflict (id) do nothing"
                ),
                {
                    "id": f"vec-p{number}",
                    "number": number,
                    "anchor": f"section:{number}",
                    "citation": f"Vector Check Act, s. {number}",
                    "text": f"Synthetic vector check passage {number}.",
                    "text_sha": f"{number}" * 64,
                    "now": now,
                },
            )
            connection.execute(
                text(
                    f"insert into {EMBEDDING_TABLE} (id, passage_id, model_fingerprint, "
                    "text_sha256, embedding, created_at) values (:id, :passage_id, :fingerprint, "
                    ":text_sha256, :embedding, :now) on conflict (passage_id, model_fingerprint) "
                    "do update set embedding = excluded.embedding"
                ),
                {
                    "id": f"vec-e{number}",
                    "passage_id": f"vec-p{number}",
                    "fingerprint": "synthetic-check@1:1024",
                    "text_sha256": f"{number}" * 64,
                    "embedding": {1: _probe_vector(0, 1, 1.0), 2: _probe_vector(1, 2, 1.0), 3: _probe_vector(0, 5, 0.8)}[number]
                    .__str__()
                    .replace(" ", ""),
                    "now": now,
                },
            )

    model = EmbeddingModel(
        key="synthetic-check",
        provider="verification_only",
        revision="1",
        dimension=1024,
        max_input_tokens=512,
        status="approved",
    )
    with engine.begin() as connection:
        from sqlalchemy.orm import Session

        with Session(bind=connection) as db:
            hits = nearest_passages(
                db, model=model, query_vector=_probe_vector(0, 1, 1.0), limit=3
            )
    order = [hit.passage_id for hit in hits]
    if order[0] != "vec-p1" or len(order) != 3:
        fail(f"cosine search returned {order}")
    if hits[1].distance >= hits[2].distance:
        fail(f"cosine distances are not ordered: {[hit.distance for hit in hits]}")
    print(f"cosine search order ok: {order}")

    fused = reciprocal_rank_fusion([["vec-p2", "vec-p1"], ["vec-p1"]])
    if fused[0][0] != "vec-p1":
        fail(f"reciprocal rank fusion returned {fused}")
    print("reciprocal rank fusion ok")

    with engine.begin() as connection:
        connection.execute(text("delete from legal_passage_embeddings where id like 'vec-e%'"))
        connection.execute(text("delete from legal_passages where id like 'vec-p%'"))
        connection.execute(text("delete from legal_source_versions where id = 'vec-ver'"))
        connection.execute(text("delete from legal_sources where id = 'vec-src'"))
    engine.dispose()
    print("PGVECTOR VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
