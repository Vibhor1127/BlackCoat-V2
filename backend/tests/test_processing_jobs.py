"""Durable job, quarantine and malware-boundary tests."""

from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.jobs import (
    claim_next_job,
    process_claimed_job,
    queue_stats,
    recover_expired_jobs,
)
from blackcoat.main import app
from blackcoat.models import (
    AuditEvent,
    Base,
    DocumentVersion,
    JobState,
    Matter,
    MatterMembership,
    ProcessingJob,
    User,
    utc_now,
)
from blackcoat.ocr import OcrPage, OcrUnavailableError, PageOcr
from blackcoat.scan import ClamAvScanner, MalwareScanner, ScannerUnavailableError, ScanResult
from blackcoat.security import hash_password
from blackcoat.storage import LocalStorage, get_storage
from fastapi.testclient import TestClient
from pdf_fixture import build_image_pdf, build_pdf
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
BASE = "/api/v1/matters"
PASSWORD = "processing-test-password"  # noqa: S105 - synthetic test fixture only


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "storage_local_root": str(tmp_path / "objects"),
        "ocr_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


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


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


def seed(role: str = "contributor") -> str:
    with TestingSession() as db:
        staff = User(
            email="worker.staff@example.test",
            display_name="Worker Staff",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        matter = Matter(reference="JOB-1", title="Worker matter", jurisdiction="UP GST")
        db.add_all([staff, matter])
        db.flush()
        db.add(MatterMembership(matter_id=matter.id, user_id=staff.id, matter_role=role))
        db.commit()
        return matter.id


def sign_in() -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "worker.staff@example.test", "password": PASSWORD},
    )
    assert response.status_code == 200
    csrf = client.cookies.get("blackcoat_csrf")
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def upload(client: TestClient, headers: dict[str, str], matter_id: str, payload: bytes):
    return client.post(
        f"{BASE}/{matter_id}/documents/upload",
        data={"title": "Synthetic notice"},
        files={"file": ("notice.pdf", payload, "application/pdf")},
        headers=headers,
    )


class CleanScanner:
    name = "fake-clean"

    def scan(self, data: bytes) -> ScanResult:
        return ScanResult(clean=True, engine=self.name)


class InfectedScanner:
    name = "fake-infected"

    def scan(self, data: bytes) -> ScanResult:
        return ScanResult(clean=False, engine=self.name, signature="Eicar-Test-Signature")


class UnavailableScanner:
    name = "unavailable"

    def scan(self, data: bytes) -> ScanResult:
        raise ScannerUnavailableError("scanner offline")


class FakeOcr:
    def __init__(
        self,
        pages: list[OcrPage] | None = None,
        error: str | None = None,
    ) -> None:
        self.pages = pages or []
        self.error = error

    def ocr_pdf(self, data: bytes, page_numbers: list[int]) -> list[OcrPage]:
        if self.error:
            raise OcrUnavailableError(self.error)
        return [page for page in self.pages if page.page_number in page_numbers]


def run_next(
    settings: Settings,
    scanner: MalwareScanner,
    worker: str = "worker-1",
    ocr: PageOcr | None = None,
) -> bool:
    with TestingSession() as db:
        job = claim_next_job(db, settings, worker)
        if job is None:
            return False
        process_claimed_job(
            db,
            job,
            LocalStorage(settings.storage_local_root),
            scanner,
            settings,
            ocr,
        )
        return True


def run_all(settings: Settings, scanner: MalwareScanner) -> int:
    count = 0
    while run_next(settings, scanner):
        count += 1
    return count


def version_state(version_id: str) -> tuple[str, ProcessingJob]:
    with TestingSession() as db:
        version = db.get(DocumentVersion, version_id)
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.version_id == version_id))
        assert version is not None and job is not None
        return version.processing_state, job


def test_upload_stays_quarantined_until_the_worker_publishes_it(
    tmp_path: Path, settings: Settings
) -> None:
    matter_id = seed()
    client, headers = sign_in()
    payload = build_pdf(["Show cause notice", "Second page detail"])
    response = upload(client, headers, matter_id, payload)
    assert response.status_code == 201
    document = response.json()
    version = document["versions"][0]
    assert version["processing_state"] == "quarantined"

    state, job = version_state(version["id"])
    assert state == "quarantined"
    assert job.state == JobState.PENDING

    status = client.get(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/processing"
    )
    assert status.status_code == 200
    assert status.json()["state"] == "pending"
    assert status.json()["attempts"] == 0

    assert (
        client.get(
            f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/pages"
        ).status_code
        == 409
    )
    assert (
        client.get(
            f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/content"
        ).status_code
        == 409
    )

    assert run_all(settings, CleanScanner()) == 1
    state, job = version_state(version["id"])
    assert state == "available"
    assert job.state == JobState.SUCCEEDED

    pages = client.get(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/pages"
    )
    assert pages.status_code == 200
    assert [page["page_number"] for page in pages.json()] == [1, 2]
    download = client.get(
        f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/content"
    )
    assert download.status_code == 200
    assert download.content == payload

    timeline = client.get(f"{BASE}/{matter_id}/documents/{document['id']}/timeline").json()
    event_types = [event["event_type"] for event in timeline]
    assert "document.version_scan_clean" in event_types
    assert "document.version_extracted" in event_types

    # A second run must not duplicate pages or reopen a finished job.
    assert run_all(settings, CleanScanner()) == 0
    assert (
        len(
            client.get(
                f"{BASE}/{matter_id}/documents/{document['id']}/versions/{version['id']}/pages"
            ).json()
        )
        == 2
    )


