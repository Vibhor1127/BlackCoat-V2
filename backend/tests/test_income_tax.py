"""Income Tax investigation: exact arithmetic and no automatic undisclosed income."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from blackcoat.income_tax import (
    BankTransaction,
    Classification,
    IncomeTaxInvestigationInput,
    VerificationStatus,
    investigate_income_tax,
)
from pydantic import ValidationError


def scenario() -> IncomeTaxInvestigationInput:
    return IncomeTaxInvestigationInput(
        taxpayer_label="Synthetic taxpayer",
        financial_year="2024-25",
        declared_income="800000.00",
        bank_transactions=[
            BankTransaction(
                transaction_id="T1",
                transaction_date=date(2024, 5, 2),
                credit="2000000.00",
                narration="Sales invoice INV-100 received",
                account_identity="HDFC-CURRENT-001",
                counterparty="Customer A",
                transaction_reference="UTR-1001",
                supporting_evidence="Invoice INV-100 and bank advice",
                proposed_classification=Classification.BUSINESS_RECEIPTS,
                verification_status=VerificationStatus.VERIFIED,
            ),
            BankTransaction(
                transaction_id="T2",
                transaction_date=date(2024, 6, 10),
                credit="1000000.00",
                narration="Unsecured loan from relative",
                account_identity="HDFC-CURRENT-001",
                counterparty="Relative B",
                transaction_reference="UTR-1002",
                supporting_evidence="Loan agreement draft",
                proposed_classification=Classification.LOANS,
                verification_status=VerificationStatus.UNVERIFIED,
            ),
            BankTransaction(
                transaction_id="T3",
                transaction_date=date(2024, 7, 1),
                credit="1500000.00",
                narration="Own account transfer from ICICI savings",
                account_identity="HDFC-CURRENT-001",
                counterparty="Self",
                transaction_reference="UTR-1003",
                supporting_evidence="Both account statements",
                proposed_classification=Classification.OWN_ACCOUNT_TRANSFERS,
                verification_status=VerificationStatus.VERIFIED,
            ),
            BankTransaction(
                transaction_id="T4",
                transaction_date=date(2024, 7, 1),
                debit="1500000.00",
                narration="Own account transfer to HDFC current",
                account_identity="ICICI-SAVINGS-002",
                counterparty="Self",
                transaction_reference="UTR-1003",
                supporting_evidence="Both account statements",
                proposed_classification=Classification.OWN_ACCOUNT_TRANSFERS,
                verification_status=VerificationStatus.VERIFIED,
            ),
            BankTransaction(
                transaction_id="T5",
                transaction_date=date(2024, 8, 15),
                credit="500000.00",
                narration="Cash deposit",
                account_identity="HDFC-CURRENT-001",
                counterparty="",
                transaction_reference="",
                supporting_evidence="",
                proposed_classification=Classification.UNEXPLAINED_TRANSACTION,
                verification_status=VerificationStatus.MISSING_EVIDENCE,
            ),
            BankTransaction(
                transaction_id="T6",
                transaction_date=date(2024, 9, 5),
                debit="200000.00",
                narration="Loan repayment to relative",
                account_identity="HDFC-CURRENT-001",
                counterparty="Relative B",
                transaction_reference="UTR-1006",
                supporting_evidence="Loan ledger",
                proposed_classification=Classification.LOAN_REPAYMENTS,
                verification_status=VerificationStatus.VERIFIED,
            ),
        ],
    )


def test_fifty_lakh_credits_vs_eight_lakh_declared_income_is_not_undisclosed_income() -> None:
    result = investigate_income_tax(scenario())
    summary = result["summary"]
    assert summary["bank_credit_total"] == "5000000.00"
    assert summary["bank_debit_total"] == "1700000.00"
    assert summary["net_bank_movement"] == "3300000.00"
    assert summary["declared_income"] == "800000.00"
    assert summary["difference_credits_over_declared_income"] == "4200000.00"
    # Only the unsupported cash deposit is an unexplained credit. The engine
    # must not convert the whole Rs 42 lakh difference into income.
    assert summary["unexplained_credit_total"] == "500000.00"
    assert summary["unverified_credit_total"] == "1500000.00"
    assert summary["classification_is_not_taxability"] is True
    assert summary["difference_is_not_automatically_income"] is True
    assert summary["potential_addition_not_determined"] is True
    assert summary["taxability_determined"] is False
    assert summary["liability_admitted"] is False
    assert summary["professional_review_required"] is True


def test_day_book_classification_and_cash_flow_use_exact_decimals() -> None:
    result = investigate_income_tax(scenario())
    assert [row["transaction_id"] for row in result["day_book"]][:2] == ["T1", "T2"]
    rows = {row["transaction_id"]: row for row in result["day_book"]}
    assert rows["T1"]["credit"] == "2000000.00"
    assert rows["T4"]["debit"] == "1500000.00"
    assert rows["T3"]["running_net"] == "4500000.00"
    assert rows["T4"]["running_net"] == "-1500000.00"

    classifications = {
        row["classification"]: row for row in result["receipt_classification_report"]
    }
    assert classifications["business_receipts"]["total_credit"] == "2000000.00"
    assert classifications["loans"]["total_credit"] == "1000000.00"
    assert classifications["own_account_transfers"]["transaction_count"] == 2
    assert classifications["unexplained_transaction"]["total_credit"] == "500000.00"
    assert classifications["own_account_transfers"]["professional_review_required"] is True

    assert result["cash_flow_summary"] == [
        {"month": "2024-05", "inflow": "2000000.00", "outflow": "0.00", "net": "2000000.00"},
        {"month": "2024-06", "inflow": "1000000.00", "outflow": "0.00", "net": "1000000.00"},
        {"month": "2024-07", "inflow": "1500000.00", "outflow": "1500000.00", "net": "0.00"},
        {"month": "2024-08", "inflow": "500000.00", "outflow": "0.00", "net": "500000.00"},
        {"month": "2024-09", "inflow": "0.00", "outflow": "200000.00", "net": "-200000.00"},
    ]


def test_unexplained_report_missing_evidence_and_questions_are_specific() -> None:
    result = investigate_income_tax(scenario())
    unexplained = result["unexplained_transaction_report"]
    assert [row["transaction_id"] for row in unexplained] == ["T5"]
    assert unexplained[0]["credit"] == "500000.00"
    assert "nature of the receipt" in unexplained[0]["reason_unresolved"]

    issues = {(row["transaction_id"], row["issue"]) for row in result["missing_evidence_checklist"]}
    assert ("T5", "No supporting evidence recorded") in issues
    assert ("T5", "Transaction is not verified") in issues
    assert ("T5", "Counterparty is not identified") in issues
    assert ("T5", "No transaction reference") in issues
    assert ("T2", "Transaction is not verified") in issues
    assert any(
        row["issue"] == "Bank credits exceed declared income"
        for row in result["missing_evidence_checklist"]
    )
    assert any(
        "Ambiguous classifications need professional review" == row["issue"]
        for row in result["missing_evidence_checklist"]
    )

    questions = result["client_clarification_questions"]
    assert any("loan" in question.casefold() for question in questions)
    assert any("own-account" in question.casefold() for question in questions)
    assert any("source and nature" in question.casefold() for question in questions)
    assert result["review_gate"]["state"] == "professional_review_required"
    assert "does not establish taxability" in result["review_gate"]["reason"]


def test_classification_hints_do_not_become_verified_findings() -> None:
    payload = IncomeTaxInvestigationInput(
        declared_income="100.00",
        bank_transactions=[
            BankTransaction(
                transaction_date=date(2024, 4, 1),
                credit="100.00",
                narration="Interest credit from bank",
                account_identity="A",
            )
        ],
    )
    result = investigate_income_tax(payload)
    row = result["receipt_classification_report"][0]
    assert row["classification"] == "interest_receipts"
    assert row["professional_review_required"] is True
    assert result["summary"]["unexplained_credit_total"] == "0.00"
    assert result["summary"]["unverified_credit_total"] == "100.00"
    assert result["summary"]["taxability_determined"] is False


def test_invalid_transactions_and_amounts_are_rejected() -> None:
    with pytest.raises(ValidationError):
        BankTransaction(
            transaction_date=date(2024, 4, 1),
            debit="100.00",
            credit="100.00",
            account_identity="A",
        )
    with pytest.raises(ValidationError):
        BankTransaction(
            transaction_date=date(2024, 4, 1),
            debit="0",
            credit="0",
            account_identity="A",
        )
    with pytest.raises(ValidationError):
        BankTransaction(
            transaction_date=date(2024, 4, 1),
            credit="-1.00",
            account_identity="A",
        )
    with pytest.raises(ValidationError):
        BankTransaction(
            transaction_date=date(2024, 4, 1),
            credit="1.005",
            account_identity="",
        )
    payload = IncomeTaxInvestigationInput(
        declared_income="0.01",
        bank_transactions=[
            BankTransaction(transaction_date=date(2024, 4, 1), credit="0.006", account_identity="A")
        ],
    )
    result = investigate_income_tax(payload)
    assert result["summary"]["bank_credit_total"] == "0.01"
    assert result["summary"]["declared_income"] == "0.01"
    assert result["summary"]["difference_credits_over_declared_income"] == "0.00"
    assert Decimal(result["summary"]["bank_credit_total"]) == Decimal("0.01")
