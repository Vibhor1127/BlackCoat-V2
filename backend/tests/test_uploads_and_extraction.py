"""Secure upload, quarantine, extraction, download and provenance tests."""

from collections.abc import Generator
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.jobs import claim_next_job, process_claimed_job
from blackcoat.main import app
from blackcoat.models import AuditEvent, Base, DocumentVersion, Matter, MatterMembership, User
from blackcoat.scan import MalwareScanner, ScanResult
from blackcoat.security import hash_password
from blackcoat.storage import LocalStorage, get_storage
from blackcoat.uploads import _commit_or_cleanup
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pdf_fixture import build_pdf
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
BASE = "/api/v1/matters"
SIGN_IN_SECRET = "upload-test-password"  # noqa: S105 - synthetic test fixture only


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "storage_local_root": str(tmp_path / "objects"),
        "ocr_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture(autouse=True)
def isolated_database(settings: Settings) -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_storage] = lambda: LocalStorage(settings.storage_local_root)
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)
    app.dependency_overrides.pop(get_storage, None)


def seed(role: str = "contributor") -> str:
    with TestingSession() as db:
        staff = User(
            email="upload.staff@example.test",
            display_name="Upload Staff",
            password_hash=hash_password(SIGN_IN_SECRET),
            role="staff",
        )
        matter = Matter(reference="UPL-1", title="Upload matter", jurisdiction="UP GST")
        db.add_all([staff, matter])
        db.flush()
        db.add(MatterMembership(matter_id=matter.id, user_id=staff.id, matter_role=role))
        db.commit()
        return matter.id


def session() -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "upload.staff@example.test", "password": SIGN_IN_SECRET},
    )
    assert response.status_code == 200
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def pdf_bytes(*pages: str) -> bytes:
    return build_pdf(list(pages) or ["DRC-01 demand of 1,00,000"])


class CleanScanner:
    name = "fake-clean"

    def scan(self, data: bytes) -> ScanResult:
        return ScanResult(clean=True, engine=self.name)


def run_worker(settings: Settings, scanner: MalwareScanner | None = None) -> None:
    with TestingSession() as db:
        job = claim_next_job(db, settings, "test-worker")
        assert job is not None
        process_claimed_job(
            db,
            job,
            LocalStorage(settings.storage_local_root),
            scanner or CleanScanner(),
            settings,
        )


def upload(
    client: TestClient,
    headers: dict[str, str],
    matter_id: str,
    data: bytes,
    *,
    filename: str = "notice.pdf",
    media_type: str = "application/pdf",
    title: str = "Synthetic notice",
):
    return client.post(
        f"{BASE}/{matter_id}/documents/upload",
        data={"title": title},
        files={"file": (filename, data, media_type)},
        headers=headers,
    )


