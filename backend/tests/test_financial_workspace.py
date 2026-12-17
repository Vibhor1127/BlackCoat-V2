"""Income Tax workspace, governed import, learning and admin model configuration."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Generator
from pathlib import Path
from zipfile import ZipFile

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.financial_import import preview_import
from blackcoat.main import app
from blackcoat.models import (
    Base,
    InvestigationFinding,
    Matter,
    MatterMembership,
    User,
)
from blackcoat.security import hash_password
from blackcoat.storage import LocalStorage, get_storage
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(_env_file=None, environment="test")
PASSWORD = "workspace-test-password"  # noqa: S105
BASE = "/api/v1"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database(tmp_path: Path) -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    storage = LocalStorage(tmp_path / "storage")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_storage] = lambda: storage
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)
    app.dependency_overrides.pop(get_storage, None)


def seed() -> dict[str, str]:
    with TestingSession() as db:
        owner = User(
            email="owner-fw@example.test",
            display_name="Owner",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        admin = User(
            email="admin-fw@example.test",
            display_name="Admin",
            password_hash=hash_password(PASSWORD),
            role="admin",
        )
        viewer = User(
            email="viewer-fw@example.test",
            display_name="Viewer",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        outsider = User(
            email="outsider-fw@example.test",
            display_name="Outsider",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        matter = Matter(reference="FW-1", title="Financial workspace", jurisdiction="India")
        other = Matter(reference="FW-2", title="Other matter", jurisdiction="India")
        db.add_all([owner, admin, viewer, outsider, matter, other])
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
                MatterMembership(
                    matter_id=other.id,
                    user_id=outsider.id,
                    matter_role="owner",
                    professional_authority=True,
                ),
            ]
        )
        db.commit()
        return {"matter": matter.id, "other": other.id, "owner": owner.id}


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def load_scenario() -> dict:
    path = Path(__file__).resolve().parents[2] / "data" / "evaluation" / "income_tax_scenarios.json"
    return json.loads(path.read_text(encoding="utf-8"))["scenarios"][0]


def test_income_tax_workspace_keeps_forty_two_lakh_as_investigation_lead_and_isolates() -> None:
    ids = seed()
    scenario = load_scenario()
    client, headers = session("owner-fw@example.test")
    endpoint = f"{BASE}/matters/{ids['matter']}/income-tax"
    scenarios = client.get(f"{endpoint}/scenarios", headers=headers)
    assert scenarios.status_code == 200
    assert scenarios.json()[0]["key"] == "fifty_lakh_credits_eight_lakh_declared"

    body = {
        key: scenario[key]
        for key in (
            "taxpayer_label",
            "assessment_year",
            "financial_year",
            "declared_income",
            "bank_transactions",
            "account_statements",
        )
    }
    response = client.post(f"{endpoint}/runs", json=body, headers=headers)
    assert response.status_code == 201, response.text
    run = response.json()
    summary = run["result"]["summary"]
    assert summary["bank_credit_total"] == "5000000.00"
    assert summary["declared_income"] == "800000.00"
    assert summary["difference_credits_over_declared_income"] == "4200000.00"
    assert summary["unexplained_credit_total"] == "500000.00"
    assert summary["own_account_transfer_credit_total"] == "1500000.00"
    assert summary["external_bank_credits"] == "3500000.00"
    assert summary["difference_is_not_automatically_income"] is True
    assert summary["taxability_determined"] is False
    assert summary["liability_admitted"] is False
    statements = {
        row["account_identity"]: row for row in run["result"]["bank_reconciliation_statement"]
    }
    assert statements["HDFC-CURRENT-001"]["balance_difference"] == "0.00"
    assert statements["HDFC-CURRENT-001"]["status"] == "reconciled_movement"
    assert run["result"]["day_book"][0]["original_narration"] == "NEFT CR INV-100 SALE"

    listed = client.get(f"{endpoint}/runs", headers=headers)
    assert listed.status_code == 200 and len(listed.json()) == 1

    viewer, viewer_headers = session("viewer-fw@example.test")
    assert viewer.get(f"{endpoint}/runs", headers=viewer_headers).status_code == 200
    assert viewer.post(f"{endpoint}/runs", json=body, headers=viewer_headers).status_code == 403

    outsider, outsider_headers = session("outsider-fw@example.test")
    assert outsider.get(f"{endpoint}/runs", headers=outsider_headers).status_code == 404

    # Staff observation and advocate correction are separated.
    notes = f"{endpoint}/runs/{run['id']}/notes"
    observation = client.post(
        notes,
        json={"kind": "staff_observation", "transaction_id": "T5", "text": "Ask for cash source."},
        headers=headers,
    )
    assert observation.status_code == 201
    assert (
        client.post(
            notes,
            json={
                "kind": "advocate_correction",
                "transaction_id": "T5",
                "text": "Cash deposit needs client evidence before any taxability view.",
            },
            headers=headers,
        ).status_code
        == 201
    )
    bad_txn = client.post(
        notes,
        json={"kind": "staff_observation", "transaction_id": "NOPE", "text": "Unknown row."},
        headers=headers,
    )
    assert bad_txn.status_code == 422
    assert (
        viewer.post(
            notes,
            json={"kind": "staff_observation", "text": "Viewer cannot write."},
            headers=viewer_headers,
        ).status_code
        == 403
    )
    assert outsider.get(notes, headers=outsider_headers).status_code == 404


def test_financial_import_preview_confirm_preserves_original_and_reports_duplicates() -> None:
    ids = seed()
    client, headers = session("owner-fw@example.test")
    endpoint = f"{BASE}/matters/{ids['matter']}/financial-imports"
    adapters = client.get(f"{endpoint}/adapters", headers=headers)
    assert adapters.status_code == 200
    keys = {row["key"] for row in adapters.json()}
    assert {
        "bank_statement_csv",
        "bank_statement_xlsx",
        "gstr1",
        "gstr3b",
        "gstr9",
        "gstr2a",
        "gstr2b",
        "ais",
        "tis",
        "form26as",
        "bank_statement_pdf",
    } <= keys
    pdf_adapter = next(row for row in adapters.json() if row["key"] == "bank_statement_pdf")
    assert pdf_adapter["supported"] is False and pdf_adapter["requires_review"] is True

    csv_data = (
        b"Date,Narration,Debit,Credit,Account,Reference\n"
        b"01-04-2024,Opening sale receipt,0.00,10000.00,ACC-1,R-1\n"
        b"31-13-2024,Bad date row,0.00,100.00,ACC-1,R-2\n"
        b"02-04-2024,Bad amount row,0.00,abc,ACC-1,R-3\n"
        b"01-04-2024,Opening sale receipt,0.00,10000.00,ACC-1,R-1\n"
    )
    mapping = {
        "transaction_date": "Date",
        "narration": "Narration",
        "debit": "Debit",
        "credit": "Credit",
        "account_identity": "Account",
        "transaction_reference": "Reference",
    }
    missing_mapping = client.post(
        f"{endpoint}/preview",
        headers=headers,
        data={"adapter": "bank_statement_csv", "column_mapping": "{}"},
        files={"file": ("bank.csv", csv_data, "text/csv")},
    )
    assert missing_mapping.status_code == 422

    preview = client.post(
        f"{endpoint}/preview",
        headers=headers,
        data={
            "adapter": "bank_statement_csv",
            "column_mapping": json.dumps(mapping),
            "date_format": "%d-%m-%Y",
        },
        files={"file": ("bank.csv", csv_data, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["accepted_count"] == 1
    assert body["rejected_count"] == 2
    assert body["duplicate_count"] == 1
    assert body["accepted_rows"][0]["normalized"]["transaction_date"] == "2024-04-01"
    assert body["accepted_rows"][0]["normalized"]["credit"] == "10000.00"
    assert body["rejected_rows"][0]["reason"]
    assert body["original_preserved"] is True
    assert body["ready_to_confirm"] is True

    no_confirm = client.post(
        f"{endpoint}/confirm",
        headers=headers,
        data={
            "filename": "bank.csv",
            "adapter": "bank_statement_csv",
            "sha256": body["sha256"],
            "column_mapping": json.dumps(mapping),
            "date_format": "%d-%m-%Y",
            "confirmed": "false",
        },
        files={"file": ("bank.csv", csv_data, "text/csv")},
    )
    assert no_confirm.status_code == 422

    wrong_hash = client.post(
        f"{endpoint}/confirm",
        headers=headers,
        data={
            "filename": "bank.csv",
            "adapter": "bank_statement_csv",
            "sha256": "0" * 64,
            "column_mapping": json.dumps(mapping),
            "date_format": "%d-%m-%Y",
            "confirmed": "true",
        },
        files={"file": ("bank.csv", csv_data, "text/csv")},
    )
    assert wrong_hash.status_code == 422

    confirmed = client.post(
        f"{endpoint}/confirm",
        headers=headers,
        data={
            "filename": "bank.csv",
            "adapter": "bank_statement_csv",
            "sha256": body["sha256"],
            "column_mapping": json.dumps(mapping),
            "date_format": "%d-%m-%Y",
            "confirmed": "true",
        },
        files={"file": ("bank.csv", csv_data, "text/csv")},
    )
    assert confirmed.status_code == 201, confirmed.text
    saved = confirmed.json()
    assert saved["sha256"] == hashlib.sha256(csv_data).hexdigest()
    assert saved["accepted_rows"][0]["source_reference"].startswith("bank.csv row 2")
    storage = app.dependency_overrides[get_storage]()
    assert storage.get(saved["storage_key"]) == csv_data
    assert saved["original_preserved"] is True

    duplicate_file = client.post(
        f"{endpoint}/confirm",
        headers=headers,
        data={
            "filename": "bank.csv",
            "adapter": "bank_statement_csv",
            "sha256": body["sha256"],
            "column_mapping": json.dumps(mapping),
            "date_format": "%d-%m-%Y",
            "confirmed": "true",
        },
        files={"file": ("bank.csv", csv_data, "text/csv")},
    )
    assert duplicate_file.status_code == 409

    # A different file with the same transaction is flagged as a duplicate, not imported silently.
    second_csv = (
        b"Date,Narration,Debit,Credit,Account,Reference\n"
        b"01-04-2024,Opening sale receipt,0.00,10000.00,ACC-1,R-1\n"
    )
    second_preview = client.post(
        f"{endpoint}/preview",
        headers=headers,
        data={
            "adapter": "bank_statement_csv",
            "column_mapping": json.dumps(mapping),
            "date_format": "%d-%m-%Y",
        },
        files={"file": ("bank2.csv", second_csv, "text/csv")},
    )
    assert second_preview.status_code == 200
    assert second_preview.json()["accepted_count"] == 0
    assert second_preview.json()["duplicate_count"] == 1
    assert second_preview.json()["ready_to_confirm"] is False

    batches = client.get(endpoint, headers=headers)
    assert batches.status_code == 200
    assert len(batches.json()) == 1
    assert batches.json()[0]["preview"]["original_not_modified"] is True


def test_xlsx_import_and_unsupported_pdf_preview_stay_deterministic() -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1">'
        '<c r="A1" t="inlineStr"><is><t>Date</t></is></c>'
        '<c r="B1" t="inlineStr"><is><t>Narration</t></is></c>'
        '<c r="C1" t="inlineStr"><is><t>Debit</t></is></c>'
        '<c r="D1" t="inlineStr"><is><t>Credit</t></is></c>'
        '<c r="E1" t="inlineStr"><is><t>Account</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>2024-05-01</t></is></c>'
        '<c r="B2" t="inlineStr"><is><t>Sales receipt</t></is></c>'
        '<c r="C2"><v>0.00</v></c><c r="D2"><v>2500.50</v></c>'
        '<c r="E2" t="inlineStr"><is><t>ACC-X</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", xml)
    data = buffer.getvalue()
    mapping = {
        "transaction_date": "Date",
        "narration": "Narration",
        "debit": "Debit",
        "credit": "Credit",
        "account_identity": "Account",
    }
    preview = preview_import(
        data,
        filename="bank.xlsx",
        adapter_key="bank_statement_xlsx",
        column_mapping=mapping,
    )
    assert preview["accepted_count"] == 1
    assert preview["accepted_rows"][0]["normalized"]["credit"] == "2500.50"
    assert preview["accepted_rows"][0]["normalized"]["narration"] == "Sales receipt"

    manual = preview_import(
        b"%PDF-1.4 synthetic",
        filename="statement.pdf",
        adapter_key="bank_statement_pdf",
        column_mapping={},
    )
    assert manual["supported"] is False
    assert manual["requires_review"] is True
    assert manual["original_preserved"] is False
    assert manual["ready_to_confirm"] is False


def test_admin_config_never_returns_secrets_and_requires_approved_model() -> None:
    seed()
    staff, staff_headers = session("owner-fw@example.test")
    assert staff.get(f"{BASE}/admin/ai/config").status_code == 403

    admin, headers = session("admin-fw@example.test")
    current = admin.get(f"{BASE}/admin/ai/config", headers=headers)
    assert current.status_code == 200, current.text
    body = current.json()
    assert body["api_key_returned"] is False
    assert body["api_key_configured"] is False
    assert body["enabled"] is False
    assert body["embedding_dimensions"] is None
    assert "nim_api_key" not in body
    assert "api_key" not in body

    blocked = admin.post(
        f"{BASE}/admin/ai/config",
        headers=headers,
        json={"enabled": True, "approved_model": "meta/llama-3.1-8b-instruct"},
    )
    assert blocked.status_code == 409
    assert "API key" in blocked.json()["detail"] or "approved" in blocked.json()["detail"]

    updated = admin.post(
        f"{BASE}/admin/ai/config",
        headers=headers,
        json={
            "emergency_disable": True,
            "max_monthly_tokens": 250000,
            "max_estimated_cost_usd": "2.50",
            "rate_limit_per_minute": 10,
            "capabilities": ["structured_extraction", "embeddings"],
            "embedding_dimensions": 1024,
        },
    )
    assert updated.status_code == 200, updated.text
    config = updated.json()
    assert config["emergency_disabled"] is True
    assert config["enabled"] is False
    assert config["max_monthly_tokens"] == 250000
    assert config["max_estimated_cost_usd"] == "2.50"
    assert config["api_key_returned"] is False


def test_learning_examples_need_authorization_and_advocate_authority() -> None:
    ids = seed()
    client, headers = session("owner-fw@example.test")
    endpoint = f"{BASE}/matters/{ids['matter']}/learning-examples"
    body = {
        "regime": "income_tax",
        "subject_type": "transaction",
        "subject_reference": "T2",
        "original_financial_classification": "loans",
        "original_ai_suggestion": "Narration suggests loan",
        "advocate_correction": "Treat as loan only after lender evidence is verified.",
        "correction_reason": "Narration alone does not establish source of funds.",
        "supporting_evidence": "Loan agreement page 2",
        "applicable_law": "Section 68",
        "correctness_kind": "factual_correctness",
        "training_eligible": True,
        "data_authorization": False,
    }
    unauthorized = client.post(endpoint, json=body, headers=headers)
    assert unauthorized.status_code == 422
    body["data_authorization"] = True
    body["anonymized"] = True
    body["data_authorization_note"] = "Synthetic fixture cleared for evaluation only."
    saved = client.post(endpoint, json=body, headers=headers)
    assert saved.status_code == 201, saved.text
    example = saved.json()
    assert example["training_eligible"] is True
    assert example["automatic_training_enabled"] is False
    assert example["correctness_kind"] == "factual_correctness"

    viewer, viewer_headers = session("viewer-fw@example.test")
    assert viewer.post(endpoint, json=body, headers=viewer_headers).status_code == 403
    listed = client.get(endpoint, headers=headers)
    assert listed.status_code == 200 and len(listed.json()) == 1


def test_integrated_report_binds_reconciliation_versions_and_drafting_stays_blocked() -> None:
    ids = seed()
    scenario = load_scenario()
    client, headers = session("owner-fw@example.test")
    base = f"{BASE}/matters/{ids['matter']}"
    run_body = {
        key: scenario[key]
        for key in (
            "taxpayer_label",
            "assessment_year",
            "financial_year",
            "declared_income",
            "bank_transactions",
            "account_statements",
        )
    }
    first = client.post(f"{base}/income-tax/runs", json=run_body, headers=headers)
    assert first.status_code == 201
    first_id = first.json()["id"]
    note = client.post(
        f"{base}/income-tax/runs/{first_id}/notes",
        json={
            "kind": "advocate_review",
            "decision": "clarification_needed",
            "text": "Seek cash source evidence.",
        },
        headers=headers,
    )
    assert note.status_code == 201
    note_id = note.json()["id"]

    with TestingSession() as db:
        db.add(
            InvestigationFinding(
                matter_id=ids["matter"],
                kind="documentary_evidence",
                text="Unreviewed bank advice waiting for advocate check.",
                authority="departmental_allegation",
                review_state="unverified",
                created_by_id=ids["owner"],
            )
        )
        db.commit()

    second = client.post(f"{base}/income-tax/runs", json=run_body, headers=headers)
    assert second.status_code == 201
    second_id = second.json()["id"]
    report = client.get(f"{base}/investigation-report", headers=headers)
    assert report.status_code == 200, report.text
    data = report.json()
    assert len(data["sections"]) == 15
    assert data["bound_financial_runs"]["income_tax_run_id"] == second_id
    assert note_id in data["invalidated_reviews"]
    assert data["sections"]["7_reconciliation"]["income_tax"]["available"] is True
    assert (
        data["sections"]["7_reconciliation"]["income_tax"]["summary"]["unexplained_credit_total"]
        == "500000.00"
    )
    assert data["liability_admitted"] is False
    assert data["professional_review_required"] is True
    assert any("not reviewed" in blocker for blocker in data["blockers"])

    draft = client.get(f"{base}/drafting-readiness", headers=headers)
    assert draft.status_code == 200
    skeleton = draft.json()
    assert skeleton["filing_ready"] is False
    assert skeleton["filing_permitted"] is False
    assert skeleton["status"] == "draft_blocked"
    assert [step["step"] for step in skeleton["chain"]] == [
        "FACT",
        "EVIDENCE",
        "LEGAL_ISSUE",
        "STATUTORY_PROVISION",
        "VERIFIED_AUTHORITY",
        "APPLICATION_TO_FACTS",
        "COUNTERARGUMENT",
        "REMEDY",
    ]
    assert skeleton["unresolved_finding_ids"]

    outsider, outsider_headers = session("outsider-fw@example.test")
    assert outsider.get(f"{base}/investigation-report", headers=outsider_headers).status_code == 404
    other_matter = client.get(
        f"{BASE}/matters/{ids['other']}/investigation-report", headers=headers
    )
    assert other_matter.status_code == 404


def _scenario_body() -> dict:
    scenario = load_scenario()
    return {
        key: scenario[key]
        for key in (
            "taxpayer_label",
            "assessment_year",
            "financial_year",
            "declared_income",
            "bank_transactions",
            "account_statements",
        )
    }


def test_import_limits_reject_zip_bomb_oversize_rows_and_bad_columns() -> None:
    adapter = "bank_statement_csv"
    mapping = {
        "transaction_date": "Date",
        "narration": "Narration",
        "debit": "Debit",
        "credit": "Credit",
        "account_identity": "Account",
    }
    with pytest.raises(ValueError, match="5,000 row limit"):
        preview_import(
            b"Date,Narration,Debit,Credit,Account\n" + b"2024-04-01,Sale,0,1,A\n" * 5001,
            filename="too_many.csv",
            adapter_key=adapter,
            column_mapping=mapping,
        )
    with pytest.raises(ValueError, match="CSV file could not be parsed"):
        preview_import(
            b'Date,Narration,Debit,Credit,Account\n"2024-04-01"x,Sale,0,1,A\n',
            filename="bad_quote.csv",
            adapter_key=adapter,
            column_mapping=mapping,
        )

    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"A" * (9 * 1024 * 1024))
    with pytest.raises(ValueError, match="decompression limit"):
        preview_import(
            buffer.getvalue(),
            filename="bomb.xlsx",
            adapter_key="bank_statement_xlsx",
            column_mapping=mapping,
        )

    narrow = io.BytesIO()
    with ZipFile(narrow, "w") as archive:
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Date</t></is></c>'
            b'<c r="XFD1" t="inlineStr"><is><t>Far</t></is></c></row></sheetData></worksheet>',
        )
    with pytest.raises(ValueError, match="column"):
        preview_import(
            narrow.getvalue(),
            filename="wide.xlsx",
            adapter_key="bank_statement_xlsx",
            column_mapping=mapping,
        )


def test_new_financial_run_invalidates_workflow_approval_and_run_is_immutable() -> None:
    ids = seed()
    client, headers = session("owner-fw@example.test")
    base = f"{BASE}/matters/{ids['matter']}"
    for item in ("identify_proceedings", "verify_authenticity"):
        marked = client.put(
            f"{base}/workflow/checklist/{item}",
            json={"status": "done", "evidence": "Initial review complete."},
            headers=headers,
        )
        assert marked.status_code == 200, marked.text
    approved = client.post(
        f"{base}/workflow/approvals",
        json={"decision": "approved", "note": "Approved before the new financial run."},
        headers=headers,
    )
    assert approved.status_code == 201, approved.text
    approval_id = approved.json()["id"]

    run = client.post(f"{base}/income-tax/runs", json=_scenario_body(), headers=headers)
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]

    workflow = client.get(f"{base}/workflow", headers=headers)
    assert workflow.status_code == 200
    row = next(item for item in workflow.json()["approvals"] if item["id"] == approval_id)
    assert row["invalidated_at"] is not None
    assert "financial" in row["invalidated_reason"].lower()

    run_endpoint = f"{base}/income-tax/runs/{run_id}"
    assert client.put(run_endpoint, json={}, headers=headers).status_code == 405
    assert client.delete(run_endpoint, headers=headers).status_code == 405
    outsider, outsider_headers = session("outsider-fw@example.test")
    assert outsider.get(run_endpoint, headers=outsider_headers).status_code == 404
    assert outsider.get(f"{base}/financial-imports", headers=outsider_headers).status_code == 404
    assert (
        outsider.post(
            f"{base}/financial-imports/preview",
            headers=outsider_headers,
            data={"adapter": "bank_statement_csv", "column_mapping": "{}"},
            files={"file": ("a.csv", b"Date,Narration\n", "text/csv")},
        ).status_code
        == 404
    )
