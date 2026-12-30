"""Add allegations, the investigation chain, evidence bundles and point-wise review.

Revision ID: 20261214_0016
Revises: 20261214_0015
"""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0016"
down_revision = "20261214_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "matter_allegations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reference", sa.String(80), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("provision", sa.String(240), nullable=False, server_default=""),
        sa.Column("amount", sa.Float(), nullable=True),
        sa.Column("tax_period", sa.String(60), nullable=True),
        sa.Column(
            "authority", sa.String(40), nullable=False, server_default="departmental_allegation"
        ),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL")),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
        ),
        sa.Column("page_number", sa.Integer()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("matter_id", "reference", name="uq_matter_allegation_reference"),
    )
    op.create_index("ix_matter_allegations_matter_id", "matter_allegations", ["matter_id"])
    op.create_index(
        "ix_matter_allegations_matter", "matter_allegations", ["matter_id", "created_at"]
    )
    op.create_table(
        "investigation_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "allegation_id",
            sa.String(36),
            sa.ForeignKey("matter_allegations.id", ondelete="CASCADE"),
        ),
        sa.Column(
            "parent_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="SET NULL"),
        ),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("authority", sa.String(40), nullable=False, server_default="staff_observation"),
        sa.Column("review_state", sa.String(30), nullable=False, server_default="unverified"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "statement_id",
            sa.String(36),
            sa.ForeignKey("interview_statements.id", ondelete="SET NULL"),
        ),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL")),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
        ),
        sa.Column("page_number", sa.Integer()),
        sa.Column("reviewed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_investigation_findings_matter_id", "investigation_findings", ["matter_id"])
    op.create_index(
        "ix_investigation_findings_matter", "investigation_findings", ["matter_id", "created_at"]
    )
    op.create_index(
        "ix_investigation_findings_allegation", "investigation_findings", ["allegation_id"]
    )
    op.create_table(
        "finding_evidence",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer()),
        sa.Column("relevance", sa.String(20), nullable=False, server_default="supports"),
        sa.Column("note", sa.Text()),
        sa.Column("added_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_finding_evidence_finding_id", "finding_evidence", ["finding_id"])
    op.create_index("ix_finding_evidence_finding", "finding_evidence", ["finding_id", "created_at"])
    op.create_index("ix_finding_evidence_version", "finding_evidence", ["document_version_id"])
    op.create_table(
        "finding_reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(30), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("corrected_text", sa.Text()),
        sa.Column("bound_finding_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("bound_hash", sa.String(64), nullable=False),
        sa.Column("reviewer_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_finding_reviews_finding_id", "finding_reviews", ["finding_id"])
    op.create_index("ix_finding_reviews_finding", "finding_reviews", ["finding_id", "created_at"])
    op.create_table(
        "evidence_bundles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("regime", sa.String(20), nullable=False, server_default="gst"),
        sa.Column(
            "transaction_reference", sa.String(120), nullable=False, server_default=""
        ),
        sa.Column("transaction_date", sa.DateTime(timezone=True)),
        sa.Column("narrative", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_evidence_bundles_matter_id", "evidence_bundles", ["matter_id"])
    op.create_index("ix_evidence_bundles_matter", "evidence_bundles", ["matter_id", "created_at"])
    op.create_table(
        "evidence_bundle_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "bundle_id",
            sa.String(36),
            sa.ForeignKey("evidence_bundles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer()),
        sa.Column("item_type", sa.String(60), nullable=False),
        sa.Column("occurred_on", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text()),
        sa.Column("added_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_evidence_bundle_items_bundle_id", "evidence_bundle_items", ["bundle_id"])
    op.create_index(
        "ix_evidence_bundle_items_bundle", "evidence_bundle_items", ["bundle_id", "occurred_on"]
    )


def downgrade() -> None:
    op.drop_index("ix_evidence_bundle_items_bundle", table_name="evidence_bundle_items")
    op.drop_index("ix_evidence_bundle_items_bundle_id", table_name="evidence_bundle_items")
    op.drop_table("evidence_bundle_items")
    op.drop_index("ix_evidence_bundles_matter", table_name="evidence_bundles")
    op.drop_index("ix_evidence_bundles_matter_id", table_name="evidence_bundles")
    op.drop_table("evidence_bundles")
    op.drop_index("ix_finding_reviews_finding", table_name="finding_reviews")
    op.drop_index("ix_finding_reviews_finding_id", table_name="finding_reviews")
    op.drop_table("finding_reviews")
    op.drop_index("ix_finding_evidence_finding", table_name="finding_evidence")
    op.drop_index("ix_finding_evidence_version", table_name="finding_evidence")
    op.drop_index("ix_finding_evidence_finding_id", table_name="finding_evidence")
    op.drop_table("finding_evidence")
    op.drop_index("ix_investigation_findings_allegation", table_name="investigation_findings")
    op.drop_index("ix_investigation_findings_matter", table_name="investigation_findings")
    op.drop_index("ix_investigation_findings_matter_id", table_name="investigation_findings")
    op.drop_table("investigation_findings")
    op.drop_index("ix_matter_allegations_matter", table_name="matter_allegations")
    op.drop_index("ix_matter_allegations_matter_id", table_name="matter_allegations")
    op.drop_table("matter_allegations")