def test_upload_hashes_stores_extracts_and_audits(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = session()
    payload = pdf_bytes("Show cause notice", "Second page detail")
    response = upload(client, headers, matter_id, payload)
    assert response.status_code == 201
    document = response.json()
    version = document["versions"][0]
    assert version["processing_state"] == "quarantined"
    assert version["size_bytes"] == len(payload)
    assert len(version["sha256"]) == 64

    run_worker(settings)
    document = client.get(f"{BASE}/{matter_id}/documents/{document['id']}").json()
    version = document["versions"][0]
    assert version["processing_state"] == "available"

    stored = LocalStorage(tmp_path / "objects")
    assert (
        stored.get(
            f"matters/{matter_id}/documents/{document['id']}/versions/{version['id']}/original.pdf"
        )
        == payload
    )

    pages = client.get(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/pages"
    )
    assert pages.status_code == 200
    assert [page["page_number"] for page in pages.json()] == [1, 2]
    assert "Show cause notice" in pages.json()[0]["text"]

    download = client.get(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/content"
    )
    assert download.status_code == 200
    assert download.content == payload
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["cache-control"] == "private, no-store"
    assert download.headers["x-content-type-options"] == "nosniff"
    assert 'filename="notice.pdf"' in download.headers["content-disposition"]

    timeline = client.get(f"{BASE}/{matter_id}/documents/{document['id']}/timeline").json()
    event_types = [event["event_type"] for event in timeline]
    assert {
        "document.created",
        "document.version_received",
        "document.version_scan_clean",
        "document.version_extracted",
    } <= set(event_types)
    assert event_types[-1] == "document.version_downloaded"
    with TestingSession() as db:
        assert db.scalars(select(AuditEvent)).all()


def test_upload_rejects_mismatched_content_and_bad_type(tmp_path: Path) -> None:
    matter_id = seed()
    client, headers = session()
    assert upload(client, headers, matter_id, b"\x89PNG\r\n\x1a\nnot a pdf").status_code == 415
    assert (
        upload(client, headers, matter_id, pdf_bytes(), media_type="text/plain").status_code == 415
    )
    assert upload(client, headers, matter_id, b"").status_code == 422
    assert upload(client, headers, matter_id, pdf_bytes(), title="").status_code == 422


def test_upload_enforces_the_size_limit(tmp_path: Path) -> None:
    matter_id = seed()
    client, headers = session()
    response = upload(client, headers, matter_id, pdf_bytes())
    assert response.status_code == 201
    with TestingSession() as db:
        from blackcoat.models import Document

        document = db.scalars(select(Document)).one()
    big = pdf_bytes() + b"\n" * 50
    small_limit = make_settings(tmp_path, max_upload_bytes=100)
    app.dependency_overrides[get_settings] = lambda: small_limit
    assert (
        client.post(
            f"{BASE}/{matter_id}/documents/{document.id}/versions/upload",
            files={"file": ("big.pdf", big, "application/pdf")},
            headers=headers,
        ).status_code
        == 413
    )


def test_upload_rejects_duplicate_file_and_page_limit(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = session()
    payload = pdf_bytes()
    created = upload(client, headers, matter_id, payload).json()
    document_id = created["id"]
    duplicate = client.post(
        f"{BASE}/{matter_id}/documents/{document_id}/versions/upload",
        files={"file": ("again.pdf", payload, "application/pdf")},
        headers=headers,
    )
    assert duplicate.status_code == 409

    limited_settings = make_settings(tmp_path, max_pdf_pages=1)
    app.dependency_overrides[get_settings] = lambda: limited_settings
    limited = client.post(
        f"{BASE}/{matter_id}/documents/{document_id}/versions/upload",
        files={"file": ("two-pages.pdf", pdf_bytes("one", "two"), "application/pdf")},
        headers=headers,
    )
    assert limited.status_code == 201
    assert limited.json()["version_number"] == 2
    assert limited.json()["processing_state"] == "quarantined"
    run_worker(limited_settings)  # the earlier upload
    run_worker(limited_settings)  # the two-page upload
    detail = client.get(f"{BASE}/{matter_id}/documents/{document_id}").json()
    assert detail["versions"][-1]["processing_state"] == "rejected"
    timeline = client.get(f"{BASE}/{matter_id}/documents/{document_id}/timeline").json()
    assert "document.version_extraction_failed" in [e["event_type"] for e in timeline]


def test_broken_pdf_is_quarantined_not_available(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = session()
    created = upload(client, headers, matter_id, pdf_bytes()).json()
    broken = b"%PDF-1.4\nthis is not a real pdf body\n%%EOF\n"
    response = client.post(
        f"{BASE}/{matter_id}/documents/{created['id']}/versions/upload",
        files={"file": ("broken.pdf", broken, "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["processing_state"] == "quarantined"
    version_id = response.json()["id"]
    run_worker(settings)  # the earlier upload
    run_worker(settings)  # the broken upload
    detail = client.get(f"{BASE}/{matter_id}/documents/{created['id']}").json()
    assert detail["versions"][-1]["processing_state"] == "rejected"
    download = client.get(
        f"{BASE}/{matter_id}/documents/{created['id']}/versions/{version_id}/content"
    )
    assert download.status_code == 409


def test_upload_and_download_require_authentication_csrf_and_matter_role() -> None:
    matter_id = seed(role="viewer")
    client, headers = session()
    assert upload(TestClient(app), headers, matter_id, pdf_bytes()).status_code == 401
    assert upload(client, {}, matter_id, pdf_bytes()).status_code == 403
    assert upload(client, headers, matter_id, pdf_bytes()).status_code == 403
    assert client.get(f"{BASE}/missing/documents/missing/versions/x/content").status_code == 404
    assert (
        client.post(
            f"{BASE}/{matter_id}/documents/upload",
            data={"title": "x"},
            files={"file": ("n.pdf", pdf_bytes(), "application/pdf")},
        ).status_code
        == 403
    )


def test_upload_rate_limit_returns_429(tmp_path: Path) -> None:
    from blackcoat.cache import RedisStore

    matter_id = seed()
    client, headers = session()

    class Client:
        def __init__(self) -> None:
            self.count = 0

        def get(self, key: str) -> None:
            return None

        def set(self, key: str, value: str, ex: int) -> None:
            return None

        def delete(self, key: str) -> None:
            return None

        def incr(self, key: str) -> int:
            self.count += 1
            return self.count

        def expire(self, key: str, ttl: int) -> None:
            return None

    from blackcoat.cache import get_store

    store = RedisStore(Client())
    app.dependency_overrides[get_store] = lambda: store
    tight = make_settings(tmp_path, upload_rate_limit_per_hour=2)
    app.dependency_overrides[get_settings] = lambda: tight
    assert upload(client, headers, matter_id, pdf_bytes("first")).status_code == 201
    assert upload(client, headers, matter_id, pdf_bytes("second")).status_code == 201
    assert upload(client, headers, matter_id, pdf_bytes("third")).status_code == 429


def test_upload_sanitizes_the_client_filename(tmp_path: Path) -> None:
    matter_id = seed()
    client, headers = session()
    app.dependency_overrides[get_storage] = lambda: LocalStorage(tmp_path / "objects")
    response = upload(client, headers, matter_id, pdf_bytes(), filename="../../escape.pdf")
    assert response.status_code == 201
    stored_name = response.json()["versions"][0]["original_filename"]
    assert stored_name == "escape.pdf"
    assert (tmp_path / "objects" / "matters" / matter_id).is_dir()


def test_commit_failure_removes_the_stored_file(tmp_path: Path) -> None:
    """A failed transaction must not leave an orphan file behind."""
    storage = LocalStorage(tmp_path / "objects")
    key = "matters/m1/documents/d1/versions/v1/original.pdf"
    storage.put(key, b"%PDF-1.4 test")
    version = DocumentVersion(
        document_id="d1",
        version_number=1,
        original_filename="a.pdf",
        media_type="application/pdf",
        size_bytes=13,
        sha256="a" * 64,
        storage_key=key,
        processing_state="pending",
        uploaded_by_id="u1",
    )

    class FailingDb:
        rolled_back = False

        def commit(self) -> None:
            raise IntegrityError("insert", {}, Exception("duplicate"))

        def rollback(self) -> None:
            self.rolled_back = True

    db = FailingDb()
    with pytest.raises(HTTPException) as caught:
        _commit_or_cleanup(db, storage, version)  # type: ignore[arg-type]
    assert caught.value.status_code == 409
    assert db.rolled_back is True
    assert not storage.exists(key)
