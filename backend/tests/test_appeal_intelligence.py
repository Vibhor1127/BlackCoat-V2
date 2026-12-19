"""GST and Income Tax appeal lifecycle records with blocked statutory rates."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.models import Base, Matter, MatterMembership, User
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(environment="test")
SECRET = "appeal-test-password"  # noqa: S105 - synthetic test fixture only
API = "/api/v1"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> dict[str, str]:
    with TestingSession() as db:
        people = {
            role: User(
                email=f"{role}@appeal.test",
                display_name=role.title(),
                password_hash=hash_password(SECRET),
                role="staff",
            )
            for role in ("owner", "staff", "viewer", "outsider")
        }
        matter = Matter(reference="AP-1", title="Appeal matter", jurisdiction="UP GST")
        other = Matter(reference="AP-2", title="Other appeal matter", jurisdiction="UP GST")
        db.add_all([*people.values(), matter, other])
        db.flush()
        for role, matter_role, authority in (
            ("owner", "owner", True),
            ("staff", "contributor", False),
            ("viewer", "viewer", False),
        ):
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=people[role].id,
                    matter_role=matter_role,
                    professional_authority=authority,
                )
            )
        db.add(
            MatterMembership(
                matter_id=other.id,
                user_id=people["outsider"].id,
                matter_role="owner",
                professional_authority=True,
            )
        )
        db.commit()
        return {"matter": matter.id, "other": other.id}


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": SECRET})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def test_procedural_branches_are_options_and_regimes_stay_separate() -> None:
    seed()
    owner, headers = session("owner@appeal.test")
    outsider, outsider_headers = session("outsider@appeal.test")
    base = f"{API}/matters/{{}}/appeal-intelligence"
    matter_id = seed_matter(owner)
    gst = owner.get(base.format(matter_id) + "/branches?regime=gst", headers=headers)
    assert gst.status_code == 200
    keys = [row["key"] for row in gst.json()["branches"]["gst"]]
    for expected in (
        "scrutiny",
        "asmt10_reply",
        "show_cause",
        "drc01_reply",
        "drc06",
        "adjudication_drc07",
        "ex_parte_order",
        "rectification",
        "first_appeal",
        "delay_condonation",
        "pre_deposit",
        "gstat",
        "further_judicial_remedy",
        "favourable_order_refund_followup",
    ):
        assert expected in keys
    assert gst.json()["sequence_is_mandatory"] is False
    both = owner.get(base.format(matter_id) + "/branches?regime=income_tax", headers=headers)
    assert both.status_code == 200
    assert set(both.json()["branches"]) == {"income_tax_1961", "income_tax_2025"}
    separate = owner.get(
        base.format(matter_id) + "/branches?regime=income_tax_2025", headers=headers
    )
    assert list(separate.json()["branches"]) == ["income_tax_2025"]
    assert (
        outsider.get(
            base.format(matter_id) + "/branches?regime=gst", headers=outsider_headers
        ).status_code
        == 404
    )


def seed_matter(client: TestClient) -> str:
    with TestingSession() as db:
        return db.query(Matter).filter(Matter.reference == "AP-1").one().id


def test_remedy_assessment_is_never_selected_and_needs_advocate_decision() -> None:
    seed()
    matter_id = seed_matter(TestClient(app))
    owner, headers = session("owner@appeal.test")
    staff, staff_headers = session("staff@appeal.test")
    viewer, viewer_headers = session("viewer@appeal.test")
    base = f"{API}/matters/{matter_id}/appeal-intelligence"
    payload = {
        "regime": "gst",
        "proceeding_stage": "post_order",
        "remedy_option": "rectification",
        "reasons": ["Arithmetic error appears on the face of the record."],
        "supporting_evidence": ["Document version V1 page 2."],
        "unresolved_requirements": ["Check the applicable limitation provision."],
    }
    created = staff.post(f"{base}/remedy-assessments", json=payload, headers=staff_headers)
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["suitability"] == "not_concluded"
    assert record["professional_decision"] == "pending"
    assert record["remedy_selected_automatically"] is False
    assert record["version"] == 1
    refused = staff.post(
        f"{base}/remedy-assessments/{record['id']}/decision",
        json={
            "decision": "supported_by_advocate",
            "note": "Staff cannot record a professional decision.",
            "expected_version": 1,
        },
        headers=staff_headers,
    )
    assert refused.status_code == 403
    decided = owner.post(
        f"{base}/remedy-assessments/{record['id']}/decision",
        json={
            "decision": "supported_by_advocate",
            "note": "Rectification considered on record; appeal limitation also reviewed.",
            "expected_version": 1,
        },
        headers=headers,
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["professional_decision"] == "supported_by_advocate"
    assert decided.json()["version"] == 2
    stale = owner.post(
        f"{base}/remedy-assessments/{record['id']}/decision",
        json={
            "decision": "not_preferred",
            "note": "Stale version must not overwrite the decision.",
            "expected_version": 1,
        },
        headers=headers,
    )
    assert stale.status_code == 409
    assert viewer.post(
        f"{base}/remedy-assessments", json=payload, headers=viewer_headers
    ).status_code in {
        401,
        403,
    }


def test_delay_condonation_is_calendar_aware_and_never_invents_a_cause() -> None:
    seed()
    matter_id = seed_matter(TestClient(app))
    owner, headers = session("owner@appeal.test")
    base = f"{API}/matters/{matter_id}/appeal-intelligence"
    created = owner.post(
        f"{base}/delay-condonation",
        json={
            "order_date": "2026-01-05",
            "communication_date": "2026-01-10",
            "statutory_version": "CGST Act, 2017, s. 107 as recorded (unverified)",
            "proposed_filing_date": "2026-02-09",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["delay_days"] == 30
    assert record["delay_basis"] == "communication_date_to_proposed_filing_date"
    assert record["affidavit_required"] is True
    assert record["affidavit_facts_recorded"] is False
    assert record["limitation_conclusion"] == "not_concluded"
    assert any("cause of delay" in row for row in record["missing_information"])
    assert any("Affidavit" in row for row in record["missing_information"])
    assert record["reasons"] == []
    assert record["rectification_does_not_extend_limitation_presumed"] is False
    # A communication date before the order date is flagged, not silently accepted.
    flagged = owner.post(
        f"{base}/delay-condonation",
        json={
            "order_date": "2026-01-10",
            "communication_date": "2026-01-05",
            "actual_filing_date": "2026-01-06",
        },
        headers=headers,
    )
    assert flagged.status_code == 201
    assert any("before the order date" in row for row in flagged.json()["missing_information"])
    invalid = owner.post(
        f"{base}/delay-condonation",
        json={"order_date": "10/01/2026", "communication_date": "2026-13-40"},
        headers=headers,
    )
    assert invalid.status_code == 422


def test_pre_deposit_uses_exact_decimals_and_blocks_unverified_rate() -> None:
    seed()
    matter_id = seed_matter(TestClient(app))
    owner, headers = session("owner@appeal.test")
    base = f"{API}/matters/{matter_id}/appeal-intelligence"
    payload = {
        "regime": "gst",
        "proceeding_stage": "first_appeal",
        "tax_period": "2024-07",
        "lines": [
            {
                "tax_head": "cgst",
                "component": "tax",
                "admitted_amount": "100.10",
                "disputed_amount": "200.20",
                "previous_deposit_amount": "10.05",
            },
            {
                "tax_head": "sgst",
                "component": "tax",
                "admitted_amount": "100.10",
                "disputed_amount": "200.20",
            },
            {
                "tax_head": "cgst",
                "component": "interest",
                "admitted_amount": "0",
                "disputed_amount": "20.10",
            },
            {
                "tax_head": "cgst",
                "component": "penalty",
                "admitted_amount": "0",
                "disputed_amount": "50.05",
            },
        ],
    }
    result = owner.post(f"{base}/pre-deposit/calculate", json=payload, headers=headers)
    assert result.status_code == 201, result.text
    data = result.json()
    assert data["calculation_status"] == "blocked"
    assert data["calculated_deposit"] is None
    assert any("s. 107(6)" in row for row in data["missing_authority"])
    totals = data["totals"]
    assert totals["admitted_amount"] == "200.20"
    assert totals["disputed_amount"] == "470.55"
    assert totals["previous_deposit_amount"] == "10.05"
    assert totals["demand_total"] == "670.75"
    assert totals["by_tax_head"] == {"cgst": "370.45", "sgst": "300.30"}
    assert totals["by_component"] == {"interest": "20.10", "penalty": "50.05", "tax": "600.60"}
    assert len(data["records"]) == 4
    assert all(row["calculated_deposit"] is None for row in data["records"])
    listed = owner.get(f"{base}/pre-deposit", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 4

    income_payload = {
        "regime": "income_tax_2025",
        "lines": [
            {
                "tax_head": "tax",
                "component": "tax",
                "admitted_amount": "0",
                "disputed_amount": "1000000.00",
            }
        ],
    }
    income = owner.post(f"{base}/pre-deposit/calculate", json=income_payload, headers=headers)
    assert income.status_code == 201
    assert any("Income-tax Act, 2025" in row for row in income.json()["missing_authority"])
    assert income.json()["calculation_status"] == "blocked"
    negative = owner.post(
        f"{base}/pre-deposit/calculate",
        json={
            "regime": "gst",
            "lines": [{"tax_head": "cgst", "disputed_amount": "-5"}],
        },
        headers=headers,
    )
    assert negative.status_code == 422
