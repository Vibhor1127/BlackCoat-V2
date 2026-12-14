"""Add governed authority links, the argument graph, validity checks and reconciliation.

Revision ID: 20261214_0017
Revises: 20261214_0016
"""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0017"
down_revision = "20261214_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("interview_questions") as batch:
        batch.add_column(sa.Column("rules_version", sa.String(20), nullable=True))

    op.create_table(
        "approval_dependencies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "approval_id",
            sa.String(36),
            sa.ForeignKey("matter_workflow_approvals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("subject_type", sa.String(40), nullable=False),
        sa.Column("subject_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "approval_id", "subject_type", "subject_id", name="uq_approval_dependency"
        ),
    )
    op.create_index(
        "ix_approval_dependencies_approval_id", "approval_dependencies", ["approval_id"]
    )
    op.create_index(
        "ix_approval_dependencies_subject", "approval_dependencies", ["subject_type", "subject_id"]
    )

    op.create_table(
        "legal_authority_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("subject_type", sa.String(40), nullable=False),
        sa.Column("subject_id", sa.String(36), nullable=False),
        sa.Column(
            "source_id",
            sa.String(36),
            sa.ForeignKey("legal_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_version_id",
            sa.String(36),
            sa.ForeignKey("legal_source_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "passage_id", sa.String(36), sa.ForeignKey("legal_passages.id", ondelete="SET NULL")
        ),
        sa.Column("citation", sa.String(500), nullable=False, server_default=""),
        sa.Column("canonical_citation", sa.String(500), nullable=False, server_default=""),
        sa.Column("authority_type", sa.String(40), nullable=False, server_default="statute"),
        sa.Column("anchor", sa.String(240)),
        sa.Column("page_number", sa.Integer()),
        sa.Column("paragraph_number", sa.Integer()),
        sa.Column("jurisdiction", sa.String(120), nullable=False, server_default=""),
        sa.Column("effective_from", sa.DateTime(timezone=True)),
        sa.Column("effective_to", sa.DateTime(timezone=True)),
        sa.Column("applicability_state", sa.String(40), nullable=False, server_default="unknown"),
        sa.Column("verification_state", sa.String(40), nullable=False, server_default="unverified"),
        sa.Column(
            "professional_review_state", sa.String(40), nullable=False, server_default="pending"
        ),
        sa.Column("link_role", sa.String(30), nullable=False, server_default="supports"),
        sa.Column("note", sa.Text()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_legal_authority_links_matter_id", "legal_authority_links", ["matter_id"])
    op.create_index(
        "ix_legal_authority_links_subject", "legal_authority_links", ["subject_type", "subject_id"]
    )
    op.create_index(
        "ix_legal_authority_links_matter", "legal_authority_links", ["matter_id", "created_at"]
    )

    op.create_table(
        "authority_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "authority_link_id",
            sa.String(36),
            sa.ForeignKey("legal_authority_links.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "issue_finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="SET NULL"),
        ),
        sa.Column("role", sa.String(30), nullable=False, server_default="unresolved"),
        sa.Column("binding_state", sa.String(30), nullable=False, server_default="unknown"),
        sa.Column("similar_facts", sa.Text()),
        sa.Column("differing_facts", sa.Text()),
        sa.Column("statutory_version", sa.String(120)),
        sa.Column("passage_supports", sa.Boolean()),
        sa.Column("treatment_known", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.Text()),
        sa.Column("reviewed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_authority_assessments_authority_link_id",
        "authority_assessments",
        ["authority_link_id"],
    )
    op.create_index(
        "ix_authority_assessments_link",
        "authority_assessments",
        ["authority_link_id", "created_at"],
    )

    op.create_table(
        "legal_conditions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "issue_finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="unknown"),
        sa.Column(
            "authority_link_id",
            sa.String(36),
            sa.ForeignKey("legal_authority_links.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "evidence_finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="SET NULL"),
        ),
        sa.Column("note", sa.Text()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reviewed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_legal_conditions_matter_id", "legal_conditions", ["matter_id"])
    op.create_index("ix_legal_conditions_matter", "legal_conditions", ["matter_id", "created_at"])
    op.create_index("ix_legal_conditions_issue", "legal_conditions", ["issue_finding_id"])

    op.create_table(
        "legal_arguments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "ground_finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(30), nullable=False, server_default="argument"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="potential"),
        sa.Column("basis", sa.Text()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_legal_arguments_matter_id", "legal_arguments", ["matter_id"])
    op.create_index("ix_legal_arguments_matter", "legal_arguments", ["matter_id", "created_at"])
    op.create_index("ix_legal_arguments_ground", "legal_arguments", ["ground_finding_id"])

    op.create_table(
        "validity_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("check_code", sa.String(60), nullable=False),
        sa.Column("status", sa.String(40), nullable=False, server_default="not_examined"),
        sa.Column("finding", sa.Text(), nullable=False, server_default=""),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL")),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
        ),
        sa.Column("page_number", sa.Integer()),
        sa.Column(
            "authority_link_id",
            sa.String(36),
            sa.ForeignKey("legal_authority_links.id", ondelete="SET NULL"),
        ),
        sa.Column("note", sa.Text()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reviewed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("matter_id", "check_code", name="uq_validity_check_code"),
    )
    op.create_index("ix_validity_checks_matter_id", "validity_checks", ["matter_id"])
    op.create_index("ix_validity_checks_matter", "validity_checks", ["matter_id", "created_at"])

    op.create_table(
        "judicial_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "source_id",
            sa.String(36),
            sa.ForeignKey("legal_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_version_id",
            sa.String(36),
            sa.ForeignKey("legal_source_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("case_name", sa.String(400), nullable=False),
        sa.Column("court", sa.String(200), nullable=False),
        sa.Column("bench", sa.String(300), nullable=False, server_default=""),
        sa.Column("judgment_date", sa.DateTime(timezone=True)),
        sa.Column("citation", sa.String(400), nullable=False, server_default=""),
        sa.Column("jurisdiction", sa.String(120), nullable=False, server_default=""),
        sa.Column("outcome", sa.Text(), nullable=False, server_default=""),
        sa.Column("ratio_decidendi", sa.Text(), nullable=False, server_default=""),
        sa.Column("questions_of_law", sa.Text(), nullable=False, server_default=""),
        sa.Column("material_facts", sa.Text(), nullable=False, server_default=""),
        sa.Column("synthetic", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("verification_state", sa.String(40), nullable=False, server_default="unverified"),
        sa.Column(
            "professional_review_state", sa.String(40), nullable=False, server_default="pending"
        ),
        sa.Column("reviewed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "case_name", name="uq_judicial_decision_case"),
    )
    op.create_index("ix_judicial_decisions_court", "judicial_decisions", ["court", "judgment_date"])

    op.create_table(
        "decision_treatments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "decision_id",
            sa.String(36),
            sa.ForeignKey("judicial_decisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("treatment", sa.String(40), nullable=False, server_default="unknown"),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column(
            "treated_by_decision_id",
            sa.String(36),
            sa.ForeignKey("judicial_decisions.id", ondelete="SET NULL"),
        ),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_decision_treatments_decision_id", "decision_treatments", ["decision_id"])
    op.create_index(
        "ix_decision_treatments_decision", "decision_treatments", ["decision_id", "created_at"]
    )

    op.create_table(
        "ground_details",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("material_facts", sa.Text(), nullable=False, server_default=""),
        sa.Column("defect", sa.Text(), nullable=False, server_default=""),
        sa.Column("distinguishing_factors", sa.Text(), nullable=False, server_default=""),
        sa.Column("missing_information", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed_argument", sa.Text(), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("finding_id", name="uq_ground_detail_finding"),
    )

    op.create_table(
        "ground_remedy_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "ground_finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "remedy_finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note", sa.Text()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("ground_finding_id", "remedy_finding_id", name="uq_ground_remedy"),
    )

    op.create_table(
        "reconciliation_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("regime", sa.String(20), nullable=False, server_default="gst"),
        sa.Column("financial_year", sa.String(20), nullable=False, server_default=""),
        sa.Column("tax_period", sa.String(40), nullable=False, server_default=""),
        sa.Column("tax_head", sa.String(20), nullable=False, server_default=""),
        sa.Column("transaction_reference", sa.String(120), nullable=False, server_default=""),
        sa.Column("invoice_reference", sa.String(120), nullable=False, server_default=""),
        sa.Column("return_entry_reference", sa.String(120), nullable=False, server_default=""),
        sa.Column("bank_entry_reference", sa.String(120), nullable=False, server_default=""),
        sa.Column("demand_amount", sa.Numeric(18, 2)),
        sa.Column("disputed_amount", sa.Numeric(18, 2)),
        sa.Column("admitted_amount", sa.Numeric(18, 2)),
        sa.Column("discrepancy", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(30), nullable=False, server_default="unresolved"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_reconciliation_items_matter_id", "reconciliation_items", ["matter_id"])
    op.create_index(
        "ix_reconciliation_items_matter", "reconciliation_items", ["matter_id", "tax_period"]
    )
    op.create_index(
        "ix_reconciliation_items_transaction", "reconciliation_items", ["transaction_reference"]
    )


def downgrade() -> None:
    op.drop_index("ix_reconciliation_items_transaction", table_name="reconciliation_items")
    op.drop_index("ix_reconciliation_items_matter", table_name="reconciliation_items")
    op.drop_index("ix_reconciliation_items_matter_id", table_name="reconciliation_items")
    op.drop_table("reconciliation_items")
    op.drop_table("ground_remedy_links")
    op.drop_table("ground_details")
    op.drop_index("ix_decision_treatments_decision", table_name="decision_treatments")
    op.drop_index("ix_decision_treatments_decision_id", table_name="decision_treatments")
    op.drop_table("decision_treatments")
    op.drop_index("ix_judicial_decisions_court", table_name="judicial_decisions")
    op.drop_table("judicial_decisions")
    op.drop_index("ix_validity_checks_matter", table_name="validity_checks")
    op.drop_index("ix_validity_checks_matter_id", table_name="validity_checks")
    op.drop_table("validity_checks")
    op.drop_index("ix_legal_arguments_ground", table_name="legal_arguments")
    op.drop_index("ix_legal_arguments_matter", table_name="legal_arguments")
    op.drop_index("ix_legal_arguments_matter_id", table_name="legal_arguments")
    op.drop_table("legal_arguments")
    op.drop_index("ix_legal_conditions_issue", table_name="legal_conditions")
    op.drop_index("ix_legal_conditions_matter", table_name="legal_conditions")
    op.drop_index("ix_legal_conditions_matter_id", table_name="legal_conditions")
    op.drop_table("legal_conditions")
    op.drop_index("ix_authority_assessments_link", table_name="authority_assessments")
    op.drop_index("ix_authority_assessments_authority_link_id", table_name="authority_assessments")
    op.drop_table("authority_assessments")
    op.drop_index("ix_legal_authority_links_matter", table_name="legal_authority_links")
    op.drop_index("ix_legal_authority_links_subject", table_name="legal_authority_links")
    op.drop_index("ix_legal_authority_links_matter_id", table_name="legal_authority_links")
    op.drop_table("legal_authority_links")
    op.drop_index("ix_approval_dependencies_subject", table_name="approval_dependencies")
    op.drop_index("ix_approval_dependencies_approval_id", table_name="approval_dependencies")
    op.drop_table("approval_dependencies")
    with op.batch_alter_table("interview_questions") as batch:
        batch.drop_column("rules_version")
