"""The methodology baseline must stay complete, ordered and non-authoritative."""

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.methodology import (
    DEFAULT_METHODOLOGY,
    MethodologyError,
    load_methodology,
)
from blackcoat.models import Base, User
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

BASELINE = Path(DEFAULT_METHODOLOGY)
engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
PASSWORD = "methodology-test-password"  # noqa: S105 - synthetic test fixture only


def _payload() -> dict:
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "methodology.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_baseline_records_the_full_investigation_sequence() -> None:
    method = load_methodology(BASELINE)
    assert method.authority == "professional_experience"
    assert method.baseline == "advocate-methodology-v1"
    assert method.captured_on == "2026-12-13"
    assert len(method.investigation_sequence) == 20
    assert [step.step for step in method.investigation_sequence] == list(range(1, 21))
    assert method.investigation_sequence[0].id == "identify_proceedings"
    assert method.investigation_sequence[-1].id == "advocate_final_approval"
    assert "not law" in method.notice


def test_baseline_covers_facts_lifecycle_and_review() -> None:
    method = load_methodology(BASELINE)
    assert len(method.fact_classes) == 10
    assert "ai_hypothesis" in method.fact_classes
    assert "staff_preliminary_conclusion" in method.fact_classes
    assert "documentary_evidence" in method.fact_classes
    assert "candidate_fact" in method.fact_classes
    assert len(method.matter_stages) == 19
    assert method.stage_index("notice_received") == 0
    assert method.stage_index("no_such_stage") is None
    assert len(method.review_dimensions) == 15
    assert method.stage_index("final_approval") < method.stage_index("authorized_filing_or_export")


def test_no_boundary_lets_the_ai_act_alone() -> None:
    method = load_methodology(BASELINE)
    assert len(method.authorization_boundaries) == 9
    for item in method.authorization_boundaries:
        assert item.requires == "advocate_approval"
        assert item.ai_may_execute is False
    assert method.boundary("file_or_export") is not None
    assert method.boundary("post_to_social_media") is None


def test_practitioner_claims_start_unverified_and_block_drafting() -> None:
    method = load_methodology(BASELINE)
    assert method.verification_items
    assert all(item.status == "unverified" for item in method.verification_items)
    assert all(item.blocks_drafting for item in method.unverified)
    ids = {item.id for item in method.verification_items}
    for required in (
        "reassessment_limitation",
        "reassessment_approval_authority",
        "remand_powers",
        "statutory_pre_deposit",
        "tribunal_stay_conditions",
        "mens_rea_requirements",
        "nri_tax_exemptions",
        "retrospective_applicability",
    ):
        assert required in ids
    assert method.unverified == method.verification_items


def test_baseline_rejects_a_statutory_authority_claim(tmp_path: Path) -> None:
    payload = _payload()
    payload["authority"] = "statute"
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))


def test_baseline_rejects_a_skipped_or_reordered_step(tmp_path: Path) -> None:
    payload = _payload()
    payload["investigation_sequence"][2]["step"] = 4
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))

    payload = _payload()
    payload["investigation_sequence"] = payload["investigation_sequence"][:5]
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))


def test_baseline_rejects_a_dangling_dependency(tmp_path: Path) -> None:
    payload = _payload()
    payload["investigation_sequence"][9]["requires"] = ["no_such_step"]
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))


def test_baseline_rejects_a_missing_fact_class_or_lifecycle_stage(tmp_path: Path) -> None:
    payload = _payload()
    payload["fact_classes"] = [
        item for item in payload["fact_classes"] if item["id"] != "unresolved_question"
    ]
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))

    payload = _payload()
    payload["matter_stages"] = [
        stage for stage in payload["matter_stages"] if stage != "independent_review"
    ]
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))

    payload = _payload()
    payload["review_dimensions"] = [
        item for item in payload["review_dimensions"] if item != "unaddressed_adverse_authority"
    ]
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))


def test_baseline_rejects_a_boundary_without_advocate_approval(tmp_path: Path) -> None:
    payload = _payload()
    payload["authorization_boundaries"][0]["requires"] = "staff_approval"
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))


def _override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture
def api_client() -> Generator[TestClient, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: Settings(environment="test")
    with TestingSession() as db:
        db.add(
            User(
                email="method.reviewer@example.test",
                display_name="method reviewer",
                password_hash=hash_password(PASSWORD),
                role="staff",
            )
        )
        db.commit()
    client = TestClient(app)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "method.reviewer@example.test", "password": PASSWORD},
        ).status_code
        == 200
    )
    yield client
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def test_methodology_endpoints_require_login_and_expose_the_queue(
    api_client: TestClient,
) -> None:
    anonymous = TestClient(app)
    assert anonymous.get("/api/v1/practice/methodology").status_code == 401

    response = api_client.get("/api/v1/practice/methodology")
    assert response.status_code == 200
    body = response.json()
    assert body["authority"] == "professional_experience"
    assert body["status"] == "draft_pending_advocate_signoff"
    assert len(body["investigation_sequence"]) == 20
    assert len(body["matter_stages"]) == 19
    assert all(not item["ai_may_execute"] for item in body["authorization_boundaries"])

    queue = api_client.get("/api/v1/practice/methodology/verification-queue")
    assert queue.status_code == 200
    items = queue.json()
    assert items
    assert all(item["status"] == "unverified" for item in items)
    assert all(item["blocks_drafting"] for item in items)


def test_verified_claim_requires_a_governed_source(tmp_path: Path) -> None:
    payload = _payload()
    payload["verification_items"][0]["status"] = "verified"
    with pytest.raises(MethodologyError):
        load_methodology(_write(tmp_path, payload))

    payload["verification_items"][0]["verified_against"] = "CGST Act 2017 s. 9, hash c4dbd51f"
    method = load_methodology(_write(tmp_path, payload))
    assert method.verification_items[0].status == "verified"
    assert method.verification_items[0].blocks_drafting is False
