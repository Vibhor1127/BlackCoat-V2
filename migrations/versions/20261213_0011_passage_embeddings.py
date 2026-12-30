"""Add the pgvector passage embedding table.

The table is created only where the vector extension is already installed. The
migration does not create the extension itself: installing a database extension
is a reviewed infrastructure step, not an application side effect.

Revision ID: 20261213_0011
Revises: 20261213_0010
"""

import sqlalchemy as sa
from alembic import op

revision = "20261213_0011"
down_revision = "20261213_0010"
branch_labels = None
depends_on = None

TABLE = "legal_passage_embeddings"


def _vector_installed() -> bool:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    return bind.execute(sa.text("select 1 from pg_extension where extname = 'vector'")).scalar()


def upgrade() -> None:
    if not _vector_installed():
        print("pgvector is not installed; skipping legal_passage_embeddings")
        return
    op.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} ("
        "id varchar(36) PRIMARY KEY, "
        "passage_id varchar(36) NOT NULL REFERENCES legal_passages(id) ON DELETE CASCADE, "
        "model_fingerprint varchar(200) NOT NULL, "
        "text_sha256 varchar(64) NOT NULL, "
        "embedding vector(1024) NOT NULL, "
        "created_at timestamptz NOT NULL, "
        "CONSTRAINT uq_passage_embedding_model UNIQUE (passage_id, model_fingerprint))"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_legal_passage_embeddings_hnsw "
        f"ON {TABLE} USING hnsw (embedding vector_cosine_ops)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_legal_passage_embeddings_passage "
        f"ON {TABLE} (passage_id)"
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
