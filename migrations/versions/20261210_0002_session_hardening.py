"""Add account throttling, CSRF and idle session controls.

Revision ID: 20261210_0002
Revises: 20261210_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "20261210_0002"
down_revision = "20261210_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("failed_login_attempts", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("user_sessions") as batch:
        batch.add_column(
            sa.Column("csrf_token_hash", sa.String(64), nullable=False, server_default="")
        )
        batch.add_column(
            sa.Column("idle_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
    op.execute("UPDATE user_sessions SET idle_expires_at = expires_at")
    with op.batch_alter_table("user_sessions") as batch:
        batch.alter_column("idle_expires_at", existing_type=sa.DateTime(timezone=True), nullable=False)
        batch.alter_column("csrf_token_hash", server_default=None)
    with op.batch_alter_table("users") as batch:
        batch.alter_column("failed_login_attempts", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch:
        batch.drop_column("idle_expires_at")
        batch.drop_column("csrf_token_hash")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("locked_until")
        batch.drop_column("failed_login_attempts")
