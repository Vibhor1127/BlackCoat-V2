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
EXPECTED_TABLES = {"users", "user_sessions", "matters", "matter_memberships"}


def alembic_config(connection: Connection) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["connection"] = connection
    return cfg


def test_upgrade_matches_models_and_downgrade_is_clean(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'migration-check.db'}")
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "head")

        tables = set(inspect(connection).get_table_names())
        assert EXPECTED_TABLES <= tables

        # Type comparison is disabled here because SQLite reflects timezone-aware
        # DateTime columns as plain DATETIME. Type drift is a PostgreSQL CI concern.
        context = MigrationContext.configure(connection, opts={"compare_type": False})
        assert compare_metadata(context, Base.metadata) == []

        command.downgrade(alembic_config(connection), "base")
        remaining = set(inspect(connection).get_table_names())
        assert remaining <= {"alembic_version"}
    engine.dispose()
