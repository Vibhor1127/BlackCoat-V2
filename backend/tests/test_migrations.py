"""Verify that Alembic migrations build exactly the schema the models declare."""

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from blackcoat.models import Base
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Connection

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = {
    "users",
    "user_sessions",
    "matters",
    "matter_memberships",
    "documents",
    "document_versions",
    "audit_events",
    "document_approvals",
    "document_pages",
    "processing_jobs",
    "legal_sources",
    "legal_source_versions",
    "legal_passages",
    "legal_version_reviews",
    "legal_passage_reviews",
    "matter_stage_transitions",
    "matter_checklist_items",
    "matter_workflow_approvals",
    "interview_sessions",
    "interview_questions",
    "interview_statements",
    "statement_evidence",
    "remedy_assessments",
    "delay_condonation_records",
    "pre_deposit_records",
    "draft_section_locks",
    "draft_paragraph_reviews",
    "hybrid_generation_runs",
}


def alembic_config(connection: Connection) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["connection"] = connection
    return cfg


def test_upgrade_matches_models_and_downgrade_is_clean(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'migration-check.db'}")
    with engine.begin() as connection:
        cfg = alembic_config(connection)
        command.upgrade(cfg, "head")

        tables = set(inspect(connection).get_table_names())
        assert EXPECTED_TABLES <= tables

        context = MigrationContext.configure(connection, opts={"compare_type": False})
        assert compare_metadata(context, Base.metadata) == []

        command.downgrade(cfg, "base")
        remaining = set(inspect(connection).get_table_names())
        assert remaining <= {"alembic_version"}
    engine.dispose()
