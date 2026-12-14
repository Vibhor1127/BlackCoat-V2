"""Bind workflow approvals to the methodology baseline version.

Revision ID: 20261214_0013
Revises: 20261214_0012
"""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0013"
down_revision = "20261214_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "matter_workflow_approvals",
        sa.Column("methodology_version", sa.String(20), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("matter_workflow_approvals", "methodology_version")
