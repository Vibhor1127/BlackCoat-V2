"""End-to-end verification of the legal APIs against a real PostgreSQL database.

Usage:
    BLACKCOAT_POSTGRES_URL=postgresql+psycopg://postgres@127.0.0.1:55432/blackcoat_test \
        python scripts/verify_legal_api_postgres.py

The script upgrades the schema, seeds synthetic law, exercises the HTTP API
through TestClient and removes its own rows. It is a verification script, not a
test suite: it fails loudly on the first mismatch.
"""

import os
import sys
from collections.abc import Generator
from datetime import UTC, datetime

from alembic import command
from alembic.config import Config
from blackcoat.citations import citation_key
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    LegalPassage,
    LegalPassageReview,
    LegalSource,
    LegalSourceVersion,
    LegalVersionReview,
    User,
    new_id,
)
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

PASSWORD = "postgres-legal-check"  # noqa: S105 - synthetic verification fixture
BASE = "/api/v1/legal"


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def require(response, status: int, label: str) -> dict | list:  # noqa: ANN001
    if response.status_code != status:
        fail(f"{label}: got {response.status_code} {response.text[:300]}")
    print(f"ok: {label} ({status})")
    return response.json()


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
    print("schema at head")

    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

    def override_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    settings = Settings(environment="test", database_url=url)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        _run(factory, settings)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
    print("POSTGRES LEGAL API VERIFICATION PASSED")
    return 0


