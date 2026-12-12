"""Citation identity, source registry, passage retrieval and API tests."""

from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.citations import canonical_citation, citation_key, verify_citation
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.legal_ingest import SectionPassage, _consume_page
from blackcoat.main import app
from blackcoat.models import (
    Base,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    User,
)
from blackcoat.retrieval import search_passages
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


def sign_in() -> tuple[TestClient, dict[str, str]]:
    with TestingSession() as db:
        db.add(
            User(
                email="legal.staff@example.test",
                display_name="Legal Staff",
                password_hash=hash_password(PASSWORD),
                role="staff",
            )
        )
        db.commit()
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "legal.staff@example.test", "password": PASSWORD},
    )
    assert response.status_code == 200
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def seed_source(verification_state: str = "source_authentic") -> tuple[str, str]:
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
            effective_from=datetime(2017, 7, 1, tzinfo=UTC),
            verification_state=verification_state,
            professional_review_state="pending",
        )
        db.add(version)
        db.flush()
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=10,
                paragraph_number=1,
                anchor="section:9",
                citation="CGST Act, 2017, s. 9",
                text="There shall be levied a tax called the central goods and services tax.",
                char_count=72,
                text_sha256="b" * 64,
                source_verified=verification_state == "source_authentic",
            )
        )
        db.commit()
        return source.id, version.id


def test_citation_identity_is_deterministic_and_section_aware() -> None:
    assert canonical_citation("Section 9 of the CGST Act, 2017") == "cgst act 2017 section 9"
    assert citation_key("Section 9 of the CGST Act, 2017") == citation_key("CGST Act 2017 s. 9")
    assert citation_key("CGST Act 2017 s. 9") != citation_key("CGST Act 2017 s. 16")
    assert citation_key("IGST Act 2017 s. 9") != citation_key("CGST Act 2017 s. 9")
    assert citation_key("  § 9  ") == citation_key("Section 9")


def test_citation_verification_distinguishes_missing_and_unverified() -> None:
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
        assert found.status == "verified"
        assert found.professional_review_state == "pending"
        assert found.effective_from == "2017-07-01"


def test_section_parser_keeps_page_anchor_and_exact_text() -> None:
    state: dict[str, object] = {"section": None, "started": False}
    passages: list[SectionPassage] = []
    text = (
        "BE it enacted by Parliament in the Sixty-eighth Year.\n"
        "1. Short title, extent and commencement.––(1) This Act may be called the CGST Act.\n"
        "2. Definitions.––In this Act, unless the context otherwise requires,––\n"
        "(1) action means a legal action.\n"
    )
    _consume_page(text, 10, state, "CGST Act, 2017", passages)
    assert [item.anchor for item in passages] == ["section:1", "section:2"]
    assert all(item.page_number == 10 for item in passages)
    assert "CGST Act" in passages[0].text
    assert passages[1].citation == "CGST Act, 2017, s. 2"


def test_api_lists_searches_and_verifies_citations() -> None:
    source_id, _ = seed_source()
    client, _headers = sign_in()

    sources = client.get(f"{BASE}/sources")
    assert sources.status_code == 200
    assert sources.json()[0]["passage_count"] == 1
    assert sources.json()[0]["latest_version"]["verification_state"] == "source_authentic"

    detail = client.get(f"{BASE}/sources/{source_id}")
    assert detail.status_code == 200
    assert len(detail.json()["versions"]) == 1

    hits = client.get(f"{BASE}/sources/search", params={"q": "levied"})
    assert hits.status_code == 200
    assert hits.json()[0]["anchor"] == "section:9"
    assert hits.json()[0]["source_verified"] is True

    verified = client.get(f"{BASE}/citations/verify", params={"citation": "CGST Act 2017 s. 9"})
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"
    assert verified.json()["canonical"] == "cgst act 2017 section 9"

    assert client.get(f"{BASE}/sources/missing").status_code == 404
    assert TestClient(app).get(f"{BASE}/sources").status_code == 401


def test_search_excludes_quarantined_and_rejected_versions() -> None:
    seed_source(verification_state="quarantined")
    with TestingSession() as db:
        assert search_passages(db, "levied", 10) == []
        version = db.scalar(select(LegalSourceVersion))
        assert version is not None
        version.verification_state = "source_authentic"
        version.professional_review_state = "rejected"
        db.commit()
    with TestingSession() as db:
        assert search_passages(db, "levied", 10) == []
