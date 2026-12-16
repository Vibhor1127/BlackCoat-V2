"""Investigation report reviews, governed drafting and annexure metadata.

Revision ID: 20261216_0022
Revises: 20261216_0021
"""

import sqlalchemy as sa
from alembic import op

revision = "20261216_0022"
down_revision = "20261216_0021"
branch_labels = None
depends_on = None


def _id(name: str = "id") -> sa.Column:
    return sa.Column(name, sa.String(length=36), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "investigation_report_reviews",
        _id(),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("report_sha256", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("section_key", sa.String(80), nullable=False),
        sa.Column(
            "finding_id",
            sa.String(36),
            sa.ForeignKey("investigation_findings.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decision", sa.String(30), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("author_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_report_reviews_matter", "investigation_report_reviews", ["matter_id", "created_at"]
    )
    op.create_index(
        "ix_investigation_report_reviews_matter_id",
        "investigation_report_reviews",
        ["matter_id"],
    )

    op.create_table(
        "draft_documents",
        _id(),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("draft_type", sa.String(60), nullable=False),
        sa.Column("template_label", sa.String(200), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("current_revision_number", sa.Integer(), nullable=False),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_draft_documents_matter", "draft_documents", ["matter_id", "created_at"])
    op.create_index("ix_draft_documents_matter_id", "draft_documents", ["matter_id"])

    op.create_table(
        "draft_revisions",
        _id(),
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
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("template_key", sa.String(60), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("source_snapshot_json", sa.Text(), nullable=False),
        sa.Column("blockers_json", sa.Text(), nullable=False),
        sa.Column("warnings_json", sa.Text(), nullable=False),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "reviewed_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("draft_id", "revision_number", name="uq_draft_revision_number"),
    )
    op.create_index("ix_draft_revisions_draft", "draft_revisions", ["draft_id", "created_at"])
    op.create_index("ix_draft_revisions_draft_id", "draft_revisions", ["draft_id"])

    op.create_table(
        "draft_paragraphs",
        _id(),
        sa.Column(
            "revision_id",
            sa.String(36),
            sa.ForeignKey("draft_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("section_key", sa.String(60), nullable=False),
        sa.Column("section_title", sa.String(200), nullable=False),
        sa.Column("heading", sa.String(200), nullable=False),
        sa.Column("chain_step", sa.String(40), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("finding_ids_json", sa.Text(), nullable=False),
        sa.Column("evidence_links_json", sa.Text(), nullable=False),
        sa.Column("authority_link_ids_json", sa.Text(), nullable=False),
        sa.Column("blocked", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_draft_paragraphs_revision", "draft_paragraphs", ["revision_id", "position"])
    op.create_index("ix_draft_paragraphs_revision_id", "draft_paragraphs", ["revision_id"])

    op.create_table(
        "draft_comments",
        _id(),
        sa.Column(
            "draft_id",
            sa.String(36),
            sa.ForeignKey("draft_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "revision_id",
            sa.String(36),
            sa.ForeignKey("draft_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "paragraph_id",
            sa.String(36),
            sa.ForeignKey("draft_paragraphs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("author_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_draft_comments_revision", "draft_comments", ["revision_id", "created_at"])
    op.create_index("ix_draft_comments_draft_id", "draft_comments", ["draft_id"])
    op.create_index("ix_draft_comments_revision_id", "draft_comments", ["revision_id"])

    with op.batch_alter_table("evidence_bundles") as batch:
        batch.add_column(
            sa.Column("reviewer_decision", sa.String(30), server_default="pending", nullable=False)
        )
        batch.add_column(sa.Column("reviewer_note", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column("missing_documents_json", sa.Text(), server_default="[]", nullable=False)
        )
        batch.add_column(
            sa.Column("contradictions_json", sa.Text(), server_default="[]", nullable=False)
        )
        batch.add_column(
            sa.Column(
                "reviewed_by_id",
                sa.String(36),
                sa.ForeignKey(
                    "users.id",
                    name="fk_evidence_bundles_reviewed_by_id_users",
                    ondelete="SET NULL",
                ),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("evidence_bundle_items") as batch:
        batch.add_column(
            sa.Column(
                "authority_level",
                sa.String(40),
                server_default="staff_listed",
                nullable=False,
            )
        )

    for _column, definition in (
        (
            "learning_category",
            sa.Column(
                "learning_category",
                sa.String(40),
                server_default="professional_preference",
                nullable=False,
            ),
        ),
        (
            "staff_preliminary_finding",
            sa.Column("staff_preliminary_finding", sa.Text(), server_default="", nullable=False),
        ),
        (
            "missing_evidentiary_link",
            sa.Column("missing_evidentiary_link", sa.Text(), server_default="", nullable=False),
        ),
        (
            "structure_improvement",
            sa.Column("structure_improvement", sa.Text(), server_default="", nullable=False),
        ),
        (
            "citation_error",
            sa.Column("citation_error", sa.Text(), server_default="", nullable=False),
        ),
        (
            "reasoning_improvement",
            sa.Column("reasoning_improvement", sa.Text(), server_default="", nullable=False),
        ),
        (
            "professional_preference",
            sa.Column("professional_preference", sa.Text(), server_default="", nullable=False),
        ),
        (
            "counterargument_note",
            sa.Column("counterargument_note", sa.Text(), server_default="", nullable=False),
        ),
        (
            "anonymized",
            sa.Column("anonymized", sa.Boolean(), server_default=sa.false(), nullable=False),
        ),
        (
            "example_version",
            sa.Column("example_version", sa.Integer(), server_default="1", nullable=False),
        ),
    ):
        op.add_column("learning_examples", definition)


def downgrade() -> None:
    for column in (
        "example_version",
        "anonymized",
        "counterargument_note",
        "professional_preference",
        "reasoning_improvement",
        "citation_error",
        "structure_improvement",
        "missing_evidentiary_link",
        "staff_preliminary_finding",
        "learning_category",
    ):
        op.drop_column("learning_examples", column)
    with op.batch_alter_table("evidence_bundle_items") as batch:
        batch.drop_column("authority_level")
    with op.batch_alter_table("evidence_bundles") as batch:
        for column in (
            "reviewed_at",
            "reviewed_by_id",
            "contradictions_json",
            "missing_documents_json",
            "reviewer_note",
            "reviewer_decision",
        ):
            batch.drop_column(column)
    op.drop_table("draft_comments")
    op.drop_table("draft_paragraphs")
    op.drop_table("draft_revisions")
    op.drop_table("draft_documents")
    op.drop_table("investigation_report_reviews")
