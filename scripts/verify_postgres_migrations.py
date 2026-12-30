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
from sqlalchemy.engine import make_url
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
    "legal_sources",
    "legal_source_versions",
    "legal_passages",
    "legal_version_reviews",
    "legal_passage_reviews",
    "audit_events",
    "matter_stage_transitions",
    "matter_checklist_items",
    "matter_workflow_approvals",
    "interview_sessions",
    "interview_questions",
    "interview_statements",
    "statement_evidence",
    "matter_allegations",
    "investigation_findings",
    "finding_evidence",
    "finding_reviews",
    "evidence_bundles",
    "evidence_bundle_items",
    "approval_dependencies",
    "legal_authority_links",
    "authority_assessments",
    "legal_conditions",
    "legal_arguments",
    "validity_checks",
    "judicial_decisions",
    "decision_treatments",
    "ground_details",
    "ground_remedy_links",
    "reconciliation_items",
    "gst_reconciliation_runs",
    "gst_reconciliation_notes",
    "income_tax_runs",
    "income_tax_notes",
    "financial_import_batches",
    "model_configurations",
    "learning_examples",
    "investigation_report_reviews",
    "draft_documents",
    "draft_revisions",
    "draft_paragraphs",
    "draft_comments",
    "privacy_placeholder_mappings",
    "professional_evaluations",
    "matter_retention_policies",
    "remedy_assessments",
    "delay_condonation_records",
    "pre_deposit_records",
    "draft_section_locks",
    "draft_paragraph_reviews",
    "hybrid_generation_runs",
}


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def main() -> int:
    url = os.environ.get("BLACKCOAT_POSTGRES_URL")
    if not url:
        print("BLACKCOAT_POSTGRES_URL is required")
        return 2
    database = (make_url(url).database or "").lower()
    allow_override = os.environ.get("BLACKCOAT_POSTGRES_ALLOW_NON_TEST_DATABASE") == "1"
    if "test" not in database and not allow_override:
        fail(
            "Refusing to reset a non-test PostgreSQL database. Use a database name "
            "containing 'test' or set BLACKCOAT_POSTGRES_ALLOW_NON_TEST_DATABASE=1 "
            "for an explicitly disposable database."
        )
    config = Config("alembic.ini")
    config.set_main_option("script_location", "migrations")
    engine = create_engine(url)

    # Start from a clean schema so repeated verification is deterministic even
    # after an interrupted run or a concurrency test session.
    with engine.begin() as reset:
        reset.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        reset.execute(text("CREATE SCHEMA public"))
        reset.execute(text("GRANT ALL ON SCHEMA public TO CURRENT_USER"))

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
        # The FTS GIN index is intentionally PostgreSQL-only and has no
        # portable SQLAlchemy metadata counterpart.
        # The stored search vector, its GIN index and the pgvector embedding
        # table are PostgreSQL-only and have no portable metadata counterpart.
        ignored_indexes = {"ix_legal_passages_search_vector", "ix_legal_passages_fts"}

        def _is_generated(item: object) -> bool:
            if not isinstance(item, tuple):
                return False
            operation = item[0]
            names = {getattr(part, "name", None) for part in item[1:] if part is not None}
            if operation == "remove_column" and "search_vector" in names:
                return True
            if operation == "remove_index" and names & ignored_indexes:
                return True
            return operation == "remove_table" and any(
                name is not None and name.startswith("legal_passage_embeddings")
                for name in names
            )

        diff = [item for item in diff if not _is_generated(item)]
        if diff:
            fail(f"schema drift: {diff}")
        print(f"upgrade ok: {len(EXPECTED_TABLES)} tables, no drift")
        vector_available = connection.execute(
            text("select 1 from pg_available_extensions where name = 'vector'")
        ).scalar()
        print(f"pgvector extension available: {vector_available is not None}")

        command.downgrade(config, "base")
        remaining = set(inspect(connection).get_table_names()) - {"alembic_version"}
        if remaining:
            fail(f"tables left after downgrade: {sorted(remaining)}")
        print("downgrade to base ok")

        command.upgrade(config, "head")
        print("second upgrade ok")

        # Upgrade from the previous application checkpoint (0020) with existing data.
        command.downgrade(config, "20261215_0020")
        connection.execute(
            text(
                "insert into matters (id, reference, title, jurisdiction, active, stage, "
                "created_at) values ('upgrade-m1', 'UPGRADE-1', 'Upgrade checkpoint', "
                "'India', true, 'notice_received', now())"
            )
        )
        command.upgrade(config, "head")
        preserved = connection.execute(
            text("select count(*) from matters where id = 'upgrade-m1'")
        ).scalar()
        if preserved != 1:
            fail("upgrade from 0020 did not preserve existing rows")
        version = connection.execute(text("select version_num from alembic_version")).scalar()
        if version != "20261219_0028":
            fail(f"unexpected single head after upgrade: {version}")
        matter_columns = {
            column["name"] for column in inspect(connection).get_columns("matters")
        }
        for expected in (
            "data_classification_basis",
            "data_classification_approved_by_id",
            "data_classification_approved_at",
        ):
            if expected not in matter_columns:
                fail(f"missing matter classification provenance column {expected}")
        user_columns = {column["name"] for column in inspect(connection).get_columns("users")}
        for expected in ("mfa_enabled", "mfa_secret_encrypted", "mfa_confirmed_at"):
            if expected not in user_columns:
                fail(f"missing users.{expected}")
        audit_columns = {
            column["name"] for column in inspect(connection).get_columns("audit_events")
        }
        for expected in ("previous_hash", "entry_hash"):
            if expected not in audit_columns:
                fail(f"missing audit_events.{expected}")
        passage_columns = {
            column["name"] for column in inspect(connection).get_columns("legal_passages")
        }
        for expected in ("original_text", "original_text_sha256"):
            if expected not in passage_columns:
                fail(f"missing legal_passages.{expected}")
        for expected in ("professional_evaluations", "matter_retention_policies"):
            if expected not in set(inspect(connection).get_table_names()):
                fail(f"table {expected} missing after upgrade")
        print("evaluation, audit chain, MFA, retention and correction columns ok")
        upgraded_class = connection.execute(
            text("select data_classification from matters where id = 'upgrade-m1'")
        ).scalar()
        if upgraded_class != "confidential_client":
            fail(f"existing matter classification was not fail-closed: {upgraded_class}")
        for table in (
            "income_tax_runs",
            "income_tax_notes",
            "financial_import_batches",
            "model_configurations",
            "learning_examples",
            "investigation_report_reviews",
            "draft_documents",
            "draft_revisions",
            "draft_paragraphs",
            "draft_comments",
        ):
            if table not in set(inspect(connection).get_table_names()):
                fail(f"table {table} missing after upgrade from 0020")
        print("upgrade from 0020 with existing data ok; single head 20261219_0028")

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

        page_columns = {
            column["name"] for column in inspect(connection).get_columns("document_pages")
        }
        for expected in ("extraction_method", "ocr_confidence", "uncertain", "verified"):
            if expected not in page_columns:
                fail(f"missing OCR column {expected}")
        job_columns = {
            column["name"] for column in inspect(connection).get_columns("processing_jobs")
        }
        if "fence" not in job_columns:
            fail("missing processing_jobs.fence")
        print("OCR provenance and worker fence columns ok")

        version_columns = {
            column["name"] for column in inspect(connection).get_columns("legal_source_versions")
        }
        for expected in (
            "published_at",
            "amended_at",
            "version_status",
            "superseded_by_id",
            "reviewed_by_id",
            "reviewed_at",
            "review_note",
            "correction_reason",
        ):
            if expected not in version_columns:
                fail(f"missing legal_source_versions.{expected}")
        passage_columns = {
            column["name"] for column in inspect(connection).get_columns("legal_passages")
        }
        for expected in (
            "source_authenticated",
            "extraction_state",
            "search_vector",
            "kind",
            "section_number",
            "subsection_label",
            "schedule_label",
            "review_state",
            "professional_reviewed",
            "reviewed_by_id",
            "reviewed_at",
            "review_note",
            "correction_reason",
        ):
            if expected not in passage_columns:
                fail(f"missing legal_passages.{expected}")
        review_indexes = {
            index["name"]
            for table in ("legal_passages", "legal_version_reviews", "legal_passage_reviews")
            for index in inspect(connection).get_indexes(table)
        }
        for expected in (
            "ix_legal_passages_review_state",
            "ix_legal_version_reviews_version",
            "ix_legal_passage_reviews_passage",
        ):
            if expected not in review_indexes:
                fail(f"missing review index {expected}")
        print("legal period, review and provenance columns ok")

    seed_statements = [
        "delete from legal_passages",
        "delete from legal_source_versions",
        "delete from legal_sources",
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
        "insert into legal_sources (id, source_key, source_type, title, short_title,"
        " issuing_authority, jurisdiction, citation, citation_key, canonical_url,"
        " license_status, reuse_allowed, verification_state, created_at, updated_at)"
        " values ('ls1', 'test:act', 'statute', 'Test Act', 'Test Act', 'Test Authority',"
        f" 'India', 'Test Act, 2026', '{'c' * 64}', 'https://example.test',"
        " 'official_publication_review_pending', false, 'source_authentic', now(), now())",
        "insert into legal_source_versions (id, source_id, version_label, sha256, storage_key,"
        " media_type, byte_size, source_url, retrieved_at, effective_from, effective_to,"
        " acquisition_method, verification_state, professional_review_state, supersedes_id,"
        f" created_at) values ('lv1', 'ls1', 'v1', '{'d' * 64}', null,"
        " 'application/pdf', 100, 'https://example.test/act.pdf', now(), now(), null,"
        " 'official_download', 'source_authentic', 'pending', null, now())",
        "insert into legal_passages (id, source_version_id, page_number, paragraph_number,"
        " anchor, citation, text, char_count, text_sha256, source_verified, created_at)"
        " values ('lp1', 'lv1', 1, 1, 'section:9', 'Test Act, 2026, s. 9',"
        f" 'There shall be levied a tax called the central tax.', 52, '{'e' * 64}', true, now())",
        "insert into legal_source_versions (id, source_id, version_label, sha256, storage_key,"
        " media_type, byte_size, source_url, retrieved_at, effective_from, effective_to,"
        " acquisition_method, verification_state, professional_review_state, supersedes_id,"
        f" version_status, created_at) values ('lv2', 'ls1', 'v0 superseded', '{'f' * 64}', null,"
        " 'application/pdf', 100, 'https://example.test/act.pdf', now(),"
        " now() - interval '2 years', now() - interval '1 year', 'official_download',"
        " 'source_authentic', 'pending', null, 'superseded', now())",
        "insert into legal_passages (id, source_version_id, page_number, paragraph_number,"
        " anchor, citation, text, char_count, text_sha256, source_verified, created_at)"
        " values ('lp2', 'lv2', 1, 1, 'section:9', 'Test Act, 2026, s. 9',"
        f" 'There shall be levied a tax called the central tax.', 52, '{'a' * 64}', true, now())",
        "insert into legal_version_reviews (id, source_version_id, reviewer_user_id, decision,"
        " reviewed_sha256, note, correction_reason, created_at)"
        f" values ('lvr1', 'lv1', 'u1', 'approved', '{'d' * 64}', null, null, now())",
        "insert into legal_passage_reviews (id, passage_id, reviewer_user_id, decision, note,"
        " correction_reason, created_at)"
        " values ('lpr1', 'lp1', 'u1', 'accepted', null, null, now())",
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

    with engine.begin() as connection:
        fts = connection.execute(
            text(
                "select count(*) from legal_passages p join legal_source_versions v "
                "on p.source_version_id = v.id where v.version_status = 'current' and "
                "to_tsvector('english', p.text) @@ plainto_tsquery('english', 'levied')"
            )
        ).scalar()
        if fts != 1:
            fail(f"PostgreSQL full-text retrieval returned {fts} rows, expected 1")
        all_periods = connection.execute(
            text(
                "select count(*) from legal_passages where "
                "to_tsvector('english', text) @@ plainto_tsquery('english', 'levied')"
            )
        ).scalar()
        if all_periods != 2:
            fail(f"historical passages were not stored: {all_periods} rows")
        reviews = connection.execute(
            text(
                "select (select count(*) from legal_version_reviews), "
                "(select count(*) from legal_passage_reviews)"
            )
        ).one()
        if tuple(reviews) != (1, 1):
            fail(f"review records were not stored: {reviews}")
        fts_index = connection.execute(
            text(
                "select indexname from pg_indexes "
                "where indexname = 'ix_legal_passages_search_vector'"
            )
        ).scalar()
        if fts_index is None:
            fail("missing PostgreSQL full-text index ix_legal_passages_search_vector")
        generated = connection.execute(
            text(
                "select attgenerated from pg_attribute "
                "where attrelid = 'legal_passages'::regclass and attname = 'search_vector'"
            )
        ).scalar()
        if generated != "s":
            fail("legal_passages.search_vector is not a stored generated column")
    print("PostgreSQL full-text retrieval and stored GIN index ok")

    engine.dispose()
    print("POSTGRES VERIFICATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
