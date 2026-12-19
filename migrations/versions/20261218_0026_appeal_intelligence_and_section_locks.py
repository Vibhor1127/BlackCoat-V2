"""Appeal intelligence records and draft section locks.

Revision ID: 20261218_0026
Revises: 20261217_0025
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261218_0026"
down_revision = "20261217_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remedy_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("regime", sa.String(30), nullable=False, server_default="gst"),
        sa.Column("proceeding_stage", sa.String(80), nullable=False, server_default=""),
        sa.Column("remedy_option", sa.String(60), nullable=False),
        sa.Column("suitability", sa.String(40), nullable=False, server_default="not_concluded"),
        sa.Column("reasons_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("supporting_evidence_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("unresolved_requirements_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("professional_decision", sa.String(40), nullable=False, server_default="pending"),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column(
            "decided_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_remedy_assessments_matter", "remedy_assessments", ["matter_id", "created_at"])
    op.create_index("ix_remedy_assessments_matter_id", "remedy_assessments", ["matter_id"])

    op.create_table(
        "delay_condonation_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "remedy_assessment_id",
            sa.String(36),
            sa.ForeignKey("remedy_assessments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("order_date", sa.String(20), nullable=False, server_default=""),
        sa.Column("communication_date", sa.String(20), nullable=False, server_default=""),
        sa.Column("statutory_version", sa.String(200), nullable=False, server_default=""),
        sa.Column("actual_filing_date", sa.String(20), nullable=False, server_default=""),
        sa.Column("proposed_filing_date", sa.String(20), nullable=False, server_default=""),
        sa.Column("delay_days", sa.Integer(), nullable=True),
        sa.Column("delay_basis", sa.String(80), nullable=False, server_default="not_calculated"),
        sa.Column("reasons_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("evidence_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("affidavit_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("affidavit_facts_recorded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "advocate_review_state", sa.String(40), nullable=False, server_default="pending"
        ),
        sa.Column("missing_information_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_delay_condonation_matter", "delay_condonation_records", ["matter_id", "created_at"]
    )
    op.create_index(
        "ix_delay_condonation_records_matter_id", "delay_condonation_records", ["matter_id"]
    )

    op.create_table(
        "pre_deposit_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("regime", sa.String(30), nullable=False, server_default="gst"),
        sa.Column("proceeding_stage", sa.String(80), nullable=False, server_default=""),
        sa.Column("tax_period", sa.String(40), nullable=False, server_default=""),
        sa.Column("tax_head", sa.String(30), nullable=False),
        sa.Column("component", sa.String(30), nullable=False),
        sa.Column("admitted_amount", sa.String(30), nullable=False, server_default="0.00"),
        sa.Column("disputed_amount", sa.String(30), nullable=False, server_default="0.00"),
        sa.Column("previous_deposit_amount", sa.String(30), nullable=False, server_default="0.00"),
        sa.Column("demand_total", sa.String(30), nullable=False, server_default="0.00"),
        sa.Column("calculated_deposit", sa.String(30), nullable=True),
        sa.Column("calculation_status", sa.String(30), nullable=False, server_default="blocked"),
        sa.Column("missing_authority_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_pre_deposit_records_matter", "pre_deposit_records", ["matter_id", "created_at"])
    op.create_index("ix_pre_deposit_records_matter_id", "pre_deposit_records", ["matter_id"])

    op.create_table(
        "draft_section_locks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "draft_id",
            sa.String(36),
            sa.ForeignKey("draft_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("section_key", sa.String(60), nullable=False),
        sa.Column("locked_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "unlocked_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("unlocked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_draft_section_locks_draft", "draft_section_locks", ["draft_id", "section_key"])
    op.create_index("ix_draft_section_locks_draft_id", "draft_section_locks", ["draft_id"])


def downgrade() -> None:
    op.drop_table("draft_section_locks")
    op.drop_table("pre_deposit_records")
    op.drop_table("delay_condonation_records")
    op.drop_table("remedy_assessments")
