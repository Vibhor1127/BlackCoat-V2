"""Deterministic GST reconciliation engine and its matter-scoped runs."""

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.gst_reconciliation import DemandInput, GstRecord, reconcile_gst
from blackcoat.main import app
from blackcoat.models import AuditEvent, Base, GstReconciliationRun, Matter, MatterMembership, User
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

SCENARIOS = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "data"
        / "evaluation"
        / "gst_reconciliation_scenarios.json"
    ).read_text(encoding="utf-8")
)["scenarios"]

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(environment="test")
SECRET = "recon-test-password"  # noqa: S105 - synthetic test fixture only
BASE = "/api/v1/matters"


def scenario(key: str) -> dict:
    return next(row for row in SCENARIOS if row["key"] == key)


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def test_demand_of_564000_is_split_into_duplicate_and_unmatched_parts() -> None:
    data = scenario("demand_564000_discrepancy_562")
    records = [GstRecord.model_validate(row) for row in data["records"]]
    result = reconcile_gst(records, DemandInput.model_validate(data["demand"]), data["tax_period"])
    summary = result["summary"]
    assert summary["gross_potential_revenue_impact"] == "562.00"
    assert summary["unexplained_difference_total"] == "562.00"
    assert summary["liability_admitted"] is False
    assert summary["legal_entitlement_determined"] is False

    known_ids = {row.record_id for row in records}
    for entry in result["discrepancies"]:
        assert entry["requires_professional_review"] is True
        assert entry["records"]
        assert all(ref["record_id"] in known_ids for ref in entry["records"])

    amount = next(
        entry
        for entry in result["discrepancies"]
        if entry["kind"] == "amount_difference" and entry["invoice_no"] == "INV-1002"
    )
    assert amount["potential_revenue_impact"] == "562.00"
    assert amount["differences"]["total_tax"] == "562.00"

    clerical = next(
        entry
        for entry in result["discrepancies"]
        if entry["kind"] == "annual_return_difference" and entry["clerical_candidate"]
    )
    assert clerical["potential_revenue_impact"] == "0.00"
    assert {ref["source_type"] for ref in clerical["records"]} == {"gstr1", "gstr9"}

    demand = result["demand"]
    assert demand["demand_total"] == "564000.00"
    assert demand["duplicate_allegation_amount"] == "562.00"
    assert demand["duplicate_lines"][0]["duplicate_line_ids"] == ["d-2"]
    assert demand["matched_to_reconciled_difference"] == "562.00"
    assert demand["unmatched_demand_amount"] == "562876.00"
    assert demand["demand_minus_reconciled"] == "563438.00"
    assert demand["demand_correctness_determined"] is False


def test_supplier_amendment_keeps_both_periods_and_never_decides_entitlement() -> None:
    data = scenario("supplier_amendment_100_to_2")
    records = [GstRecord.model_validate(row) for row in data["records"]]
    result = reconcile_gst(records, tax_period="2024-07")
    entry = next(
        row for row in result["discrepancies"] if row["kind"] == "supplier_amendment_difference"
    )
    assert entry["potential_revenue_impact"] == "98.00"
    assert entry["differences"]["total_tax"] == "98.00"
    assert entry["tax_periods"] == ["2024-07", "2024-09"]
    assert {ref["source_type"] for ref in entry["records"]} == {
        "supplier_invoice",
        "supplier_amendment",
        "purchase_register",
        "gstr2b",
    }
    assert result["summary"]["gross_potential_revenue_impact"] == "98.00"
    assert result["summary"]["legal_entitlement_determined"] is False
    assert result["summary"]["liability_admitted"] is False
    assert "Entitlement is not determined" in entry["explanation"]


