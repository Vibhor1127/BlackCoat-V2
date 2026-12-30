"""Citation identity, periods, professional review, retrieval and legal API tests."""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.citations import canonical_citation, citation_key, verify_citation
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.legal_ingest import (
    SectionPassage,
    _consume_page,
    validate_statutory_structure,
)
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    User,
)
from blackcoat.retrieval import SearchFilters, search_passages
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
PASSWORD = "legal-test-password"  # noqa: S105 - synthetic test fixture only
BASE = "/api/v1/legal"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: Settings(environment="test")
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def add_user(email: str, role: str = "staff") -> None:
    with TestingSession() as db:
        db.add(
            User(
                email=email,
                display_name=email.split("@")[0],
                password_hash=hash_password(PASSWORD),
                role=role,
            )
        )
        db.commit()


def sign_in(email: str = "legal.staff@example.test", role: str = "staff"):  # noqa: ANN201
    add_user(email, role)
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def seed_source(verification_state: str = "source_authentic") -> tuple[str, str, str]:
    with TestingSession() as db:
        source = LegalSource(
            source_key="in:parliament:cgst-act:2017",
            source_type="statute",
            title="The Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Parliament of India",
            jurisdiction="India (Central)",
            citation="CGST Act, 2017",
            citation_key=citation_key("CGST Act, 2017"),
            canonical_url="https://www.indiacode.nic.in/",
            license_status="official_publication_review_pending",
            reuse_allowed=False,
            verification_state=verification_state,
        )
        db.add(source)
        db.flush()
        version = LegalSourceVersion(
            source_id=source.id,
            version_label="synthetic test version",
            sha256="a" * 64,
            source_url="https://www.indiacode.nic.in/",
            retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
            published_at=datetime(2017, 4, 12, tzinfo=UTC),
            effective_from=datetime(2017, 7, 1, tzinfo=UTC),
            amended_at=None,
            version_status="current",
            verification_state=verification_state,
            professional_review_state="pending",
        )
        db.add(version)
        db.flush()
        passage = LegalPassage(
            source_version_id=version.id,
            page_number=10,
            paragraph_number=1,
            anchor="section:9",
            citation="CGST Act, 2017, s. 9",
            text="There shall be levied a tax called the central goods and services tax.",
            char_count=72,
            text_sha256="b" * 64,
            source_verified=verification_state == "source_authentic",
            source_authenticated=verification_state == "source_authentic",
            extraction_state="machine_extracted",
            kind="section",
            section_number="9",
            review_state="pending",
        )
        db.add(passage)
        db.commit()
        return source.id, version.id, passage.id


def test_citation_identity_is_deterministic_and_section_aware() -> None:
    assert canonical_citation("Section 9 of the CGST Act, 2017") == "cgst act 2017 section 9"
    assert citation_key("Section 9 of the CGST Act, 2017") == citation_key("CGST Act 2017 s. 9")
    assert citation_key("CGST Act 2017 s. 9") != citation_key("CGST Act 2017 s. 16")
    assert citation_key("IGST Act 2017 s. 9") != citation_key("CGST Act 2017 s. 9")
    assert citation_key("  § 9  ") == citation_key("Section 9")


def test_rule_citation_identity_is_distinct_from_a_section() -> None:
    assert canonical_citation("CGST Rules 2017 r. 36") == "cgst rules 2017 rule 36"
    assert canonical_citation("Rule 36 of the CGST Rules, 2017") == "cgst rules 2017 rule 36"
    assert canonical_citation("CGST Rules, 2017") == "cgst rules 2017"
    assert citation_key("CGST Rules 2017 r. 36") != citation_key("CGST Act 2017 s. 36")
    assert citation_key("CGST Rules 2017 r. 36") != citation_key("CGST Rules 2017 r. 46")


