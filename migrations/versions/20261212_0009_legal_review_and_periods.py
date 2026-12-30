"""Add legal period fields, applicability state and professional review records.

Revision ID: 20261212_0009
Revises: 20261212_0008
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0009"
down_revision = "20261212_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("legal_source_versions", sa.Column("published_at", sa.DateTime(timezone=True)))
    op.add_column("legal_source_versions", sa.Column("amended_at", sa.DateTime(timezone=True)))
    op.add_column(
        "legal_source_versions",
        sa.Column("version_status", sa.String(20), nullable=False, server_default="current"),
    )
    op.add_column(
        "legal_source_versions", sa.Column("superseded_by_id", sa.String(36), nullable=True)
    )
    op.add_column(
        "legal_source_versions", sa.Column("reviewed_by_id", sa.String(36), nullable=True)
    )
    op.add_column("legal_source_versions", sa.Column("reviewed_at", sa.DateTime(timezone=True)))
    op.add_column("legal_source_versions", sa.Column("review_note", sa.Text()))
    op.add_column("legal_source_versions", sa.Column("correction_reason", sa.Text()))
    with op.batch_alter_table("legal_source_versions") as batch:
        batch.create_foreign_key(
            "fk_legal_version_superseded_by",
            "legal_source_versions",
            ["superseded_by_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_legal_version_reviewed_by",
            "users",
            ["reviewed_by_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.add_column(
        "legal_passages",
        sa.Column("source_authenticated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "legal_passages",
        sa.Column(
            "extraction_state",
            sa.String(30),
            nullable=False,
            server_default="machine_extracted",
        ),
    )
    op.add_column(
        "legal_passages",
        sa.Column("kind", sa.String(30), nullable=False, server_default="section"),
    )
    op.add_column("legal_passages", sa.Column("section_number", sa.String(10), nullable=True))
    op.add_column("legal_passages", sa.Column("subsection_label", sa.String(20), nullable=True))
    op.add_column("legal_passages", sa.Column("schedule_label", sa.String(40), nullable=True))
    op.add_column(
        "legal_passages",
        sa.Column("review_state", sa.String(20), nullable=False, server_default="pending"),
    )
    op.add_column(
        "legal_passages",
        sa.Column("professional_reviewed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("legal_passages", sa.Column("reviewed_by_id", sa.String(36), nullable=True))
    op.add_column(
        "legal_passages", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("legal_passages", sa.Column("review_note", sa.Text()))
    op.add_column("legal_passages", sa.Column("correction_reason", sa.Text()))
    with op.batch_alter_table("legal_passages") as batch:
        batch.create_foreign_key(
            "fk_legal_passage_reviewed_by",
            "users",
            ["reviewed_by_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.execute(
        "UPDATE legal_passages SET source_authenticated = source_verified, "
        "section_number = CASE WHEN anchor LIKE 'section:%' THEN substr(anchor, 9) END"
    )
    op.create_index(
        "ix_legal_passages_review_state",
        "legal_passages",
        ["review_state", "professional_reviewed"],
    )

    op.create_table(
        "legal_version_reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_version_id", sa.String(36), nullable=False),
        sa.Column("reviewer_user_id", sa.String(36), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reviewed_sha256", sa.String(64), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("correction_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_version_id"], ["legal_source_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.id"]),
    )
    op.create_index(
        "ix_legal_version_reviews_source_version_id",
        "legal_version_reviews",
        ["source_version_id"],
    )
    op.create_index(
        "ix_legal_version_reviews_version",
        "legal_version_reviews",
        ["source_version_id", "created_at"],
    )

    op.create_table(
        "legal_passage_reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("passage_id", sa.String(36), nullable=False),
        sa.Column("reviewer_user_id", sa.String(36), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("correction_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["passage_id"], ["legal_passages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.id"]),
    )
    op.create_index("ix_legal_passage_reviews_passage_id", "legal_passage_reviews", ["passage_id"])
    op.create_index(
        "ix_legal_passage_reviews_passage",
        "legal_passage_reviews",
        ["passage_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("legal_passage_reviews")
    op.drop_table("legal_version_reviews")
    op.drop_index("ix_legal_passages_review_state", table_name="legal_passages")
    with op.batch_alter_table("legal_passages") as batch:
        batch.drop_constraint("fk_legal_passage_reviewed_by", type_="foreignkey")
        for column in (
            "correction_reason",
            "review_note",
            "reviewed_at",
            "reviewed_by_id",
            "professional_reviewed",
            "review_state",
            "schedule_label",
            "subsection_label",
            "section_number",
            "kind",
            "extraction_state",
            "source_authenticated",
        ):
            batch.drop_column(column)
    with op.batch_alter_table("legal_source_versions") as batch:
        batch.drop_constraint("fk_legal_version_reviewed_by", type_="foreignkey")
        batch.drop_constraint("fk_legal_version_superseded_by", type_="foreignkey")
        for column in (
            "correction_reason",
            "review_note",
            "reviewed_at",
            "reviewed_by_id",
            "superseded_by_id",
            "version_status",
            "amended_at",
            "published_at",
        ):
            batch.drop_column(column)