def test_money_validation_and_duplicate_records_use_exact_decimals() -> None:
    with pytest.raises(ValidationError):
        GstRecord.model_validate(
            {
                "record_id": "x-1",
                "source_type": "gstr1",
                "tax_period": "2024-07",
                "invoice_no": "INV-1",
                "cgst": "10.001",
            }
        )
    with pytest.raises(ValidationError):
        GstRecord.model_validate(
            {
                "record_id": "x-1",
                "source_type": "gstr1",
                "tax_period": "2024-07",
                "invoice_no": "INV-1",
                "cgst": "-1.00",
            }
        )
    base = {
        "source_type": "sales_register",
        "tax_period": "2024-07",
        "invoice_no": "INV-9",
        "supplier_gstin": "09AAAAA0000A1Z5",
        "taxable_value": "0.10",
        "cgst": "0.10",
        "sgst": "0.20",
    }
    records = [
        GstRecord.model_validate({**base, "record_id": "dup-1"}),
        GstRecord.model_validate({**base, "record_id": "dup-2"}),
    ]
    result = reconcile_gst(records)
    duplicate = result["discrepancies"][0]
    assert duplicate["kind"] == "duplicate_record"
    assert duplicate["differences"]["total_tax"] == "0.30"
    assert result["summary"]["duplicate_record_total"] == "0.30"
    assert {ref["record_id"] for ref in duplicate["records"]} == {"dup-1", "dup-2"}

    with pytest.raises(ValueError, match="distinct record_id"):
        reconcile_gst([records[0], records[0]])
    with pytest.raises(ValueError, match="At least one record"):
        reconcile_gst([])


