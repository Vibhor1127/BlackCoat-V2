"""Separate professional authority from matter ownership and record review state.

Revision ID: 20261214_0015
Revises: 20261214_0014

Matter ownership is administrative. A membership now carries an explicit
professional-authority flag, so owning a matter no longer permits approval of
legal findings. Statements gain a review status that never alters their text,
questions record where they came from, and an approval can be invalidated
without being deleted.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0015"
down_revision = "20261214_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("matter_memberships") as batch:
        batch.add_column(
            sa.Column(
                "professional_authority",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
    with op.batch_alter_table("interview_statements") as batch:
        batch.add_column(
            sa.Column("review_status", sa.String(30), nullable=False, server_default="unreviewed")
        )
        batch.add_column(
            sa.Column(
                "reviewed_by_id",
                sa.String(36),
                sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_statement_reviewer"),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))
    with op.batch_alter_table("interview_questions") as batch:
        batch.add_column(
            sa.Column("origin", sa.String(30), nullable=False, server_default="baseline")
        )
        batch.add_column(sa.Column("rationale", sa.Text(), nullable=True))
    with op.batch_alter_table("matter_workflow_approvals") as batch:
        batch.add_column(sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("invalidated_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matter_workflow_approvals") as batch:
        batch.drop_column("invalidated_reason")
        batch.drop_column("invalidated_at")
    with op.batch_alter_table("interview_questions") as batch:
        batch.drop_column("rationale")
        batch.drop_column("origin")
    with op.batch_alter_table("interview_statements") as batch:
        batch.drop_column("review_note")
        batch.drop_column("reviewed_at")
        batch.drop_column("reviewed_by_id")
        batch.drop_column("review_status")
    with op.batch_alter_table("matter_memberships") as batch:
        batch.drop_column("professional_authority")
