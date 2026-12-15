"""Deterministic Income Tax bank-credit investigation.

The engine classifies candidate transactions, keeps a day book and reports
missing evidence. It never treats the difference between bank credits and
declared income as taxable income. Exact Decimal arithmetic is used throughout.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

MONEY = Decimal("0.01")


def _money(value: object) -> Decimal:
    try:
        amount = Decimal(str(value)).quantize(MONEY, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Amount must be a decimal number") from exc
    if amount < 0:
        raise ValueError("Amount cannot be negative")
    return amount


def _format(amount: Decimal) -> str:
    return str(amount.quantize(MONEY, rounding=ROUND_HALF_UP))


class Classification(StrEnum):
    BUSINESS_RECEIPTS = "business_receipts"
    LOANS = "loans"
    LOAN_REPAYMENTS = "loan_repayments"
    OWN_ACCOUNT_TRANSFERS = "own_account_transfers"
    REFUNDS = "refunds"
    REVERSALS = "reversals"
    CAPITAL_CONTRIBUTIONS = "capital_contributions"
    ADVANCES = "advances"
    RETURNED_ADVANCES = "returned_advances"
    INVESTMENTS = "investments"
    INTEREST_RECEIPTS = "interest_receipts"
    UNEXPLAINED_TRANSACTION = "unexplained_transaction"
    UNCLASSIFIED = "unclassified"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    MISSING_EVIDENCE = "missing_evidence"


class BankTransaction(BaseModel):
    """One normalized bank transaction, preserving its evidence trail."""

    transaction_id: str = Field(default="", max_length=80)
    transaction_date: date
    value_date: date | None = None
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    narration: str = Field(default="", max_length=4000)
    account_identity: str = Field(min_length=1, max_length=200)
    counterparty: str = Field(default="", max_length=300)
    transaction_reference: str = Field(default="", max_length=200)
    supporting_evidence: str = Field(default="", max_length=1000)
    proposed_classification: Classification | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED

    _debit = field_validator("debit", mode="before")(_money)
    _credit = field_validator("credit", mode="before")(_money)

    @field_validator("transaction_id", "narration", "counterparty", "transaction_reference")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def _one_side_only(self) -> BankTransaction:
        if self.debit == 0 and self.credit == 0:
            raise ValueError("A transaction needs a debit or a credit")
        if self.debit > 0 and self.credit > 0:
            raise ValueError("A transaction cannot have both a debit and a credit")
        return self


class IncomeTaxInvestigationInput(BaseModel):
    taxpayer_label: str = Field(default="Client", max_length=200)
    financial_year: str = Field(default="", max_length=20)
    declared_income: Decimal = Decimal("0")
    bank_transactions: list[BankTransaction] = Field(min_length=1, max_length=20000)

    _declared_income = field_validator("declared_income", mode="before")(_money)


KEYWORD_CANDIDATES: tuple[tuple[Classification, tuple[str, ...]], ...] = (
    (Classification.LOAN_REPAYMENTS, ("loan repayment", "repayment of loan", "emi")),
    (Classification.RETURNED_ADVANCES, ("advance return", "advance refund", "return of advance")),
    (Classification.LOANS, ("loan", "borrowed", "borrowing")),
    (Classification.OWN_ACCOUNT_TRANSFERS, ("own account", "self transfer", "self-transfer")),
    (Classification.REVERSALS, ("reversal", "reversed", "chargeback")),
    (Classification.REFUNDS, ("refund", "refunded")),
    (Classification.CAPITAL_CONTRIBUTIONS, ("capital", "introduction", "partner contribution")),
    (Classification.ADVANCES, ("advance", "advance received")),
    (Classification.INVESTMENTS, ("investment", "fixed deposit", "mutual fund", "fd ")),
    (Classification.INTEREST_RECEIPTS, ("interest", "interest credit")),
    (Classification.BUSINESS_RECEIPTS, ("invoice", "sales", "receipt", "professional fee")),
)

AMBIGUOUS_CLASSES = {
    Classification.LOANS,
    Classification.LOAN_REPAYMENTS,
    Classification.OWN_ACCOUNT_TRANSFERS,
    Classification.CAPITAL_CONTRIBUTIONS,
    Classification.ADVANCES,
    Classification.RETURNED_ADVANCES,
    Classification.INVESTMENTS,
    Classification.INTEREST_RECEIPTS,
    Classification.UNEXPLAINED_TRANSACTION,
    Classification.UNCLASSIFIED,
}


def _candidate(txn: BankTransaction) -> tuple[Classification, str]:
    if txn.proposed_classification is not None:
        return txn.proposed_classification, "client_proposed"
    narration = txn.narration.casefold()
    for classification, keywords in KEYWORD_CANDIDATES:
        if any(keyword in narration for keyword in keywords):
            return classification, "narration_keyword_unverified"
    return Classification.UNCLASSIFIED, "needs_professional_review"


def _question_for(classification: Classification) -> str:
    questions = {
        Classification.LOANS: (
            "Explain the loan: lender identity, agreement, interest terms, security and "
            "repayment trail."
        ),
        Classification.LOAN_REPAYMENTS: (
            "Provide the original loan account, repayment schedule and lender confirmation "
            "for this repayment."
        ),
        Classification.OWN_ACCOUNT_TRANSFERS: (
            "Provide both sides of this own-account transfer, with bank statements for each "
            "account and the reason for the movement."
        ),
        Classification.REFUNDS: (
            "Provide the original payment, refund advice and the reason for the refund."
        ),
        Classification.REVERSALS: (
            "Provide the original transaction, reversal advice and the bank's reason."
        ),
        Classification.CAPITAL_CONTRIBUTIONS: (
            "Provide the capital account, source of funds, and the partnership or company "
            "resolution supporting this contribution."
        ),
        Classification.ADVANCES: (
            "Provide the contract or invoice, advance terms and the adjustment or refund trail."
        ),
        Classification.RETURNED_ADVANCES: (
            "Provide the original advance, return agreement and matching bank entries."
        ),
        Classification.INVESTMENTS: (
            "Provide the investment statement, purchase advice and source of funds."
        ),
        Classification.INTEREST_RECEIPTS: (
            "Provide the interest calculation, payer identity, TDS certificate and underlying "
            "deposit or loan."
        ),
        Classification.UNEXPLAINED_TRANSACTION: (
            "Explain the source and nature of this transaction. Provide the bank advice, "
            "counterparty records and any agreement or ledger entry."
        ),
        Classification.UNCLASSIFIED: (
            "Explain the business or personal nature of this transaction. Provide the invoice, "
            "agreement, ledger entry or bank advice that supports it."
        ),
    }
    return questions.get(
        classification,
        "Provide the invoice, agreement and ledger entry that connect this receipt to the "
        "declared income.",
    )


def _day_book_rows(
    transactions: list[BankTransaction],
) -> tuple[list[dict[str, Any]], Decimal, Decimal, dict[str, Decimal]]:
    ordered = sorted(
        enumerate(transactions),
        key=lambda item: (
            item[1].transaction_date,
            item[1].value_date or item[1].transaction_date,
            item[1].account_identity,
            item[1].transaction_id or f"TXN-{item[0] + 1:04d}",
            item[0],
        ),
    )
    rows: list[dict[str, Any]] = []
    running: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    total_credit = Decimal("0")
    total_debit = Decimal("0")
    for index, (_, txn) in enumerate(ordered):
        key = txn.account_identity
        net = txn.credit - txn.debit
        running[key] += net
        total_credit += txn.credit
        total_debit += txn.debit
        rows.append(
            {
                "transaction_id": txn.transaction_id or f"TXN-{index + 1:04d}",
                "transaction_date": txn.transaction_date.isoformat(),
                "value_date": txn.value_date.isoformat() if txn.value_date else None,
                "account_identity": txn.account_identity,
                "counterparty": txn.counterparty,
                "transaction_reference": txn.transaction_reference,
                "narration": txn.narration,
                "debit": _format(txn.debit),
                "credit": _format(txn.credit),
                "running_net": _format(running[key]),
                "verification_status": txn.verification_status,
                "supporting_evidence": txn.supporting_evidence,
            }
        )
    return rows, total_credit, total_debit, running


def investigate_income_tax(payload: IncomeTaxInvestigationInput) -> dict[str, Any]:
    """Build reports without deciding taxability or admitting any liability."""
    transactions = payload.bank_transactions
    rows, total_credit, total_debit, running = _day_book_rows(transactions)
    difference = total_credit - payload.declared_income
    classifications: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "transaction_count": 0,
            "total_credit": Decimal("0"),
            "total_debit": Decimal("0"),
        }
    )
    missing_evidence: list[dict[str, Any]] = []
    unexplained_rows: list[dict[str, Any]] = []
    clarification_questions: list[str] = []
    unresolved_credit = Decimal("0")
    unexplained_credit = Decimal("0")
    verified_credit = Decimal("0")
    ambiguous_count = 0

    for index, txn in enumerate(transactions):
        classification, source = _candidate(txn)
        reference = txn.transaction_id or f"TXN-{index + 1:04d}"
        has_evidence = bool(txn.supporting_evidence)
        needs_review = (
            classification in AMBIGUOUS_CLASSES
            or txn.verification_status != VerificationStatus.VERIFIED
            or not has_evidence
        )
        if source in {"needs_professional_review", "narration_keyword_unverified"}:
            needs_review = True
        if classification in AMBIGUOUS_CLASSES:
            ambiguous_count += 1
        entry = classifications[classification]
        entry["transaction_count"] += 1
        entry["total_credit"] += txn.credit
        entry["total_debit"] += txn.debit

        if txn.verification_status == VerificationStatus.VERIFIED:
            verified_credit += txn.credit
        else:
            unresolved_credit += txn.credit
        if classification in (Classification.UNEXPLAINED_TRANSACTION, Classification.UNCLASSIFIED):
            unexplained_credit += txn.credit
            unexplained_rows.append(
                {
                    "transaction_id": reference,
                    "transaction_date": txn.transaction_date.isoformat(),
                    "account_identity": txn.account_identity,
                    "counterparty": txn.counterparty,
                    "credit": _format(txn.credit),
                    "debit": _format(txn.debit),
                    "narration": txn.narration,
                    "candidate_classification": classification,
                    "classification_source": source,
                    "verification_status": txn.verification_status,
                    "reason_unresolved": (
                        "No supported classification is available; the nature of the receipt "
                        "is not established."
                    ),
                }
            )
        if not has_evidence:
            missing_evidence.append(
                {
                    "transaction_id": reference,
                    "issue": "No supporting evidence recorded",
                    "detail": (
                        "Attach the bank advice, invoice, agreement, ledger extract or other "
                        "document that proves the transaction's nature."
                    ),
                }
            )
        if txn.verification_status != VerificationStatus.VERIFIED:
            missing_evidence.append(
                {
                    "transaction_id": reference,
                    "issue": "Transaction is not verified",
                    "detail": (
                        "A professional must verify the record against the original evidence."
                    ),
                }
            )
        if txn.credit > 0 and not txn.counterparty:
            missing_evidence.append(
                {
                    "transaction_id": reference,
                    "issue": "Counterparty is not identified",
                    "detail": "Identify the payer and the relationship to the taxpayer.",
                }
            )
        if txn.credit > 0 and not txn.transaction_reference:
            missing_evidence.append(
                {
                    "transaction_id": reference,
                    "issue": "No transaction reference",
                    "detail": "Record the UTR, cheque number or bank reference for traceability.",
                }
            )
        if needs_review:
            question = _question_for(classification)
            if question not in clarification_questions:
                clarification_questions.append(question)

    classification_report = [
        {
            "classification": classification.value,
            "transaction_count": values["transaction_count"],
            "total_credit": _format(values["total_credit"]),
            "total_debit": _format(values["total_debit"]),
            "professional_review_required": classification in AMBIGUOUS_CLASSES,
        }
        for classification, values in sorted(
            classifications.items(), key=lambda item: item[0].value
        )
    ]

    monthly: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"inflow": Decimal("0"), "outflow": Decimal("0")}
    )
    for txn in transactions:
        key = txn.transaction_date.strftime("%Y-%m")
        monthly[key]["inflow"] += txn.credit
        monthly[key]["outflow"] += txn.debit
    cash_flow = [
        {
            "month": month,
            "inflow": _format(values["inflow"]),
            "outflow": _format(values["outflow"]),
            "net": _format(values["inflow"] - values["outflow"]),
        }
        for month, values in sorted(monthly.items())
    ]

    accounts = sorted({txn.account_identity for txn in transactions})
    bank_reconciliation = [
        {
            "account_identity": account,
            "opening_balance": "0.00",
            "total_credits": _format(
                sum(
                    (txn.credit for txn in transactions if txn.account_identity == account),
                    Decimal("0"),
                )
            ),
            "total_debits": _format(
                sum(
                    (txn.debit for txn in transactions if txn.account_identity == account),
                    Decimal("0"),
                )
            ),
            "net_movement": _format(running[account]),
            "closing_movement": _format(running[account]),
            "prepared_from_imported_records": True,
            "reconciled_with_independent_cash_book": False,
            "status": "movement_statement_only_independent_books_not_available",
        }
        for account in accounts
    ]

    checklist = missing_evidence
    if difference > 0:
        checklist.append(
            {
                "transaction_id": None,
                "issue": "Bank credits exceed declared income",
                "detail": (
                    f"Credits exceed declared income by Rs {_format(difference)}. This is not "
                    "income until each credit's nature, source and taxability are established "
                    "on evidence."
                ),
            }
        )
    if ambiguous_count:
        checklist.append(
            {
                "transaction_id": None,
                "issue": "Ambiguous classifications need professional review",
                "detail": (
                    f"{ambiguous_count} transaction(s) are loans, transfers, advances, capital, "
                    "investments, interest or unexplained receipts. Do not treat them as income "
                    "or as non-income without review."
                ),
            }
        )
    if unresolved_credit:
        checklist.append(
            {
                "transaction_id": None,
                "issue": "Unverified credits remain",
                "detail": (
                    f"Rs {_format(unresolved_credit)} of credits are not yet verified against "
                    "original evidence."
                ),
            }
        )

    return {
        "taxpayer_label": payload.taxpayer_label,
        "financial_year": payload.financial_year,
        "summary": {
            "bank_credit_total": _format(total_credit),
            "bank_debit_total": _format(total_debit),
            "net_bank_movement": _format(total_credit - total_debit),
            "declared_income": _format(payload.declared_income),
            "difference_credits_over_declared_income": _format(difference),
            "verified_credit_total": _format(verified_credit),
            "unverified_credit_total": _format(unresolved_credit),
            "unexplained_credit_total": _format(unexplained_credit),
            "unresolved_credit_total": _format(unresolved_credit),
            "classification_is_not_taxability": True,
            "difference_is_not_automatically_income": True,
            "potential_addition_not_determined": True,
            "taxability_determined": False,
            "liability_admitted": False,
            "professional_review_required": True,
            "relevant_financial_year": payload.financial_year,
        },
        "day_book": rows,
        "bank_reconciliation_statement": bank_reconciliation,
        "receipt_classification_report": classification_report,
        "cash_flow_summary": cash_flow,
        "unexplained_transaction_report": unexplained_rows,
        "missing_evidence_checklist": checklist,
        "client_clarification_questions": clarification_questions,
        "review_gate": {
            "state": "professional_review_required",
            "reason": (
                "Accounting classification does not establish taxability. A professional must "
                "verify each ambiguous or unverified receipt before any position is taken."
            ),
        },
    }
