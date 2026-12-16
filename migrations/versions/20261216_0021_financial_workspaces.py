"""Income Tax runs, import batches, model configuration and learning examples.

Revision ID: 20261216_0021
Revises: 20261215_0020
"""

import sqlalchemy as sa
from alembic import op

revision = "20261216_0021"
down_revision = "20261215_0020"
branch_labels = None
depends_on = None


def _id(name: str = "id") -> sa.Column:
    return sa.Column(name, sa.String(length=36), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "income_tax_runs",
        _id(),
        sa.Column("matter_id", sa.String(36), sa.ForeignKey("matters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("financial_year", sa.String(20), nullable=False),
        sa.Column("assessment_year", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("input_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_income_tax_runs_matter", "income_tax_runs", ["matter_id", "created_at"])
    op.create_table(
        "income_tax_notes",
        _id(),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("income_tax_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("matter_id", sa.String(36), sa.ForeignKey("matters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", sa.String(80), nullable=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("decision", sa.String(60), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("author_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_income_tax_notes_run", "income_tax_notes", ["run_id", "created_at"])
    op.create_index("ix_income_tax_notes_run_id", "income_tax_notes", ["run_id"])
    op.create_table(
        "financial_import_batches",
        _id(),
        sa.Column("matter_id", sa.String(36), sa.ForeignKey("matters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("adapter", sa.String(60), nullable=False),
        sa.Column("original_filename", sa.String(300), nullable=False),
        sa.Column("media_type", sa.String(120), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("mapping_json", sa.Text(), nullable=False),
        sa.Column("preview_json", sa.Text(), nullable=False),
        sa.Column("confirmed_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_financial_import_batches_matter", "financial_import_batches", ["matter_id", "created_at"])
    op.create_table(
        "model_configurations",
        _id(),
        sa.Column("provider", sa.String(40), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("emergency_disabled", sa.Boolean(), nullable=False),
        sa.Column("approved_model", sa.String(200), nullable=False),
        sa.Column("model_revision", sa.String(120), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("embedding_dimensions", sa.Integer(), nullable=True),
        sa.Column("max_prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("max_monthly_tokens", sa.Integer(), nullable=False),
        sa.Column("max_estimated_cost_usd", sa.String(30), nullable=False),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False),
        sa.Column("updated_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "learning_examples",
        _id(),
        sa.Column("matter_id", sa.String(36), sa.ForeignKey("matters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("regime", sa.String(30), nullable=False),
        sa.Column("subject_type", sa.String(40), nullable=False),
        sa.Column("subject_reference", sa.String(120), nullable=False),
        sa.Column("original_financial_classification", sa.String(120), nullable=False),
        sa.Column("original_factual_interpretation", sa.Text(), nullable=False),
        sa.Column("original_ai_suggestion", sa.Text(), nullable=False),
        sa.Column("staff_correction", sa.Text(), nullable=False),
        sa.Column("advocate_correction", sa.Text(), nullable=False),
        sa.Column("correction_reason", sa.Text(), nullable=False),
        sa.Column("supporting_evidence", sa.Text(), nullable=False),
        sa.Column("applicable_law", sa.Text(), nullable=False),
        sa.Column("accepted_argument", sa.Boolean(), nullable=True),
        sa.Column("rejected_argument", sa.Boolean(), nullable=True),
        sa.Column("correctness_kind", sa.String(40), nullable=False),
        sa.Column("training_eligible", sa.Boolean(), nullable=False),
        sa.Column("data_authorization", sa.Boolean(), nullable=False),
        sa.Column("data_authorization_note", sa.String(500), nullable=False),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_learning_examples_matter", "learning_examples", ["matter_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_learning_examples_matter", table_name="learning_examples")
    op.drop_table("learning_examples")
    op.drop_table("model_configurations")
    op.drop_index("ix_financial_import_batches_matter", table_name="financial_import_batches")
    op.drop_table("financial_import_batches")
    op.drop_index("ix_income_tax_notes_run_id", table_name="income_tax_notes")
    op.drop_index("ix_income_tax_notes_run", table_name="income_tax_notes")
    op.drop_table("income_tax_notes")
    op.drop_index("ix_income_tax_runs_matter", table_name="income_tax_runs")
    op.drop_table("income_tax_runs")
