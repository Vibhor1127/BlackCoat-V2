"""Governed judicial acquisition: manual import, hashes, duplicates and review queue."""

from __future__ import annotations

import hashlib
from collections.abc import Generator
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.judgments import (
    OFFICIAL_COURT_HOSTS,
    _ValidatedRedirectHandler,
    extract_judgment,
    fetch_official_pdf,
)
from blackcoat.main import app
from blackcoat.models import (
    Base,
    JudicialDecision,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    User,
)
from blackcoat.security import hash_password
from blackcoat.storage import LocalStorage, get_storage
from fastapi.testclient import TestClient
from pdf_fixture import build_pdf
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
PASSWORD = "judgment-test-password"  # noqa: S105 - synthetic test fixture only
BASE = "/api/v1/legal/judgments"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database(tmp_path: Path) -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    storage = LocalStorage(tmp_path / "storage")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: Settings(environment="test")
    app.dependency_overrides[get_storage] = lambda: storage
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)
    app.dependency_overrides.pop(get_storage, None)


def add_user(email: str, role: str) -> None:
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


def sign_in(email: str, role: str):  # noqa: ANN201
    add_user(email, role)
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def judgment_pdf() -> bytes:
    return build_pdf(
        [
            "HIGH COURT OF ALLAHABAD\n"
            "Writ Tax No. 123 of 2024\n"
            "M/s Example Traders v. State of U.P.\n"
            "Date of Judgment: 15.03.2024\n"
            "Coram: Hon'ble Mr. Justice A and Hon'ble Mr. Justice B\n"
            "Neutral citation 2024:AHC:12345\n"
            "The dispute concerns GSTR-1 and GSTR-3B reconciliation mismatch. "
            "The supplier default and input tax credit under Section 16 of the CGST Act "
            "require an opportunity of hearing and the clerical error cannot be ignored."
        ]
    )


def import_form(**overrides: str) -> dict[str, str]:
    data = {
        "case_name": "M/s Example Traders v. State of U.P.",
        "court": "Allahabad High Court",
        "bench": "Hon'ble Mr. Justice A",
        "judgment_date": "2024-03-15",
        "citation": "2024:AHC:12345",
        "jurisdiction": "Uttar Pradesh",
        "source_url": "https://www.allahabadhighcourt.in/example.pdf",
    }
    data.update(overrides)
    return data


def test_extraction_suggests_metadata_without_deciding_the_law() -> None:
    pdf = judgment_pdf()
    extraction = extract_judgment(pdf)
    assert len(extraction.paragraphs) == 1
    paragraph = extraction.paragraphs[0]
    assert paragraph.page_number == 1
    assert paragraph.paragraph_number == 1
    assert paragraph.anchor == "para:1:1"
    assert "GSTR-1" in paragraph.text
    assert paragraph.text_sha256 == hashlib.sha256(paragraph.text.encode()).hexdigest()
    assert extraction.suggested_citation == "2024:AHC:12345"
    assert extraction.suggested_judgment_date == "2024-03-15"
    assert "Justice A" in extraction.suggested_bench
    assert any("Section 16" in item for item in extraction.statutory_provisions)
    assert "gst_reconciliation" in extraction.topic_candidates
    assert "itc_eligibility" in extraction.topic_candidates
    assert "natural_justice" in extraction.topic_candidates