def _run(factory: sessionmaker[Session], settings: Settings) -> None:
    with factory() as db:
        _cleanup(db)
        users = {}
        for email, role in (
            ("pg.staff@example.test", "staff"),
            ("pg.reviewer@example.test", "legal_reviewer"),
        ):
            user = User(
                email=email,
                display_name=email.split("@")[0],
                password_hash=hash_password(PASSWORD),
                role=role,
            )
            db.add(user)
            users[role] = user
        db.commit()
        reviewer_id = users["legal_reviewer"].id

    source_id, old_version_id, new_version_id, passage_ids = _seed(factory)

    staff = TestClient(app)
    require(
        staff.post(
            "/api/v1/auth/login",
            json={"email": "pg.staff@example.test", "password": PASSWORD},
        ),
        200,
        "staff login",
    )
    staff_headers = {"X-CSRF-Token": staff.cookies.get("blackcoat_csrf") or ""}

    sources = require(staff.get(f"{BASE}/sources"), 200, "source list on PostgreSQL")
    ours = [item for item in sources if item["source_key"] == "in:test:pg-legal-act:2026"]
    if len(ours) != 1 or ours[0]["passage_count"] != 3:
        fail(f"unexpected source payload: {ours}")
    if ours[0]["latest_version"]["version_status"] != "current":
        fail("latest version is not current")

    detail = require(staff.get(f"{BASE}/sources/{source_id}"), 200, "source detail")
    if len(detail["versions"]) != 2:
        fail(f"expected 2 versions, got {len(detail['versions'])}")

    hits = [
        hit
        for hit in require(
            staff.get(f"{BASE}/sources/search", params={"q": "levied and collection"}),
            200,
            "full-text search on PostgreSQL",
        )
        if hit["source_id"] == source_id
    ]
    if not hits or hits[0]["version_id"] != new_version_id:
        fail(f"current-version search did not return the current version: {hits}")
    if hits[0]["applicability_state"] != "current":
        fail("current hit is not marked current")
    if hits[0]["source_short_title"] != "CGST Act, 2017":
        fail("search hit lacks the source short title")
    if not isinstance(hits[0]["score"], float):
        fail("search hit lacks a numeric lexical score")

    historical_hits = [
        hit
        for hit in require(
            staff.get(
                f"{BASE}/sources/search",
                params={"q": "levied and collection", "as_of": "2018-01-01"},
            ),
            200,
            "historical search by as_of date",
        )
        if hit["source_id"] == source_id
    ]
    if not historical_hits or historical_hits[0]["version_id"] != old_version_id:
        fail(f"as_of search did not select the historical version: {historical_hits}")
    if historical_hits[0]["applicability_state"] != "historical":
        fail("historical hit is not marked historical")

    if staff.get(f"{BASE}/sources/search", params={"q": "x"}).status_code != 422:
        fail("short query is not rejected")
    section = require(staff.get(f"{BASE}/sources/{source_id}/sections/9"), 200, "section lookup")
    if len(section) != 1 or section[0]["anchor"] != "section:9":
        fail(f"section lookup returned {section}")
    rejected_section = require(
        staff.get(f"{BASE}/sources/{source_id}/sections/9", params={"as_of": "2018-01-01"}),
        200,
        "historical section lookup",
    )
    if rejected_section[0]["version_id"] != old_version_id:
        fail("historical section lookup did not use the old version")

    citation = require(
        staff.get(f"{BASE}/citations/verify", params={"citation": "CGST Act 2017 s. 9"}),
        200,
        "citation verification",
    )
    if citation["status"] != "source_authenticated" or citation["professional_reviewed"]:
        fail(f"unexpected pre-review citation: {citation}")
    old_citation = require(
        staff.get(
            f"{BASE}/citations/verify",
            params={"citation": "CGST Act 2017 s. 9", "as_of": "2018-01-01"},
        ),
        200,
        "historical citation verification",
    )
    if old_citation["applicability_state"] != "historical":
        fail("historical citation does not report its period")

    if staff.get(f"{BASE}/review-queue").status_code != 403:
        fail("staff role reached the legal review queue")
    if (
        staff.post(
            f"{BASE}/versions/{new_version_id}/review",
            headers=staff_headers,
            json={"decision": "approved", "expected_sha256": "b" * 64},
        ).status_code
        != 403
    ):
        fail("staff role reviewed a legal version")

    reviewer = TestClient(app)
    require(
        reviewer.post(
            "/api/v1/auth/login",
            json={"email": "pg.reviewer@example.test", "password": PASSWORD},
        ),
        200,
        "reviewer login",
    )
    reviewer_headers = {"X-CSRF-Token": reviewer.cookies.get("blackcoat_csrf") or ""}
    queue = require(reviewer.get(f"{BASE}/review-queue"), 200, "review queue")
    if queue[0]["pending_passages"] != 1:
        fail(f"review queue does not show the pending passage: {queue}")
    mismatch = reviewer.post(
        f"{BASE}/versions/{new_version_id}/review",
        headers=reviewer_headers,
        json={"decision": "approved", "expected_sha256": "0" * 64},
    )
    if mismatch.status_code != 409:
        fail(f"exact-hash review did not reject a wrong hash: {mismatch.status_code}")
    print("ok: wrong source hash rejected (409)")
    require(
        reviewer.post(
            f"{BASE}/versions/{new_version_id}/review",
            headers=reviewer_headers,
            json={
                "decision": "approved",
                "expected_sha256": "b" * 64,
                "note": "Compared with the pinned document.",
            },
        ),
        201,
        "version approval with exact hash",
    )
    require(
        reviewer.post(
            f"{BASE}/passages/{passage_ids['current']}/review",
            headers=reviewer_headers,
            json={"decision": "accepted", "note": "Text matches the page."},
        ),
        201,
        "passage acceptance",
    )
    require(
        reviewer.post(
            f"{BASE}/passages/{passage_ids['reject']}/review",
            headers=reviewer_headers,
            json={
                "decision": "rejected",
                "note": "Duplicate line.",
                "correction_reason": "OCR artefact",
            },
        ),
        201,
        "passage rejection",
    )
    verified = require(
        reviewer.get(f"{BASE}/citations/verify", params={"citation": "CGST Act 2017 s. 9"}),
        200,
        "citation after professional review",
    )
    if verified["status"] != "professionally_verified" or not verified["professional_reviewed"]:
        fail(f"reviewed citation is not professionally verified: {verified}")
    after_reject = require(
        reviewer.get(f"{BASE}/sources/search", params={"q": "zero rated refund"}),
        200,
        "search after passage rejection",
    )
    if after_reject:
        fail(f"rejected passage is still searchable: {after_reject}")
    rejected_only = require(
        reviewer.get(
            f"{BASE}/sources/search", params={"q": "zero rated refund", "review_state": "rejected"}
        ),
        200,
        "rejected passage search filter",
    )
    if len(rejected_only) != 1:
        fail("rejected passage is not visible through the review filter")
    history = require(
        reviewer.get(f"{BASE}/versions/{new_version_id}/reviews"), 200, "version review history"
    )
    if history[0]["reviewed_sha256"] != "b" * 64:
        fail("review history does not record the reviewed hash")
    if reviewer.get(f"{BASE}/versions/{new_version_id}/source").status_code != 404:
        fail("missing source document did not return 404")

    with factory() as db:
        events = db.scalars(select(AuditEvent)).all()
        kinds = {event.event_type for event in events}
        if not {"legal.version_reviewed", "legal.passage_reviewed"} <= kinds:
            fail(f"audit events missing: {kinds}")
        print("ok: legal review audit events recorded")
        _cleanup(db)
    if reviewer_id:
        print("ok: reviewer identity exercised")


