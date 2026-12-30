"""Add deterministic GST reconciliation runs.

Revision ID: 20261215_0018
Revises: 20261214_0017
"""

import sqlalchemy as sa
from alembic import op

revision = "20261215_0018"
down_revision = "20261214_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gst_reconciliation_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tax_period", sa.String(40), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="completed"),
        sa.Column("input_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("result_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_gst_reconciliation_runs_matter",
        "gst_reconciliation_runs",
        ["matter_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_gst_reconciliation_runs_matter", table_name="gst_reconciliation_runs")
    op.drop_table("gst_reconciliation_runs")