def test_manual_import_preserves_pdf_hash_and_stays_in_review_queue() -> None:
    client, headers = sign_in("reviewer@example.test", "legal_reviewer")
    pdf = judgment_pdf()
    response = client.post(
        f"{BASE}/import",
        headers=headers,
        data=import_form(acquisition_method="manual_upload"),
        files={"file": ("judgment.pdf", pdf, "application/pdf")},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["sha256"] == hashlib.sha256(pdf).hexdigest()
    assert body["paragraph_count"] == 1
    assert body["review_state"] == "pending"
    assert body["review_required"] is True
    assert body["professionally_approved"] is False
    assert "gst_reconciliation" in body["topic_candidates"]

    with TestingSession() as db:
        source = db.get(LegalSource, body["source_id"])
        version = db.get(LegalSourceVersion, body["source_version_id"])
        decision = db.get(JudicialDecision, body["decision_id"])
        passages = db.scalars(
            select(LegalPassage).where(LegalPassage.source_version_id == version.id)
        ).all()
        assert source is not None
        assert source.verification_state == "quarantined_scanner_unavailable"
        assert version is not None and version.storage_key
        assert version.verification_state == "quarantined_scanner_unavailable"
        assert version.professional_review_state == "pending"
        assert decision is not None
        assert decision.professional_review_state == "pending"
        assert decision.synthetic is False
        assert len(passages) == 1
        assert passages[0].review_state == "pending"
        assert passages[0].professional_reviewed is False
        assert passages[0].source_authenticated is False
        storage = app.dependency_overrides[get_storage]()
        assert isinstance(storage, LocalStorage)
        assert storage.get(version.storage_key) == pdf

    queue = client.get(f"{BASE}/review-queue")
    assert queue.status_code == 200
    entries = queue.json()
    assert len(entries) == 1
    assert entries[0]["decision_id"] == body["decision_id"]
    assert entries[0]["sha256"] == body["sha256"]
    assert entries[0]["review_state"] == "pending"
    assert "gst_reconciliation" in entries[0]["topic_candidates"]
    assert any("Section 16" in item for item in entries[0]["statutory_provisions"])

    duplicate = client.post(
        f"{BASE}/import",
        headers=headers,
        data=import_form(),
        files={"file": ("copy.pdf", pdf, "application/pdf")},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["sha256"] == body["sha256"]

    same_case = client.post(
        f"{BASE}/import",
        headers=headers,
        data=import_form(),
        files={"file": ("other.pdf", build_pdf(["Different text body"]), "application/pdf")},
    )
    assert same_case.status_code == 409
    assert "existing_decision_id" in same_case.json()["detail"]


def test_import_requires_reviewer_role_and_isolation_from_matters() -> None:
    client, headers = sign_in("staff@example.test", "staff")
    response = client.post(
        f"{BASE}/import",
        headers=headers,
        data=import_form(),
        files={"file": ("judgment.pdf", judgment_pdf(), "application/pdf")},
    )
    assert response.status_code == 403
    assert client.get(f"{BASE}/review-queue").status_code == 403

    admin, admin_headers = sign_in("admin@example.test", "admin")
    missing_csrf = admin.post(
        f"{BASE}/import",
        data=import_form(),
        files={"file": ("judgment.pdf", judgment_pdf(), "application/pdf")},
    )
    assert missing_csrf.status_code == 403
    bad_pdf = admin.post(
        f"{BASE}/import",
        headers=admin_headers,
        data=import_form(case_name="Another Case v. State"),
        files={"file": ("bad.pdf", b"not a pdf", "application/pdf")},
    )
    assert bad_pdf.status_code == 415
    bad_date = admin.post(
        f"{BASE}/import",
        headers=admin_headers,
        data=import_form(case_name="Another Case v. State", judgment_date="not-a-date"),
        files={"file": ("judgment.pdf", judgment_pdf(), "application/pdf")},
    )
    assert bad_date.status_code == 422
    with TestingSession() as db:
        assert db.scalars(select(LegalSource)).all() == []


def test_official_fetch_refuses_unknown_hosts_and_preserves_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="allowlist"):
        fetch_official_pdf("https://example.com/judgment.pdf")
    with pytest.raises(ValueError, match="HTTPS"):
        fetch_official_pdf("http://www.allahabadhighcourt.in/judgment.pdf")
    with pytest.raises(ValueError, match="Credentials"):
        fetch_official_pdf("https://user:pass@www.allahabadhighcourt.in/judgment.pdf")

    class FakeResponse:
        headers = {"Content-Length": str(len(judgment_pdf()))}

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def geturl(self) -> str:
            return "https://www.allahabadhighcourt.in/judgment.pdf"

        def read(self, limit: int = -1) -> bytes:
            return judgment_pdf()[:limit] if limit >= 0 else judgment_pdf()

    monkeypatch.setattr(
        "blackcoat.judgments._open_request", lambda request, timeout, handler: FakeResponse()
    )
    monkeypatch.setattr("blackcoat.judgments._resolve_host", lambda host: ["93.184.216.34"])
    client, headers = sign_in("reviewer@example.test", "legal_reviewer")
    response = client.post(
        f"{BASE}/fetch-official",
        headers=headers,
        json={
            "url": "https://www.allahabadhighcourt.in/judgment.pdf",
            "case_name": "Official Download Case v. State",
            "court": "Allahabad High Court",
            "bench": "Hon'ble Mr. Justice A",
            "judgment_date": "2024-03-15",
            "citation": "2024:AHC:12345",
            "jurisdiction": "Uttar Pradesh",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["acquisition_method"] == "official_download"
    assert body["review_state"] == "pending"
    assert body["professionally_approved"] is False

    rejected = client.post(
        f"{BASE}/fetch-official",
        headers=headers,
        json={
            "url": "https://example.com/judgment.pdf",
            "case_name": "Blocked Host Case v. State",
            "court": "Allahabad High Court",
        },
    )
    assert rejected.status_code == 422

    # A rebound allowlisted hostname that resolves to a private address is blocked.
    monkeypatch.setattr("blackcoat.judgments._resolve_host", lambda host: ["127.0.0.1"])
    ssrf = client.post(
        f"{BASE}/fetch-official",
        headers=headers,
        json={
            "url": "https://www.allahabadhighcourt.in/internal.pdf",
            "case_name": "Rebound Host Case v. State",
            "court": "Allahabad High Court",
        },
    )
    assert ssrf.status_code == 422
    assert "non-public" in ssrf.json()["detail"]


def test_quarantined_judgment_cannot_be_approved_or_downloaded_until_scanned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, headers = sign_in("reviewer-q@example.test", "legal_reviewer")
    imported = client.post(
        f"{BASE}/import",
        headers=headers,
        data=import_form(case_name="Quarantine Case v. State", acquisition_method="manual_upload"),
        files={"file": ("judgment.pdf", judgment_pdf(), "application/pdf")},
    )
    assert imported.status_code == 201, imported.text
    body = imported.json()
    assert body["malware_scan_state"] == "quarantined_scanner_unavailable"
    assert body["quarantine_required"] is True

    admin, admin_headers = sign_in("admin-q@example.test", "admin")
    blocked = admin.post(
        f"/api/v1/legal/decisions/{body['decision_id']}/review",
        json={"decision": "approved", "note": "Checked against the PDF."},
        headers=admin_headers,
    )
    assert blocked.status_code == 409
    assert "quarantined" in blocked.json()["detail"]
    source = client.get(
        f"/api/v1/legal/versions/{body['source_version_id']}/source", headers=headers
    )
    assert source.status_code == 409
    version_review = client.post(
        f"/api/v1/legal/versions/{body['source_version_id']}/review",
        json={
            "decision": "approved",
            "expected_sha256": body["sha256"],
            "note": "Reviewed.",
            "correction_reason": None,
        },
        headers=headers,
    )
    assert version_review.status_code == 409

    # Redirect checker blocks an unlisted host and a private resolved address
    # before urllib can connect to the redirect destination.
    handler = _ValidatedRedirectHandler(OFFICIAL_COURT_HOSTS)
    with pytest.raises(ValueError, match="allowlist"):
        handler.redirect_request(None, None, 302, "Found", {}, "https://example.com/x.pdf")  # type: ignore[arg-type]
    monkeypatch.setattr("blackcoat.judgments._resolve_host", lambda host: ["127.0.0.1"])
    with pytest.raises(ValueError, match="non-public"):
        handler.redirect_request(  # type: ignore[arg-type]
            None, None, 302, "Found", {}, "https://www.allahabadhighcourt.in/x.pdf"
        )
    with pytest.raises(ValueError, match="port 443"):
        fetch_official_pdf("https://www.allahabadhighcourt.in:8443/x.pdf")
