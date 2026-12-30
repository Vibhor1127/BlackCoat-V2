"""Add the governed legal source registry, immutable versions and passages.

Revision ID: 20261212_0008
Revises: 20261212_0007
"""

import sqlalchemy as sa
from alembic import op

revision = "20261212_0008"
down_revision = "20261212_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "legal_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_key", sa.String(160), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("short_title", sa.String(240), nullable=False),
        sa.Column("issuing_authority", sa.String(240), nullable=False),
        sa.Column("jurisdiction", sa.String(120), nullable=False),
        sa.Column("citation", sa.String(500), nullable=False),
        sa.Column("citation_key", sa.String(64), nullable=False),
        sa.Column("canonical_url", sa.String(1000), nullable=False),
        sa.Column("license_status", sa.String(40), nullable=False),
        sa.Column("reuse_allowed", sa.Boolean(), nullable=False),
        sa.Column("verification_state", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_key", name="uq_legal_source_key"),
        sa.UniqueConstraint("source_type", "citation_key", name="uq_legal_source_citation"),
    )
    op.create_index("ix_legal_sources_authority", "legal_sources", ["issuing_authority"])

    op.create_table(
        "legal_source_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("version_label", sa.String(160), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=True),
        sa.Column("media_type", sa.String(160), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("source_url", sa.String(1000), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acquisition_method", sa.String(60), nullable=False),
        sa.Column("verification_state", sa.String(40), nullable=False),
        sa.Column("professional_review_state", sa.String(40), nullable=False),
        sa.Column("supersedes_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["legal_sources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["supersedes_id"], ["legal_source_versions.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint("source_id", "version_label", name="uq_legal_version_label"),
        sa.UniqueConstraint("source_id", "sha256", name="uq_legal_version_hash"),
    )
    op.create_index("ix_legal_source_versions_source_id", "legal_source_versions", ["source_id"])
    op.create_index(
        "ix_legal_versions_source_retrieved",
        "legal_source_versions",
        ["source_id", "retrieved_at"],
    )

    op.create_table(
        "legal_passages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_version_id", sa.String(36), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("paragraph_number", sa.Integer(), nullable=False),
        sa.Column("anchor", sa.String(240), nullable=False),
        sa.Column("citation", sa.String(500), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("source_verified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_version_id"], ["legal_source_versions.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "source_version_id", "page_number", "paragraph_number", name="uq_legal_passage_position"
        ),
    )
    op.create_index(
        "ix_legal_passages_source_version_id", "legal_passages", ["source_version_id"]
    )
    op.create_index(
        "ix_legal_passages_version_page", "legal_passages", ["source_version_id", "page_number"]
    )
    op.create_index(
        "ix_legal_passages_anchor", "legal_passages", ["source_version_id", "anchor"]
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX ix_legal_passages_fts ON legal_passages "
            "USING gin (to_tsvector('english', text))"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_legal_passages_fts")
    op.drop_table("legal_passages")
    op.drop_table("legal_source_versions")
    op.drop_table("legal_sources")