def _seed(factory: sessionmaker[Session]) -> tuple[str, str, str, dict[str, str]]:
    with factory() as db:
        source = LegalSource(
            source_key="in:test:pg-legal-act:2026",
            source_type="statute",
            title="PostgreSQL Test Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Verification fixture",
            jurisdiction="India",
            citation="CGST Act, 2017",
            citation_key=citation_key("CGST Act, 2017"),
            canonical_url="https://example.test/pg-act",
            license_status="official_publication_review_pending",
            reuse_allowed=False,
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
        old = LegalSourceVersion(
            id=new_id(),
            source_id=source.id,
            version_label="2017 original",
            sha256="a" * 64,
            source_url="https://example.test/pg-act/2017",
            retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
            published_at=datetime(2017, 4, 12, tzinfo=UTC),
            effective_from=datetime(2017, 7, 1, tzinfo=UTC),
            effective_to=datetime(2019, 2, 1, tzinfo=UTC),
            version_status="superseded",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(old)
        db.flush()
        new = LegalSourceVersion(
            id=new_id(),
            source_id=source.id,
            version_label="2019 amendment",
            sha256="b" * 64,
            source_url="https://example.test/pg-act/2019",
            retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
            published_at=datetime(2019, 1, 1, tzinfo=UTC),
            effective_from=datetime(2019, 2, 1, tzinfo=UTC),
            amended_at=datetime(2019, 2, 1, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
            supersedes_id=old.id,
        )
        db.add(new)
        db.flush()
        old.superseded_by_id = new.id
        passages = {
            "old": LegalPassage(
                source_version_id=old.id,
                page_number=1,
                paragraph_number=1,
                anchor="section:9",
                citation="CGST Act, 2017, s. 9",
                text="There shall be levied and collected a tax on all supplies.",
                char_count=52,
                text_sha256="c" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="section",
                section_number="9",
                review_state="pending",
            ),
            "current": LegalPassage(
                source_version_id=new.id,
                page_number=2,
                paragraph_number=1,
                anchor="section:9",
                citation="CGST Act, 2017, s. 9",
                text="There shall be levied and collected a tax on all supplies.",
                char_count=52,
                text_sha256="d" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="section",
                section_number="9",
                review_state="pending",
            ),
            "reject": LegalPassage(
                source_version_id=new.id,
                page_number=3,
                paragraph_number=1,
                anchor="section:54",
                citation="CGST Act, 2017, s. 54",
                text="A refund of zero rated tax is allowed to the applicant.",
                char_count=54,
                text_sha256="e" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="section",
                section_number="54",
                review_state="pending",
            ),
        }
        for passage in passages.values():
            db.add(passage)
        db.commit()
        return (
            source.id,
            old.id,
            new.id,
            {"current": passages["current"].id, "reject": passages["reject"].id},
        )


def _cleanup(db: Session) -> None:
    emails = ("pg.staff@example.test", "pg.reviewer@example.test")
    db.execute(
        delete(AuditEvent).where(
            AuditEvent.actor_user_id.in_(select(User.id).where(User.email.in_(emails)))
        )
    )
    db.execute(
        delete(LegalPassageReview).where(
            LegalPassageReview.reviewer_user_id.in_(select(User.id).where(User.email.in_(emails)))
        )
    )
    db.execute(
        delete(LegalVersionReview).where(
            LegalVersionReview.reviewer_user_id.in_(select(User.id).where(User.email.in_(emails)))
        )
    )
    db.execute(delete(LegalSource).where(LegalSource.source_key == "in:test:pg-legal-act:2026"))
    db.execute(delete(User).where(User.email.in_(emails)))
    db.commit()


if __name__ == "__main__":
    sys.exit(main())
