"""Add page-level extraction records for document versions.

Revision ID: 20261212_0005
Revises: 20261212_0004
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0005"
down_revision = "20261212_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_pages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version_id", sa.String(36), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("extractor", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["version_id"], ["document_versions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("version_id", "page_number", name="uq_document_page_number"),
    )
    op.create_index(
        "ix_document_pages_version_page", "document_pages", ["version_id", "page_number"]
    )


def downgrade() -> None:
    op.drop_table("document_pages")
