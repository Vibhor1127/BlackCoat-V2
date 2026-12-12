"""Add exact-version document approval records.

Revision ID: 20261212_0004
Revises: 20261210_0003
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0004"
down_revision = "20261210_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("version_id", sa.String(36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("approver_user_id", sa.String(36), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["document_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["approver_user_id"], ["users.id"]),
        sa.UniqueConstraint(
            "version_id", "approver_user_id", name="uq_document_approval_reviewer"
        ),
    )
    op.create_index(
        "ix_document_approvals_document_created",
        "document_approvals",
        ["document_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("document_approvals")