def seed() -> dict[str, str]:
    with TestingSession() as db:
        owner = User(
            email="owner-recon@example.test",
            display_name="Owner",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        viewer = User(
            email="viewer-recon@example.test",
            display_name="Viewer",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        outsider = User(
            email="outsider-recon@example.test",
            display_name="Outsider",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        matter = Matter(reference="REC-1", title="Reconciliation matter", jurisdiction="UP GST")
        other = Matter(reference="REC-2", title="Other matter", jurisdiction="UP GST")
        db.add_all([owner, viewer, outsider, matter, other])
        db.flush()
        db.add_all(
            [
                MatterMembership(
                    matter_id=matter.id,
                    user_id=owner.id,
                    matter_role="owner",
                    professional_authority=True,
                ),
                MatterMembership(
                    matter_id=matter.id,
                    user_id=viewer.id,
                    matter_role="viewer",
                    professional_authority=False,
                ),
            ]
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


def test_reconciliation_run_endpoint_persists_result_and_stays_isolated() -> None:
    ids = seed()
    data = scenario("demand_564000_discrepancy_562")
    client, headers = session("owner-recon@example.test")
    endpoint = f"{BASE}/{ids['matter']}/reconciliation/runs"
    body = {
        "tax_period": data["tax_period"],
        "records": data["records"],
        "demand": data["demand"],
    }
    response = client.post(endpoint, json=body, headers=headers)
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed"
    assert run["result"]["summary"]["gross_potential_revenue_impact"] == "562.00"
    assert run["result"]["demand"]["demand_total"] == "564000.00"

    listed = client.get(endpoint, headers=headers)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [run["id"]]
    detail = client.get(f"{endpoint}/{run['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["result"]["demand"]["duplicate_allegation_amount"] == "562.00"

    with TestingSession() as db:
        assert db.query(GstReconciliationRun).count() == 1
        event = db.query(AuditEvent).filter_by(event_type="reconciliation.run_created").one()
        assert event.matter_id == ids["matter"]

    bad = client.post(
        endpoint,
        json={
            "records": [
                {
                    "record_id": "bad-1",
                    "source_type": "gstr1",
                    "tax_period": "2024-07",
                    "invoice_no": "INV-1",
                    "cgst": "1.999",
                }
            ]
        },
        headers=headers,
    )
    assert bad.status_code == 422

    empty = client.post(endpoint, json={"records": []}, headers=headers)
    assert empty.status_code == 422

    viewer, viewer_headers = session("viewer-recon@example.test")
    assert viewer.get(endpoint, headers=viewer_headers).status_code == 200
    assert viewer.post(endpoint, json=body, headers=viewer_headers).status_code == 403

    outsider, outsider_headers = session("outsider-recon@example.test")
    assert outsider.get(endpoint, headers=outsider_headers).status_code == 404
    assert outsider.post(endpoint, json=body, headers=outsider_headers).status_code == 404
    assert (
        client.get(f"{BASE}/{ids['other']}/reconciliation/runs", headers=headers).status_code == 404
    )


def test_gstr2a_2b_itc_and_note_reconciliation_keep_one_transaction_once() -> None:
    records = [
        GstRecord(
            record_id="pr-1",
            source_type="purchase_register",
            tax_period="2024-07",
            invoice_no="INV-1",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="180.00",
            source_reference="ITC register line 1",
        ),
        GstRecord(
            record_id="2b-1",
            source_type="gstr2b",
            tax_period="2024-07",
            invoice_no="INV-1",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            igst="180.00",
        ),
        GstRecord(
            record_id="2a-1",
            source_type="gstr2a",
            tax_period="2024-07",
            invoice_no="INV-1",
            supplier_gstin="09AAAAA0000A1Z5",
            taxable_value="1000.00",
            cgst="90.00",
            sgst="90.00",
        ),
        GstRecord(
            record_id="cn-1",
            source_type="credit_note",
            tax_period="2024-08",
            invoice_no="CN-1",
            supplier_gstin="09AAAAA0000A1Z5",
            amendment_of="INV-1",
            taxable_value="100.00",
            igst="18.00",
            source_reference="Credit note CN-1",
        ),
        GstRecord(
            record_id="dn-9",
            source_type="debit_note",
            tax_period="2024-08",
            invoice_no="DN-9",
            supplier_gstin="09AAAAA0000A1Z5",
            amendment_of="INV-404",
            taxable_value="50.00",
            igst="9.00",
        ),
    ]
    result = reconcile_gst(records, tax_period="2024-07")
    kinds = {(row["kind"], row["invoice_no"]) for row in result["discrepancies"]}
    assert ("tax_head_misallocation", "INV-1") in kinds
    assert ("debit_note_without_original", "INV-404") in kinds
    credit = next(row for row in result["notes"] if row["note"]["record_id"] == "cn-1")
    assert credit["status"] == "matched_original"
    assert credit["cross_period"] is True
    assert credit["original"]["record_id"] == "pr-1"
    assert credit["differences"]["total_tax"] == "162.00"
    debit = next(row for row in result["notes"] if row["note"]["record_id"] == "dn-9")
    assert debit["status"] == "missing_original"
    assert result["summary"]["clerical_candidate_total"] == "720.00"
    assert result["summary"]["liability_admitted"] is False
    assert result["summary"]["legal_entitlement_determined"] is False


def test_reconciliation_notes_need_roles_records_and_preserve_no_admission() -> None:
    ids = seed()
    data = scenario("demand_564000_discrepancy_562")
    client, headers = session("owner-recon@example.test")
    viewer, viewer_headers = session("viewer-recon@example.test")
    outsider, outsider_headers = session("outsider-recon@example.test")
    base = f"{BASE}/{ids['matter']}/reconciliation"
    run = client.post(
        f"{base}/runs",
        json={
            "tax_period": data["tax_period"],
            "records": data["records"],
            "demand": data["demand"],
        },
        headers=headers,
    ).json()
    notes_endpoint = f"{base}/runs/{run['id']}/notes"

    assert (
        viewer.post(
            notes_endpoint,
            json={"kind": "staff_observation", "text": "Ledger page 4 needs a fresh scan."},
            headers=viewer_headers,
        ).status_code
        == 403
    )
    observation = client.post(
        notes_endpoint,
        json={"kind": "staff_observation", "text": "Ledger page 4 needs a fresh scan."},
        headers=headers,
    )
    assert observation.status_code == 201, observation.text
    assert observation.json()["decision"] is None
    bad_decision = client.post(
        notes_endpoint,
        json={
            "kind": "staff_observation",
            "text": "Staff cannot record a professional decision.",
            "decision": "no_liability_admitted",
        },
        headers=headers,
    )
    assert bad_decision.status_code == 422
    missing_decision = client.post(
        notes_endpoint,
        json={"kind": "advocate_review", "text": "Reviewed the duplicate allegation."},
        headers=headers,
    )
    assert missing_decision.status_code == 422
    review = client.post(
        notes_endpoint,
        json={
            "kind": "advocate_review",
            "text": "Duplicate allegation noted; no amount is admitted.",
            "decision": "no_liability_admitted",
        },
        headers=headers,
    )
    assert review.status_code == 201, review.text
    assert review.json()["decision"] == "no_liability_admitted"
    listed = viewer.get(notes_endpoint, headers=viewer_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 2
    assert outsider.get(notes_endpoint, headers=outsider_headers).status_code == 404
    assert (
        client.post(
            f"{base}/runs/missing-run/notes",
            json={"kind": "staff_observation", "text": "This run does not exist at all."},
            headers=headers,
        ).status_code
        == 404
    )
    scenarios = viewer.get(f"{base}/scenarios", headers=viewer_headers)
    assert scenarios.status_code == 200
    assert len(scenarios.json()) == 2
    assert all(row["notice"] for row in scenarios.json())
    assert outsider.get(f"{base}/scenarios", headers=outsider_headers).status_code == 404