def test_infected_file_is_rejected_and_never_downloadable(
    tmp_path: Path, settings: Settings
) -> None:
    matter_id = seed()
    client, headers = sign_in()
    document = upload(client, headers, matter_id, build_pdf(["infected"]))
    assert document.status_code == 201
    body = document.json()
    version_id = body["versions"][0]["id"]

    run_all(settings, InfectedScanner())
    state, job = version_state(version_id)
    assert state == "rejected"
    assert job.state == JobState.FAILED
    assert "Malware detected" in (job.last_error or "")
    assert (
        client.get(
            f"{BASE}/{matter_id}/documents/{body['id']}/versions/{version_id}/content"
        ).status_code
        == 409
    )
    with TestingSession() as db:
        events = [event.event_type for event in db.scalars(select(AuditEvent)).all()]
    assert "document.version_malware_detected" in events


def test_scanner_outage_keeps_the_file_quarantined_and_retries(
    tmp_path: Path, settings: Settings
) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(client, headers, matter_id, build_pdf(["retry"])).json()
    version_id = body["versions"][0]["id"]

    run_all(settings, UnavailableScanner())
    state, job = version_state(version_id)
    assert state == "quarantined"
    assert job.state == JobState.PENDING
    assert job.attempts == 1
    assert "scanner offline" in (job.last_error or "")

    # A later successful scan publishes the same file.
    with TestingSession() as db:
        stored = db.get(ProcessingJob, job.id)
        assert stored is not None
        stored.available_at = utc_now() - timedelta(seconds=1)
        db.commit()
    run_all(settings, CleanScanner())
    state, job = version_state(version_id)
    assert state == "available"
    assert job.state == JobState.SUCCEEDED


