"""Add the matter workflow: stage, transitions, checklist and bound approvals.

Revision ID: 20261214_0012
Revises: 20261213_0011
"""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0012"
down_revision = "20261213_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "matters",
        sa.Column("stage", sa.String(40), nullable=False, server_default="notice_received"),
    )
    op.add_column("matters", sa.Column("stage_changed_at", sa.DateTime(timezone=True)))
    op.create_table(
        "matter_stage_transitions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_stage", sa.String(40), nullable=False),
        sa.Column("to_stage", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="advance"),
        sa.Column("reason", sa.Text()),
        sa.Column(
            "actor_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_matter_stage_transitions_matter_id",
        "matter_stage_transitions",
        ["matter_id"],
    )
    op.create_index(
        "ix_matter_stage_transitions_matter_created",
        "matter_stage_transitions",
        ["matter_id", "created_at"],
    )
    op.create_table(
        "matter_checklist_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_id", sa.String(80), nullable=False),
        sa.Column("stage", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("evidence", sa.Text(), nullable=False, server_default=""),
        sa.Column("reviewer_comment", sa.Text()),
        sa.Column(
            "updated_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("matter_id", "item_id", name="uq_matter_checklist_item"),
    )
    op.create_index(
        "ix_matter_checklist_items_matter_id", "matter_checklist_items", ["matter_id"]
    )
    op.create_index(
        "ix_matter_checklist_matter_stage", "matter_checklist_items", ["matter_id", "stage"]
    )
    op.create_table(
        "matter_workflow_approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.String(40), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("checklist_sha256", sa.String(64), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column(
            "approver_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_matter_workflow_approvals_matter_id", "matter_workflow_approvals", ["matter_id"]
    )
    op.create_index(
        "ix_matter_workflow_approvals_matter",
        "matter_workflow_approvals",
        ["matter_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_matter_workflow_approvals_matter", table_name="matter_workflow_approvals")
    op.drop_index("ix_matter_workflow_approvals_matter_id", table_name="matter_workflow_approvals")
    op.drop_table("matter_workflow_approvals")
    op.drop_index("ix_matter_checklist_matter_stage", table_name="matter_checklist_items")
    op.drop_index("ix_matter_checklist_items_matter_id", table_name="matter_checklist_items")
    op.drop_table("matter_checklist_items")
    op.drop_index(
        "ix_matter_stage_transitions_matter_created", table_name="matter_stage_transitions"
    )
    op.drop_index(
        "ix_matter_stage_transitions_matter_id", table_name="matter_stage_transitions"
    )
    op.drop_table("matter_stage_transitions")
    op.drop_column("matters", "stage_changed_at")
    op.drop_column("matters", "stage")
