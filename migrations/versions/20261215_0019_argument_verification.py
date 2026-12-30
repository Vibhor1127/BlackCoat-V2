"""Store the independent verification snapshot of a reviewed argument.

Revision ID: 20261215_0019
Revises: 20261215_0018
"""

import sqlalchemy as sa
from alembic import op

revision = "20261215_0019"
down_revision = "20261215_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("legal_arguments") as batch:
        batch.add_column(sa.Column("verification_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("legal_arguments") as batch:
        batch.drop_column("verification_json")