def test_unreadable_pdf_fails_terminally(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(
        client,
        headers,
        matter_id,
        b"%PDF-1.4\nthis is not a real pdf body\n%%EOF\n",
    ).json()
    version_id = body["versions"][0]["id"]
    run_all(settings, CleanScanner())
    state, job = version_state(version_id)
    assert state == "rejected"
    assert job.state == JobState.FAILED
    assert "Text extraction failed" in (job.last_error or "")


def test_expired_worker_lease_returns_the_job_to_the_queue(settings: Settings) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(client, headers, matter_id, build_pdf(["lease"])).json()
    version_id = body["versions"][0]["id"]

    with TestingSession() as db:
        claimed = claim_next_job(db, settings, "crashed-worker")
        assert claimed is not None
        claimed.lease_expires_at = utc_now() - timedelta(seconds=1)
        db.commit()
    with TestingSession() as db:
        assert recover_expired_jobs(db) == 1
    state, job = version_state(version_id)
    assert state == "quarantined"
    assert job.state == JobState.PENDING
    assert job.attempts == 1
    assert job.worker_id is None


def test_processing_status_requires_matter_access(settings: Settings) -> None:
    matter_id = seed(role="viewer")
    client, _headers = sign_in()
    body = upload(client, {"X-CSRF-Token": "invalid"}, matter_id, build_pdf(["auth"]))
    assert body.status_code == 403
    endpoint = f"{BASE}/{matter_id}/documents/missing/versions/missing/processing"
    assert TestClient(app).get(endpoint).status_code == 401
    assert client.get(endpoint).status_code == 404


def test_image_only_pdf_uses_ocr_and_is_marked_unverified(
    tmp_path: Path, settings: Settings
) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(client, headers, matter_id, build_image_pdf(["SCANNED DEMAND NOTICE"])).json()
    version_id = body["versions"][0]["id"]
    ocr = FakeOcr(
        [
            OcrPage(
                page_number=1,
                text="Scanned demand notice under section 74",
                confidence=48.5,
                uncertain=True,
                engine="tesseract",
                duration_ms=120,
            )
        ]
    )
    assert run_next(settings, CleanScanner(), ocr=ocr) is True
    state, job = version_state(version_id)
    assert state == "available"
    assert job.state == JobState.SUCCEEDED

    pages = client.get(
        f"{BASE}/{matter_id}/documents/{body['id']}/versions/{version_id}/pages"
    ).json()
    assert pages[0]["extraction_method"] == "ocr"
    assert pages[0]["ocr_confidence"] == 48.5
    assert pages[0]["uncertain"] is True
    assert pages[0]["verified"] is False
    assert "section 74" in pages[0]["text"]
    with TestingSession() as db:
        events = [event.event_type for event in db.scalars(select(AuditEvent)).all()]
    assert "document.ocr_uncertain" in events


def test_ocr_outage_keeps_the_file_quarantined(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(client, headers, matter_id, build_image_pdf(["SCANNED NOTICE"])).json()
    version_id = body["versions"][0]["id"]
    run_next(
        settings,
        CleanScanner(),
        ocr=FakeOcr(error="Tesseract is not installed or not on PATH"),
    )
    state, job = version_state(version_id)
    assert state == "quarantined"
    assert job.state == JobState.PENDING
    assert "OCR unavailable" in (job.last_error or "")


def test_ocr_timeout_without_text_rejects_the_version(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(client, headers, matter_id, build_image_pdf(["SCANNED NOTICE"])).json()
    version_id = body["versions"][0]["id"]
    run_next(
        settings,
        CleanScanner(),
        ocr=FakeOcr(
            [
                OcrPage(
                    page_number=1,
                    text="",
                    confidence=None,
                    uncertain=True,
                    engine="tesseract",
                    duration_ms=30000,
                    error="timeout",
                )
            ]
        ),
    )
    state, job = version_state(version_id)
    assert state == "rejected"
    assert job.state == JobState.FAILED


def test_stale_worker_cannot_write_after_a_new_lease(tmp_path: Path, settings: Settings) -> None:
    matter_id = seed()
    client, headers = sign_in()
    body = upload(client, headers, matter_id, build_pdf(["lease fencing test"])).json()
    version_id = body["versions"][0]["id"]
    with TestingSession() as db:
        stale_job = claim_next_job(db, settings, "worker-old")
        assert stale_job is not None
        stale_id = stale_job.id
        stale_fence = stale_job.fence
    with TestingSession() as db:
        current = db.get(ProcessingJob, stale_id)
        assert current is not None
        current.fence += 1
        current.worker_id = "worker-new"
        current.lease_expires_at = utc_now() + timedelta(seconds=300)
        db.commit()

    class StaleJob:
        id = stale_id
        fence = stale_fence
        worker_id = "worker-old"

    with TestingSession() as db:
        processed = process_claimed_job(
            db,
            StaleJob(),  # type: ignore[arg-type]
            LocalStorage(settings.storage_local_root),
            CleanScanner(),
            settings,
        )
    assert processed is False
    state, job = version_state(version_id)
    assert state == "quarantined"
    assert job.worker_id == "worker-new"
    assert job.fence == stale_fence + 1


def test_upload_backpressure_rejects_when_the_queue_is_full(
    tmp_path: Path, settings: Settings
) -> None:
    matter_id = seed()
    client, headers = sign_in()
    tight = make_settings(tmp_path, max_pending_jobs=1)
    app.dependency_overrides[get_settings] = lambda: tight
    assert upload(client, headers, matter_id, build_pdf(["first"])).status_code == 201
    blocked = upload(client, headers, matter_id, build_pdf(["second"]))
    assert blocked.status_code == 503
    assert blocked.headers["retry-after"] == "30"
    run_all(tight, CleanScanner())
    assert upload(client, headers, matter_id, build_pdf(["third"])).status_code == 201


def test_queue_metrics_report_depth(settings: Settings) -> None:
    matter_id = seed()
    client, headers = sign_in()
    assert upload(client, headers, matter_id, build_pdf(["queue metric"])).status_code == 201
    with TestingSession() as db:
        stats = queue_stats(db)
    assert stats["queue_pending"] == 1
    assert stats["queue_due"] == 1
    run_all(settings, CleanScanner())
    with TestingSession() as db:
        stats = queue_stats(db)
    assert stats["queue_pending"] == 0


def test_clamav_client_reports_clean_and_infected(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = iter([b"stream: OK\0", b"stream: Eicar-Test-Signature FOUND\0"])
    sent: list[bytes] = []

    class Connection:
        def __enter__(self) -> "Connection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def settimeout(self, value: float) -> None:
            return None

        def sendall(self, data: bytes) -> None:
            sent.append(data)

        def recv(self, size: int) -> bytes:
            return next(replies)

    monkeypatch.setattr(
        "blackcoat.scan.socket.create_connection", lambda *args, **kwargs: Connection()
    )
    scanner = ClamAvScanner("127.0.0.1", 3310, 1.0)
    assert scanner.scan(b"clean bytes").clean is True
    infected = scanner.scan(b"bad bytes")
    assert infected.clean is False
    assert infected.signature == "Eicar-Test-Signature"
    assert sent[0] == b"zINSTREAM\0"


def test_clamav_client_fails_closed_when_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr("blackcoat.scan.socket.create_connection", refuse)
    with pytest.raises(ScannerUnavailableError):
        ClamAvScanner("127.0.0.1", 3310, 1.0).scan(b"bytes")
