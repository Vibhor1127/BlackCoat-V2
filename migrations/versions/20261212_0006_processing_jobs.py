"""Add durable background processing jobs for document versions.

Revision ID: 20261212_0006
Revises: 20261212_0005
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0006"
down_revision = "20261212_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version_id", sa.String(36), nullable=False),
        sa.Column("job_type", sa.String(60), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(120), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["version_id"], ["document_versions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("version_id", "job_type", name="uq_processing_job_version_type"),
    )
    op.create_index("ix_processing_jobs_version_id", "processing_jobs", ["version_id"])
    op.create_index(
        "ix_processing_jobs_state_available", "processing_jobs", ["state", "available_at"]
    )
    op.create_index("ix_processing_jobs_lease", "processing_jobs", ["state", "lease_expires_at"])


def downgrade() -> None:
    op.drop_table("processing_jobs")
