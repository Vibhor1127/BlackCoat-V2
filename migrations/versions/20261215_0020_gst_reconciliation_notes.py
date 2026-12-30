"""Append-only staff observations and advocate reviews for reconciliation runs.

Revision ID: 20261215_0020
Revises: 20261215_0019
"""

import sqlalchemy as sa
from alembic import op

revision = "20261215_0020"
down_revision = "20261215_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gst_reconciliation_notes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("gst_reconciliation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "matter_id",
            sa.String(length=36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("decision", sa.String(length=40), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "author_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_gst_reconciliation_notes_run", "gst_reconciliation_notes", ["run_id", "created_at"]
    )
    op.create_index(
        "ix_gst_reconciliation_notes_run_id", "gst_reconciliation_notes", ["run_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_gst_reconciliation_notes_run_id", table_name="gst_reconciliation_notes")
    op.drop_index("ix_gst_reconciliation_notes_run", table_name="gst_reconciliation_notes")
    op.drop_table("gst_reconciliation_notes")
