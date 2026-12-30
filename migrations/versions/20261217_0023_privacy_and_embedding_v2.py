"""Privacy placeholder mappings and native 2048-dimension embedding storage.

The first embedding table stays at vector(1024). The live-verified
nvidia/nemotron-3.5-embed-1b model returns 2048 dimensions, so this migration
adds a versioned table at its native width. It does not truncate or pad vectors.
pgvector 1.0.0 cannot build an HNSW index directly over vector(2048); a reviewed
expression index over halfvec(2048) provides approximate search while the exact
float vector remains stored.

Revision ID: 20261217_0023
Revises: 20261216_0022
"""

import sqlalchemy as sa
from alembic import op

revision = "20261217_0023"
down_revision = "20261216_0022"
branch_labels = None
depends_on = None

EMBEDDING_TABLE_V2 = "legal_passage_embeddings_v2"


def _vector_installed() -> bool:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    return bool(
        bind.execute(sa.text("select 1 from pg_extension where extname = 'vector'")).scalar()
    )


def upgrade() -> None:
    with op.batch_alter_table("matters") as batch:
        batch.add_column(
            sa.Column(
                "data_classification",
                sa.String(40),
                server_default="confidential_client",
                nullable=False,
            )
        )
    op.create_table(
        "privacy_placeholder_mappings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("placeholder", sa.String(80), nullable=False),
        sa.Column("entity_kind", sa.String(40), nullable=False),
        sa.Column("encrypted_value", sa.Text(), nullable=False),
        sa.Column("value_hmac", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("matter_id", "placeholder", name="uq_privacy_mapping_placeholder"),
        sa.UniqueConstraint(
            "matter_id", "entity_kind", "value_hmac", name="uq_privacy_mapping_hmac"
        ),
    )
    op.create_index(
        "ix_privacy_mapping_matter",
        "privacy_placeholder_mappings",
        ["matter_id", "created_at"],
    )

    if not _vector_installed():
        print(f"pgvector is not installed; skipping {EMBEDDING_TABLE_V2}")
        return
    op.execute(
        f"CREATE TABLE IF NOT EXISTS {EMBEDDING_TABLE_V2} ("
        "id varchar(36) PRIMARY KEY, "
        "passage_id varchar(36) NOT NULL REFERENCES legal_passages(id) ON DELETE CASCADE, "
        "model_fingerprint varchar(240) NOT NULL, "
        "model_key varchar(200) NOT NULL, "
        "model_revision varchar(120) NOT NULL, "
        "dimension integer NOT NULL CHECK (dimension = 2048), "
        "embedding_strategy varchar(80) NOT NULL, "
        "text_sha256 varchar(64) NOT NULL, "
        "embedding vector(2048) NOT NULL, "
        "created_at timestamptz NOT NULL, "
        "CONSTRAINT uq_passage_embedding_v2_model UNIQUE (passage_id, model_fingerprint))"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_legal_passage_embeddings_v2_hnsw "
        f"ON {EMBEDDING_TABLE_V2} USING hnsw "
        "((embedding::halfvec(2048)) halfvec_cosine_ops)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_legal_passage_embeddings_v2_passage "
        f"ON {EMBEDDING_TABLE_V2} (passage_id)"
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_legal_passage_embeddings_v2_model "
        f"ON {EMBEDDING_TABLE_V2} (model_fingerprint)"
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {EMBEDDING_TABLE_V2}")
    op.drop_index("ix_privacy_mapping_matter", table_name="privacy_placeholder_mappings")
    op.drop_table("privacy_placeholder_mappings")
    with op.batch_alter_table("matters") as batch:
        batch.drop_column("data_classification")