def test_rule_citation_resolves_to_the_rule_anchor() -> None:
    with TestingSession() as db:
        source = LegalSource(
            source_key="in:cbic:cgst-rules:2017",
            source_type="rules",
            title="The Central Goods and Services Tax Rules, 2017",
            short_title="CGST Rules, 2017",
            issuing_authority="CBIC",
            jurisdiction="India (Central)",
            citation="CGST Rules, 2017",
            citation_key=citation_key("CGST Rules, 2017"),
            canonical_url="https://cbic-gst.gov.in/",
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
        version = LegalSourceVersion(
            source_id=source.id,
            version_label="synthetic rules",
            sha256="e" * 64,
            retrieved_at=datetime(2026, 12, 13, tzinfo=UTC),
            published_at=datetime(2017, 6, 19, tzinfo=UTC),
            effective_from=datetime(2017, 6, 22, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(version)
        db.flush()
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=5,
                paragraph_number=1,
                anchor="rule:3",
                citation="CGST Rules, 2017, r. 3",
                text="Intimation for composition levy under section 10.",
                char_count=51,
                text_sha256="f" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="rule",
                section_number="3",
            )
        )
        db.commit()

    with TestingSession() as db:
        found = verify_citation(db, "CGST Rules 2017 r. 3")
        assert found.status == "source_authenticated"
        assert found.anchor == "rule:3"
        assert found.canonical == "cgst rules 2017 rule 3"
        missing = verify_citation(db, "CGST Rules 2017 r. 99")
        assert missing.status == "citation_not_found_in_source"


def test_citation_verification_distinguishes_missing_unverified_and_unreviewed() -> None:
    with TestingSession() as db:
        missing = verify_citation(db, "CGST Act 2017 s. 16")
        assert missing.status == "not_found"

    seed_source(verification_state="quarantined")
    with TestingSession() as db:
        unverified = verify_citation(db, "CGST Act 2017 s. 9")
        assert unverified.status == "source_unverified"

    with TestingSession() as db:
        db.query(LegalSourceVersion).update({"verification_state": "source_authentic"})
        db.commit()
    with TestingSession() as db:
        found = verify_citation(db, "Section 9 of the CGST Act, 2017")
        assert found.status == "source_authenticated"
        assert found.applicability_state == "current"
        assert found.professional_reviewed is False
        assert found.effective_from == "2017-07-01"
        assert found.published_at == "2017-04-12"


def test_historical_version_is_selected_for_its_period_not_as_current_law() -> None:
    source_id, old_version_id, _ = seed_source()
    with TestingSession() as db:
        old = db.get(LegalSourceVersion, old_version_id)
        assert old is not None
        old.version_status = "superseded"
        old.effective_to = datetime(2019, 2, 1, tzinfo=UTC)
        new = LegalSourceVersion(
            source_id=source_id,
            version_label="2019 amendment",
            sha256="c" * 64,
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
        db.add(
            LegalPassage(
                source_version_id=new.id,
                page_number=11,
                paragraph_number=1,
                anchor="section:9",
                citation="CGST Act, 2017, s. 9",
                text="There shall be levied a tax called the central goods and services tax.",
                char_count=72,
                text_sha256="d" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="section",
                section_number="9",
            )
        )
        db.commit()

    with TestingSession() as db:
        current = search_passages(db, "levied", 10)
        assert len(current) == 1
        assert current[0].version_id != old_version_id
        assert current[0].applicability_state == "current"
        historical = search_passages(
            db, "levied", 10, filters=SearchFilters(as_of=datetime(2018, 1, 1).date())
        )
        assert historical[0].version_id == old_version_id
        assert historical[0].applicability_state == "historical"
        old_citation = verify_citation(db, "CGST Act 2017 s. 9", as_of=datetime(2018, 1, 1).date())
        assert old_citation.status == "source_authenticated"
        assert old_citation.applicability_state == "historical"


def test_section_and_schedule_parser_keep_provenance_and_validate_structure() -> None:
    state: dict[str, object] = {"section": None, "schedule": None, "started": False}
    passages: list[SectionPassage] = []
    text = (
        "BE it enacted by Parliament in the Sixty-eighth Year.\n"
        "1. Short title, extent and commencement.––(1) This Act may be called the CGST Act.\n"
        "2. Definitions.––In this Act, unless the context otherwise requires,––\n"
        "(1) action means a legal action.\n"
        "Provided that this is a proviso.\n"
        "SCHEDULE I\n"
        "[See section 7]\n"
        "1. Permanent transfer of business assets.\n"
    )
    _consume_page(text, 10, state, "CGST Act, 2017", passages)
    assert [item.anchor for item in passages] == ["section:1", "section:2", "schedule:I"]
    assert passages[1].kind == "subsection"
    assert passages[-1].kind == "schedule"
    assert passages[-1].page_number == 10
    report = validate_statutory_structure(passages, expected_sections=2, required_schedules=("I",))
    assert report.sections == ["1", "2"]
    assert report.schedules == ["I"]
    assert report.ok


def test_version_and_passage_review_require_independent_authorization() -> None:
    source_id, version_id, passage_id = seed_source()
    staff, staff_headers = sign_in()
    assert staff.get(f"{BASE}/review-queue").status_code == 403
    denied = staff.post(
        f"{BASE}/versions/{version_id}/review",
        headers=staff_headers,
        json={"decision": "approved", "expected_sha256": "a" * 64, "note": "self"},
    )
    assert denied.status_code == 403

    reviewer, headers = sign_in("reviewer@example.test", "legal_reviewer")
    mismatch = reviewer.post(
        f"{BASE}/versions/{version_id}/review",
        headers=headers,
        json={"decision": "approved", "expected_sha256": "b" * 64},
    )
    assert mismatch.status_code == 409

    approved = reviewer.post(
        f"{BASE}/versions/{version_id}/review",
        headers=headers,
        json={
            "decision": "approved",
            "expected_sha256": "a" * 64,
            "note": "Compared with the official PDF.",
            "correction_reason": None,
        },
    )
    assert approved.status_code == 201
    accepted = reviewer.post(
        f"{BASE}/passages/{passage_id}/review",
        headers=headers,
        json={"decision": "accepted", "note": "Text matches the page."},
    )
    assert accepted.status_code == 201

    with TestingSession() as db:
        check = verify_citation(db, "CGST Act 2017 s. 9")
        assert check.status == "professionally_verified"
        assert check.professional_reviewed is True
        assert check.passage_review_state == "accepted"
        events = db.scalars(select(AuditEvent)).all()
        assert {event.event_type for event in events} == {
            "legal.version_reviewed",
            "legal.passage_reviewed",
        }

    history = reviewer.get(f"{BASE}/versions/{version_id}/reviews")
    assert history.status_code == 200
    assert history.json()[0]["reviewed_sha256"] == "a" * 64
    assert reviewer.get(f"{BASE}/versions/{version_id}/source").status_code == 404


def test_api_filters_review_state_and_excludes_rejected_passages() -> None:
    source_id, version_id, passage_id = seed_source()
    reviewer, headers = sign_in("reviewer@example.test", "legal_reviewer")
    assert (
        reviewer.post(
            f"{BASE}/passages/{passage_id}/review",
            headers=headers,
            json={"decision": "rejected", "note": "OCR artefact.", "correction_reason": "Bad line"},
        ).status_code
        == 201
    )

    assert reviewer.get(f"{BASE}/sources/search", params={"q": "levied"}).json() == []
    rejected = reviewer.get(
        f"{BASE}/sources/search", params={"q": "levied", "review_state": "rejected"}
    )
    assert rejected.status_code == 200
    assert rejected.json()[0]["anchor"] == "section:9"

    section = reviewer.get(f"{BASE}/sources/{source_id}/sections/9")
    assert section.status_code == 200
    assert section.json() == []

    sources = reviewer.get(f"{BASE}/sources", params={"review_state": "pending"})
    assert sources.status_code == 200
    assert sources.json()[0]["passage_count"] == 0
    queue = reviewer.get(f"{BASE}/review-queue")
    assert queue.status_code == 200
    assert queue.json()[0]["pending_passages"] == 0


def test_api_lists_searches_and_verifies_citations() -> None:
    source_id, _, _ = seed_source()
    client, _headers = sign_in()

    sources = client.get(f"{BASE}/sources")
    assert sources.status_code == 200
    assert sources.json()[0]["passage_count"] == 1
    assert sources.json()[0]["latest_version"]["version_status"] == "current"

    detail = client.get(f"{BASE}/sources/{source_id}")
    assert detail.status_code == 200
    assert len(detail.json()["versions"]) == 1

    hits = client.get(f"{BASE}/sources/search", params={"q": "levied"})
    assert hits.status_code == 200
    assert hits.json()[0]["anchor"] == "section:9"
    assert hits.json()[0]["applicability_state"] == "current"
    assert hits.json()[0]["professional_reviewed"] is False

    found = client.get(f"{BASE}/citations/verify", params={"citation": "CGST Act 2017 s. 9"})
    assert found.status_code == 200
    assert found.json()["status"] == "source_authenticated"
    assert found.json()["canonical"] == "cgst act 2017 section 9"

    missing = client.get(f"{BASE}/sources/missing")
    assert missing.status_code == 404
    assert TestClient(app).get(f"{BASE}/sources").status_code == 401


def test_search_excludes_quarantined_versions() -> None:
    seed_source(verification_state="quarantined")
    with TestingSession() as db:
        assert search_passages(db, "levied", 10) == []
