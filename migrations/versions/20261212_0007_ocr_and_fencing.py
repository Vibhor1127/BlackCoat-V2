"""Add OCR provenance fields and worker fencing.

Revision ID: 20261212_0007
Revises: 20261212_0006
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0007"
down_revision = "20261212_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("document_pages") as batch:
        batch.add_column(
            sa.Column("extraction_method", sa.String(20), nullable=False, server_default="pdf_text")
        )
        batch.add_column(sa.Column("ocr_confidence", sa.Float(), nullable=True))
        batch.add_column(
            sa.Column("uncertain", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(
            sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    with op.batch_alter_table("processing_jobs") as batch:
        batch.add_column(sa.Column("fence", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("processing_jobs") as batch:
        batch.drop_column("fence")
    with op.batch_alter_table("document_pages") as batch:
        batch.drop_column("verified")
        batch.drop_column("uncertain")
        batch.drop_column("ocr_confidence")
        batch.drop_column("extraction_method")
