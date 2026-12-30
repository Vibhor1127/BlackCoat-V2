"""Controlled hybrid generation proposal records.

Revision ID: 20261219_0028
Revises: 20261219_0027
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261219_0028"
down_revision = "20261219_0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hybrid_generation_runs",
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
            "source_revision_id",
            sa.String(36),
            sa.ForeignKey("draft_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("template_key", sa.String(60), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("packet_sha256", sa.String(64), nullable=False),
        sa.Column("source_snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("requested_model", sa.String(200), nullable=False),
        sa.Column("data_category", sa.String(40), nullable=False),
        sa.Column("packet_json", sa.Text(), nullable=False),
        sa.Column("output_json", sa.Text(), nullable=False),
        sa.Column("verification_json", sa.Text(), nullable=False),
        sa.Column("unresolved_json", sa.Text(), nullable=False),
        sa.Column("attempts_json", sa.Text(), nullable=False),
        sa.Column("correction_attempts", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("estimated_cost_usd", sa.String(30), nullable=False),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "decided_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "applied_revision_id",
            sa.String(36),
            sa.ForeignKey("draft_revisions.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_hybrid_generation_runs_matter",
        "hybrid_generation_runs",
        ["matter_id", "created_at"],
    )
    op.create_index(
        "ix_hybrid_generation_runs_draft",
        "hybrid_generation_runs",
        ["draft_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("hybrid_generation_runs")
