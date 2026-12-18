"""Professional evaluation workspace, audit chain, MFA, retention and corrections.

Revision ID: 20261217_0025
Revises: 20261217_0024
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261217_0025"
down_revision = "20261217_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "professional_evaluations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scenario_id", sa.String(120), nullable=False),
        sa.Column("scenario_version", sa.String(60), nullable=False, server_default=""),
        sa.Column("reviewer_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewer_role", sa.String(60), nullable=False, server_default="advocate"),
        sa.Column("scores_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("total_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("critical_failures_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("point_corrections_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column("experience_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("learning_example_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("authoritative_law_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("training_triggered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_professional_evaluations_matter",
        "professional_evaluations",
        ["matter_id", "created_at"],
    )
    op.create_index(
        "ix_professional_evaluations_reviewer", "professional_evaluations", ["reviewer_user_id"]
    )

    op.create_table(
        "matter_retention_policies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("retention_days", sa.Integer(), nullable=False, server_default="2555"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("updated_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("matter_id", name="uq_matter_retention_policy"),
    )

    with op.batch_alter_table("audit_events") as batch:
        batch.add_column(sa.Column("previous_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("entry_hash", sa.String(64), nullable=True))

    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("mfa_secret_encrypted", sa.Text(), nullable=True))
        batch.add_column(sa.Column("mfa_confirmed_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("legal_passages") as batch:
        batch.add_column(sa.Column("original_text", sa.Text(), nullable=True))
        batch.add_column(sa.Column("original_text_sha256", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("legal_passages") as batch:
        batch.drop_column("original_text_sha256")
        batch.drop_column("original_text")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("mfa_confirmed_at")
        batch.drop_column("mfa_secret_encrypted")
        batch.drop_column("mfa_enabled")
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_column("entry_hash")
        batch.drop_column("previous_hash")
    op.drop_table("matter_retention_policies")
    op.drop_index("ix_professional_evaluations_reviewer", table_name="professional_evaluations")
    op.drop_index("ix_professional_evaluations_matter", table_name="professional_evaluations")
    op.drop_table("professional_evaluations")
