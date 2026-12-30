"""Priority 0 financial-integrity regressions for GST and Income Tax engines."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from blackcoat.gst_reconciliation import GstRecord, reconcile_gst
from blackcoat.income_tax import (
    BankAccountStatement,
    BankTransaction,
    Classification,
    IncomeTaxInvestigationInput,
    VerificationStatus,
    investigate_income_tax,
)

GSTIN_A = "09AAAAA0000A1Z5"
GSTIN_B = "09BBBBB1111B1Z2"


def _record(record_id: str, **overrides: object) -> GstRecord:
    base: dict[str, object] = {
        "record_id": record_id,
        "source_type": "sales_register",
        "tax_period": "2024-07",
        "invoice_no": "INV-1",
        "supplier_gstin": GSTIN_A,
        "document_date": "2024-07-10",
        "taxable_value": "1000.00",
        "igst": "180.00",
        "source_reference": f"source {record_id}",
    }
    base.update(overrides)
    return GstRecord.model_validate(base)


def test_same_invoice_number_in_different_year_or_different_supplier_is_not_a_duplicate() -> None:
    records = [
        _record("fy1", tax_period="2024-07", document_date="2024-07-10"),
        _record("fy2", tax_period="2025-07", document_date="2025-07-10"),
        _record("other-supplier", supplier_gstin=GSTIN_B),
    ]
    result = reconcile_gst(records)
    duplicate_kinds = [row["kind"] for row in result["discrepancies"]]
    assert "duplicate_record" not in duplicate_kinds
    assert "suspected_duplicate_record" not in duplicate_kinds
    assert result["summary"]["duplicate_record_total"] == "0.00"


def test_confirmed_and_suspected_duplicates_are_distinguished() -> None:
    confirmed = [
        _record("a1"),
        _record("a2"),
    ]
    confirmed_result = reconcile_gst(confirmed)
    duplicate = next(
        row for row in confirmed_result["discrepancies"] if row["kind"] == "duplicate_record"
    )
    assert duplicate["duplicate_confidence"] == "confirmed"
    assert confirmed_result["summary"]["duplicate_record_total"] == "180.00"

    suspected = [
        _record("b1", document_date="2024-07-10", igst="180.00"),
        _record("b2", document_date="2024-07-10", igst="190.00"),
    ]
    suspected_result = reconcile_gst(suspected)
    entry = next(
        row
        for row in suspected_result["discrepancies"]
        if row["kind"] == "suspected_duplicate_record"
    )
    assert entry["duplicate_confidence"] == "suspected"
    assert entry["requires_professional_review"] is True
    assert suspected_result["summary"]["duplicate_record_total"] == "0.00"
    assert suspected_result["summary"]["suspected_duplicate_total"] == "190.00"
    assert suspected_result["summary"]["gross_potential_revenue_impact"] == "0.00"


def test_missing_supplier_identity_is_only_a_suspected_duplicate() -> None:
    records = [
        _record("u1", supplier_gstin=""),
        _record("u2", supplier_gstin=""),
    ]
    result = reconcile_gst(records)
    entry = result["discrepancies"][0]
    assert entry["kind"] == "suspected_duplicate_record"
    assert entry["duplicate_confidence"] == "suspected"
    assert entry["potential_revenue_impact"] == "0.00"


def test_inconsistent_gstin_is_a_candidate_match_and_not_merged_into_one_duplicate() -> None:
    records = [
        _record("c1", supplier_gstin=GSTIN_A),
        _record("c2", supplier_gstin=GSTIN_B),
    ]
    result = reconcile_gst(records)
    entry = next(row for row in result["discrepancies"] if row["kind"] == "gstin_candidate_match")
    assert entry["classification"] == "candidate_match_requires_investigation"
    assert entry["requires_investigation"] is True
    assert entry["duplicate_confidence"] == "suspected"
    assert entry["potential_revenue_impact"] == "0.00"
    assert result["summary"]["duplicate_record_total"] == "0.00"
    assert result["summary"]["gstin_candidate_match_count"] == 1


def test_same_transaction_cannot_inflate_exposure_across_return_comparisons() -> None:
    # One purchase invoice (Rs 180 tax) is missing from both GSTR-2A and GSTR-2B.
    # The two comparisons share one exposure group and count once.
    records = [
        _record(
            "pr",
            source_type="purchase_register",
            invoice_no="INV-2A2B",
            taxable_value="1000.00",
            igst="180.00",
        ),
        _record(
            "pr-ok",
            source_type="purchase_register",
            invoice_no="INV-OK",
            taxable_value="100.00",
            igst="18.00",
        ),
        _record(
            "2a-ok",
            source_type="gstr2a",
            invoice_no="INV-OK",
            taxable_value="100.00",
            igst="18.00",
        ),
        _record(
            "2b-ok",
            source_type="gstr2b",
            invoice_no="INV-OK",
            taxable_value="100.00",
            igst="18.00",
        ),
    ]
    result = reconcile_gst(records)
    missing = [
        row
        for row in result["discrepancies"]
        if row["kind"] == "missing_record" and row["invoice_no"] == "INV-2A2B"
    ]
    assert len(missing) == 2
    assert missing[0]["exposure_key"] == missing[1]["exposure_key"]
    assert missing[0]["discrepancy_id"] in missing[1]["overlaps_with"]
    assert result["summary"]["gross_potential_revenue_impact"] == "180.00"

    # One invoice reported differently against GSTR-2A and GSTR-2B also counts once.
    conflict_records = [
        _record(
            "pr-x",
            source_type="purchase_register",
            invoice_no="INV-X",
            taxable_value="1000.00",
            igst="180.00",
        ),
        _record(
            "2a-x",
            source_type="gstr2a",
            invoice_no="INV-X",
            taxable_value="1000.00",
            igst="120.00",
        ),
        _record(
            "2b-x",
            source_type="gstr2b",
            invoice_no="INV-X",
            taxable_value="1000.00",
            igst="150.00",
        ),
    ]
    conflict = reconcile_gst(conflict_records)
    assert conflict["summary"]["gross_potential_revenue_impact"] == "60.00"
    # Three pairwise views (60, 30, 30) are reported, but only 60 is exposure.
    assert conflict["summary"]["overlap_adjusted_total"] == "60.00"


def test_ambiguous_gstin_conflict_across_periods_does_not_pair() -> None:
    records = [
        _record(
            "p1",
            source_type="purchase_register",
            invoice_no="INV-SAME",
            tax_period="2024-07",
            document_date="2024-07-01",
            supplier_gstin=GSTIN_A,
        ),
        _record(
            "g1",
            source_type="gstr2b",
            invoice_no="INV-SAME",
            tax_period="2025-07",
            document_date="2025-07-01",
            supplier_gstin=GSTIN_B,
        ),
    ]
    result = reconcile_gst(records)
    kinds = {(row["kind"], row["invoice_no"]) for row in result["discrepancies"]}
    # Different years: treated as two missing records, not one candidate pair.
    missing = [
        row
        for row in result["discrepancies"]
        if row["kind"] == "missing_record" and row["invoice_no"] == "INV-SAME"
    ]
    assert len(missing) == 2
    assert not any(kind == "gstin_mismatch" for kind, _ in kinds)


def test_income_tax_balances_missing_periods_and_incomplete_statement_are_flagged() -> None:
    payload = IncomeTaxInvestigationInput(
        financial_year="2024-25",
        declared_income="100000.00",
        bank_transactions=[
            BankTransaction(
                transaction_id="T1",
                transaction_date=date(2024, 5, 10),
                credit="50000.00",
                account_identity="ACC-1",
                narration="Sales receipt",
                counterparty="Customer",
                transaction_reference="UTR-1",
                supporting_evidence="Invoice 1",
            ),
            BankTransaction(
                transaction_id="T2",
                transaction_date=date(2024, 8, 10),
                debit="20000.00",
                account_identity="ACC-1",
                narration="Office payment",
                counterparty="Landlord",
                transaction_reference="UTR-2",
                supporting_evidence="Rent receipt",
            ),
        ],
        account_statements=[
            BankAccountStatement(
                account_identity="ACC-1",
                opening_balance="10000.00",
                closing_balance="35000.00",
                period_from=date(2024, 4, 1),
                period_to=date(2024, 9, 30),
                statement_complete=False,
                source_reference="Statement p1-4",
            )
        ],
    )
    result = investigate_income_tax(payload)
    rows = {row["account_identity"]: row for row in result["bank_reconciliation_statement"]}
    account = rows["ACC-1"]
    assert account["opening_balance"] == "10000.00"
    assert account["total_credits"] == "50000.00"
    assert account["total_debits"] == "20000.00"
    assert account["expected_closing_balance"] == "40000.00"
    assert account["declared_closing_balance"] == "35000.00"
    assert account["balance_difference"] == "5000.00"
    assert account["missing_periods"] == [
        "2024-10",
        "2024-11",
        "2024-12",
        "2025-01",
        "2025-02",
        "2025-03",
    ]
    assert account["status"] == "incomplete_statement"
    issues = {row["issue"] for row in result["missing_evidence_checklist"]}
    assert "Bank statement is marked incomplete" in issues
    assert "Opening balance, credits, debits and closing balance do not reconcile" in issues
    assert "Statement or transaction records are missing for some months" in issues
    assert result["summary"]["taxability_determined"] is False


def test_income_tax_narration_is_only_a_candidate_and_verified_label_requires_evidence() -> None:
    payload = IncomeTaxInvestigationInput(
        financial_year="2024-25",
        declared_income="0.00",
        bank_transactions=[
            BankTransaction(
                transaction_id="N1",
                transaction_date=date(2024, 5, 1),
                credit="120000.00",
                narration="Interest credit from bank",
                account_identity="ACC-1",
            ),
            BankTransaction(
                transaction_id="N2",
                transaction_date=date(2024, 6, 1),
                credit="250000.00",
                narration="Sales invoice receipt",
                account_identity="ACC-1",
                proposed_classification=Classification.BUSINESS_RECEIPTS,
                verified_classification=Classification.BUSINESS_RECEIPTS,
                verification_status=VerificationStatus.VERIFIED,
                supporting_evidence="Invoice and bank advice",
            ),
        ],
    )
    result = investigate_income_tax(payload)
    rows = {row["transaction_id"]: row for row in result["day_book"]}
    assert rows["N1"]["candidate_classification"] == Classification.INTEREST_RECEIPTS
    assert rows["N1"]["verified_classification"] is None
    assert rows["N1"]["classification_status"] == "candidate"
    assert rows["N1"]["explained_for_taxation"] is False
    assert rows["N2"]["verified_classification"] == Classification.BUSINESS_RECEIPTS
    assert rows["N2"]["explained_for_taxation"] is False
    assert result["summary"]["verified_business_receipts_total"] == "250000.00"
    assert result["summary"]["business_receipts_total"] == "250000.00"
    assert result["summary"]["matched_to_declared_income_total"] == "0.00"
    assert result["summary"]["explained_for_taxation_credit_total"] == "0.00"
    assert result["summary"]["narration_is_not_source_of_funds"] is True
    assert result["summary"]["matched_credit_is_not_automatically_explained"] is True

    # Same label but no evidence cannot become verified.
    unverified = IncomeTaxInvestigationInput(
        declared_income="0.00",
        bank_transactions=[
            BankTransaction(
                transaction_date=date(2024, 5, 1),
                credit="120000.00",
                narration="Sales invoice receipt",
                account_identity="ACC-1",
                proposed_classification=Classification.BUSINESS_RECEIPTS,
                verified_classification=Classification.BUSINESS_RECEIPTS,
                verification_status=VerificationStatus.VERIFIED,
                supporting_evidence="",
            )
        ],
    )
    unverified_result = investigate_income_tax(unverified)
    row = unverified_result["day_book"][0]
    assert row["verified_classification"] is None
    assert row["classification_status"] == "candidate"
    assert unverified_result["summary"]["verified_business_receipts_total"] == "0.00"
    assert any(
        item["issue"] == "Marked verified without supporting evidence"
        for item in unverified_result["missing_evidence_checklist"]
    )


def test_income_tax_own_account_transfer_pair_counts_once_and_excludes_external_credits() -> None:
    payload = IncomeTaxInvestigationInput(
        financial_year="2024-25",
        declared_income="200000.00",
        bank_transactions=[
            BankTransaction(
                transaction_id="C1",
                transaction_date=date(2024, 5, 1),
                credit="400000.00",
                account_identity="ACC-1",
                counterparty="Customer",
                narration="Sales receipt",
                supporting_evidence="Invoice",
                verified_classification=Classification.BUSINESS_RECEIPTS,
                verification_status=VerificationStatus.VERIFIED,
            ),
            BankTransaction(
                transaction_id="T-CREDIT",
                transaction_date=date(2024, 6, 1),
                credit="300000.00",
                account_identity="ACC-1",
                counterparty="Self",
                narration="Transfer from savings",
                transaction_reference="TRF-1",
                supporting_evidence="Both statements",
            ),
            BankTransaction(
                transaction_id="T-DEBIT",
                transaction_date=date(2024, 6, 2),
                debit="300000.00",
                account_identity="ACC-2",
                counterparty="Self",
                narration="Transfer to current",
                transaction_reference="TRF-1",
                supporting_evidence="Both statements",
            ),
        ],
        account_statements=[
            BankAccountStatement(
                account_identity="ACC-1",
                opening_balance="10000.00",
                closing_balance="710000.00",
                period_from=date(2024, 4, 1),
                period_to=date(2025, 3, 31),
            ),
            BankAccountStatement(
                account_identity="ACC-2",
                opening_balance="310000.00",
                closing_balance="10000.00",
                period_from=date(2024, 4, 1),
                period_to=date(2025, 3, 31),
            ),
        ],
    )
    result = investigate_income_tax(payload)
    summary = result["summary"]
    assert summary["gross_bank_credits"] == "700000.00"
    assert summary["own_account_transfer_credit_total"] == "300000.00"
    assert summary["external_bank_credits"] == "400000.00"
    assert summary["business_receipts_total"] == "400000.00"
    assert summary["difference_credits_over_declared_income"] == "500000.00"
    # Own-account movement is not counted as unexplained credit.
    assert summary["unexplained_credit_total"] == "0.00"
    rows = {row["transaction_id"]: row for row in result["day_book"]}
    assert rows["T-CREDIT"]["own_account_transfer_pair_id"] == "own-pair-1"
    assert rows["T-DEBIT"]["own_account_transfer_pair_id"] == "own-pair-1"
    assert rows["T-CREDIT"]["explained_for_taxation"] is False
    statements = {row["account_identity"]: row for row in result["bank_reconciliation_statement"]}
    assert statements["ACC-1"]["status"] == "reconciled_movement"
    assert statements["ACC-1"]["balance_difference"] == "0.00"
    assert statements["ACC-2"]["status"] == "reconciled_movement"
    # Exact Decimal arithmetic end to end.
    assert Decimal(summary["bank_credit_total"]) == Decimal("700000.00")
