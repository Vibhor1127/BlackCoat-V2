"""Verify Alembic migrations, constraints and drift against a real PostgreSQL database.

Usage:
    BLACKCOAT_POSTGRES_URL=postgresql+psycopg://postgres@127.0.0.1:55432/blackcoat_test \
        python scripts/verify_postgres_migrations.py

The script is read-only apart from the schema it creates. It uses a throwaway database.
"""

import os
import sys

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from blackcoat.models import Base
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

EXPECTED_TABLES = {
    "users",
    "user_sessions",
    "matters",
    "matter_memberships",
    "documents",
    "document_versions",
    "document_approvals",
    "document_pages",
    "processing_jobs",
    "audit_events",
}


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def main() -> int:
    url = os.environ.get("BLACKCOAT_POSTGRES_URL")
    if not url:
        print("BLACKCOAT_POSTGRES_URL is required")
        return 2
    config = Config("alembic.ini")
    config.set_main_option("script_location", "migrations")
    engine = create_engine(url)

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        tables = set(inspect(connection).get_table_names())
        missing = EXPECTED_TABLES - tables
        if missing:
            fail(f"missing tables after upgrade: {sorted(missing)}")
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata
        )
        if diff:
            fail(f"schema drift: {diff}")
        print(f"upgrade ok: {len(EXPECTED_TABLES)} tables, no drift")

        command.downgrade(config, "base")
        remaining = set(inspect(connection).get_table_names()) - {"alembic_version"}
        if remaining:
            fail(f"tables left after downgrade: {sorted(remaining)}")
        print("downgrade to base ok")

        command.upgrade(config, "head")
        print("second upgrade ok")

        names = {
            constraint["name"]
            for table in ("document_approvals", "document_pages", "processing_jobs")
            for constraint in inspect(connection).get_unique_constraints(table)
        }
        for expected in (
            "uq_document_approval_reviewer",
            "uq_document_page_number",
            "uq_processing_job_version_type",
        ):
            if expected not in names:
                fail(f"missing unique constraint {expected}")

        indexes = {
            index["name"]
            for table in ("document_approvals", "document_pages", "processing_jobs")
            for index in inspect(connection).get_indexes(table)
        }
        for expected in (
            "ix_document_approvals_document_created",
            "ix_document_pages_version_page",
            "ix_processing_jobs_state_available",
        ):
            if expected not in indexes:
                fail(f"missing index {expected}")
        print("constraints and indexes ok")

    seed_statements = [
        "delete from processing_jobs",
        "delete from document_pages",
        "delete from document_approvals",
        "delete from document_versions",
        "delete from documents",
        "delete from matters",
        "delete from users",
        "insert into users (id, email, display_name, password_hash, role, active,"
        " failed_login_attempts, created_at)"
        " values ('u1', 'a@example.test', 'A', 'x', 'staff', true, 0, now())",
        "insert into matters (id, reference, title, jurisdiction, active, created_at)"
        " values ('m1', 'PG-1', 'Postgres check', 'UP GST', true, now())",
        "insert into documents (id, matter_id, title, created_by_id, created_at)"
        " values ('d1', 'm1', 'Doc', 'u1', now())",
        "insert into document_versions (id, document_id, version_number, original_filename,"
        " media_type, size_bytes, sha256, storage_key, processing_state, uploaded_by_id,"
        f" created_at) values ('v1', 'd1', 1, 'a.pdf', 'application/pdf', 10, '{'a' * 64}',"
        " 'k1', 'available', 'u1', now())",
        "insert into document_approvals (id, document_id, version_id, version_number,"
        " approver_user_id, decision, note, created_at)"
        " values ('a1', 'd1', 'v1', 1, 'u1', 'approved', null, now())",
        "insert into document_pages (id, version_id, page_number, text, char_count,"
        " extractor, created_at) values ('p1', 'v1', 1, 'text', 4, 'pdfplumber', now())",
        "insert into document_versions (id, document_id, version_number, original_filename,"
        " media_type, size_bytes, sha256, storage_key, processing_state, uploaded_by_id,"
        f" created_at) values ('v2', 'd1', 2, 'b.pdf', 'application/pdf', 10, '{'b' * 64}',"
        " 'k2', 'quarantined', 'u1', now())",
        "insert into processing_jobs (id, version_id, job_type, state, attempts, max_attempts,"
        " available_at, lease_expires_at, worker_id, last_error, created_at, updated_at)"
        " values ('j1', 'v1', 'document.process', 'pending', 0, 5, now() - interval '1 minute',"
        " null, null, null, now(), now())",
        "insert into processing_jobs (id, version_id, job_type, state, attempts, max_attempts,"
        " available_at, lease_expires_at, worker_id, last_error, created_at, updated_at)"
        " values ('j2', 'v2', 'document.process', 'pending', 0, 5, now() - interval '1 minute',"
        " null, null, null, now(), now())",
    ]
    with engine.begin() as connection:
        for statement in seed_statements:
            connection.execute(text(statement))
    print("seed rows inserted")

    negative_checks = [
        (
            "duplicate reviewer decision rejected by the database",
            "insert into document_approvals (id, document_id, version_id, version_number,"
            " approver_user_id, decision, note, created_at)"
            " values ('a2', 'd1', 'v1', 2, 'u1', 'rejected', null, now())",
        ),
        (
            "duplicate page number rejected by the database",
            "insert into document_pages (id, version_id, page_number, text, char_count,"
            " extractor, created_at) values ('p2', 'v1', 1, 'dup', 3, 'pdfplumber', now())",
        ),
        (
            "foreign key enforcement verified",
            "insert into document_pages (id, version_id, page_number, text, char_count,"
            " extractor, created_at)"
            " values ('p3', 'missing-version', 1, 'x', 1, 'pdfplumber', now())",
        ),
        (
            "duplicate processing job rejected by the database",
            "insert into processing_jobs (id, version_id, job_type, state, attempts,"
            " max_attempts, available_at, lease_expires_at, worker_id, last_error,"
            " created_at, updated_at) values ('j3', 'v1', 'document.process', 'pending',"
            " 0, 5, now(), null, null, null, now(), now())",
        ),
    ]
    for message, statement in negative_checks:
        try:
            with engine.begin() as connection:
                connection.execute(text(statement))
        except IntegrityError:
            print(message)
        else:
            fail(f"constraint not enforced: {message}")

    # Two workers must never claim the same row. The first transaction holds a
    # row lock; the second statement must skip it and take the other job.
    claim = text(
        "select id from processing_jobs where state = 'pending' "
        "order by available_at, created_at limit 1 for update skip locked"
    )
    with engine.connect() as first, engine.connect() as second:
        first_tx = first.begin()
        second_tx = second.begin()
        try:
            first_claim = first.execute(claim).scalar()
            second_claim = second.execute(claim).scalar()
        finally:
            second_tx.rollback()
            first_tx.rollback()
    if first_claim is None or second_claim is None or first_claim == second_claim:
        fail(f"atomic job claim failed: {first_claim!r} and {second_claim!r}")
    print(f"concurrent job claims returned different rows: {first_claim}, {second_claim}")

    engine.dispose()
    print("POSTGRES VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
