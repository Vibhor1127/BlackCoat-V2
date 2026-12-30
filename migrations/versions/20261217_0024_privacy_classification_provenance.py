"""Add approval provenance for non-confidential matter privacy classifications."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261217_0024"
down_revision = "20261217_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("matters") as batch:
        batch.add_column(sa.Column("data_classification_basis", sa.String(500), nullable=True))
        batch.add_column(
            sa.Column("data_classification_approved_by_id", sa.String(36), nullable=True)
        )
        batch.add_column(
            sa.Column("data_classification_approved_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.create_foreign_key(
            "fk_matters_data_classification_approved_by_id",
            "users",
            ["data_classification_approved_by_id"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("matters") as batch:
        batch.drop_constraint(
            "fk_matters_data_classification_approved_by_id", type_="foreignkey"
        )
        batch.drop_column("data_classification_approved_at")
        batch.drop_column("data_classification_approved_by_id")
        batch.drop_column("data_classification_basis")
