"""Point-wise draft paragraph review records.

Revision ID: 20261219_0027
Revises: 20261218_0026
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261219_0027"
down_revision = "20261218_0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "draft_paragraph_reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "draft_id",
            sa.String(36),
            sa.ForeignKey("draft_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "revision_id",
            sa.String(36),
            sa.ForeignKey("draft_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "paragraph_id",
            sa.String(36),
            sa.ForeignKey("draft_paragraphs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("paragraph_state_sha256", sa.String(64), nullable=False),
        sa.Column("revision_content_sha256", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(30), nullable=False, server_default="approved"),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("reviewer_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_draft_paragraph_reviews_revision",
        "draft_paragraph_reviews",
        ["revision_id", "paragraph_id"],
    )
    op.create_index(
        "ix_draft_paragraph_reviews_matter",
        "draft_paragraph_reviews",
        ["matter_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("draft_paragraph_reviews")
