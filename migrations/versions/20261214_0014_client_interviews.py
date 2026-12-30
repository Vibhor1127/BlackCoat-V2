"""Add matter-scoped client interviews, immutable statements and evidence links.

Revision ID: 20261214_0014
Revises: 20261214_0013
"""

import sqlalchemy as sa
from alembic import op

revision = "20261214_0014"
down_revision = "20261214_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "interview_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("regime", sa.String(20), nullable=False, server_default="gst"),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_interview_sessions_matter_id", "interview_sessions", ["matter_id"])
    op.create_index(
        "ix_interview_sessions_matter", "interview_sessions", ["matter_id", "created_at"]
    )
    op.create_table(
        "interview_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("interview_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("session_id", "code", name="uq_interview_question_code"),
    )
    op.create_index("ix_interview_questions_session_id", "interview_questions", ["session_id"])
    op.create_index(
        "ix_interview_questions_session", "interview_questions", ["session_id", "position"]
    )
    op.create_table(
        "interview_statements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(36),
            sa.ForeignKey("matters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("interview_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("thread_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "supersedes_id",
            sa.String(36),
            sa.ForeignKey("interview_statements.id", ondelete="SET NULL"),
        ),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("authority", sa.String(40), nullable=False, server_default="client_reported_fact"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("supplied_by", sa.String(20), nullable=False, server_default="client"),
        sa.Column("recorded_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("correction_reason", sa.Text()),
        sa.Column("question_code", sa.String(80)),
        sa.Column("contradicts_thread_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("thread_id", "version", name="uq_interview_statement_version"),
    )
    op.create_index(
        "ix_interview_statements_matter_id", "interview_statements", ["matter_id"]
    )
    op.create_index(
        "ix_interview_statements_session_id", "interview_statements", ["session_id"]
    )
    op.create_index("ix_interview_statements_thread_id", "interview_statements", ["thread_id"])
    op.create_index(
        "ix_interview_statements_session", "interview_statements", ["session_id", "created_at"]
    )
    op.create_table(
        "statement_evidence",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "statement_id",
            sa.String(36),
            sa.ForeignKey("interview_statements.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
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
    op.create_index(
        "ix_statement_evidence_statement_id", "statement_evidence", ["statement_id"]
    )
    op.create_index(
        "ix_statement_evidence_version", "statement_evidence", ["document_version_id"]
    )
    op.create_index(
        "ix_statement_evidence_statement", "statement_evidence", ["statement_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_statement_evidence_statement", table_name="statement_evidence")
    op.drop_index("ix_statement_evidence_version", table_name="statement_evidence")
    op.drop_index("ix_statement_evidence_statement_id", table_name="statement_evidence")
    op.drop_table("statement_evidence")
    op.drop_index("ix_interview_statements_session", table_name="interview_statements")
    op.drop_index("ix_interview_statements_thread_id", table_name="interview_statements")
    op.drop_index("ix_interview_statements_session_id", table_name="interview_statements")
    op.drop_index("ix_interview_statements_matter_id", table_name="interview_statements")
    op.drop_table("interview_statements")
    op.drop_index("ix_interview_questions_session", table_name="interview_questions")
    op.drop_index("ix_interview_questions_session_id", table_name="interview_questions")
    op.drop_table("interview_questions")
    op.drop_index("ix_interview_sessions_matter", table_name="interview_sessions")
    op.drop_index("ix_interview_sessions_matter_id", table_name="interview_sessions")
    op.drop_table("interview_sessions")
