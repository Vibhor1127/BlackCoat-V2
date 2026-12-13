"""Precompute the legal passage search vector for fast lexical ranking.

Revision ID: 20261213_0010
Revises: 20261212_0009
"""

import sqlalchemy as sa
from alembic import op

revision = "20261213_0010"
down_revision = "20261212_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        "ALTER TABLE legal_passages ADD COLUMN IF NOT EXISTS search_vector tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', text)) STORED"
    )
    op.execute("DROP INDEX IF EXISTS ix_legal_passages_fts")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_legal_passages_search_vector "
        "ON legal_passages USING gin (search_vector)"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_legal_passages_search_vector")
    op.execute("ALTER TABLE legal_passages DROP COLUMN IF EXISTS search_vector")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_legal_passages_fts "
        "ON legal_passages USING gin (to_tsvector('english', text))"
    )
