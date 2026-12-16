"""Deterministic Income Tax bank-credit investigation.

The engine classifies candidate transactions, keeps a day book and reports
missing evidence. It never treats the difference between bank credits and
declared income as taxable income. Narration or a proposed label is only a
candidate classification; a verified classification requires professional
verification with supporting evidence. Exact Decimal arithmetic is used.
"""

from __future__ import annotations

import re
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
    original_narration: str = Field(default="", max_length=4000)
    narration: str = Field(default="", max_length=4000)
    account_identity: str = Field(min_length=1, max_length=200)
    counterparty: str = Field(default="", max_length=300)
    transaction_reference: str = Field(default="", max_length=200)
    supporting_evidence: str = Field(default="", max_length=1000)
    proposed_classification: Classification | None = None
    verified_classification: Classification | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    reviewed_by: str = Field(default="", max_length=200)
    review_note: str = Field(default="", max_length=2000)
    staff_observation: str = Field(default="", max_length=2000)

    _debit = field_validator("debit", mode="before")(_money)
    _credit = field_validator("credit", mode="before")(_money)

    @field_validator(
        "transaction_id",
        "narration",
        "original_narration",
        "counterparty",
        "transaction_reference",
    )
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

    def display_narration(self) -> str:
        return self.narration or self.original_narration


class BankAccountStatement(BaseModel):
    """Opening/closing balance and period covered by one bank statement."""

    account_identity: str = Field(min_length=1, max_length=200)
    opening_balance: Decimal
    closing_balance: Decimal
    period_from: date
    period_to: date
    statement_complete: bool = True
    source_reference: str = Field(default="", max_length=500)

    _opening = field_validator("opening_balance", mode="before")(_money)
    _closing = field_validator("closing_balance", mode="before")(_money)

    @model_validator(mode="after")
    def _period_order(self) -> BankAccountStatement:
        if self.period_to < self.period_from:
            raise ValueError("Statement period_to cannot be before period_from")
        return self


class IncomeTaxInvestigationInput(BaseModel):
    taxpayer_label: str = Field(default="Client", max_length=200)
    assessment_year: str = Field(default="", max_length=20)
    financial_year: str = Field(default="", max_length=20)
    declared_income: Decimal = Decimal("0")
    bank_transactions: list[BankTransaction] = Field(min_length=1, max_length=20000)
    account_statements: list[BankAccountStatement] = Field(default_factory=list, max_length=200)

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


def _classify(
    txn: BankTransaction,
) -> tuple[Classification, str, Classification | None, Classification]:
    """Return candidate, source, verified classification and effective class.

    A classification becomes verified only when a professional has explicitly
    recorded it, the transaction is marked verified and supporting evidence is
    present. Narration never establishes the source of funds.
    """
    candidate, source = _candidate(txn)
    verified: Classification | None = None
    if (
        txn.verified_classification is not None
        and txn.verification_status == VerificationStatus.VERIFIED
        and txn.supporting_evidence.strip()
    ):
        verified = txn.verified_classification
    return candidate, source, verified, verified or candidate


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


def _fy_months(financial_year: str) -> list[str]:
    match = re.fullmatch(r"(\d{4})-(\d{2})", financial_year.strip())
    if not match:
        return []
    start = int(match.group(1))
    end_year = start + 1
    if int(match.group(2)) != end_year % 100:
        return []
    return [f"{start}-{month:02d}" for month in range(4, 13)] + [
        f"{end_year}-{month:02d}" for month in range(1, 4)
    ]


def _months_between(start: date, end: date) -> set[str]:
    if end < start:
        return set()
    months: set[str] = set()
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.add(f"{year}-{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return months


def _own_account_pairs(
    transactions: list[BankTransaction],
    effective: list[Classification],
) -> dict[int, str]:
    """Pair opposite legs of own-account transfers so they count once."""
    credits = [index for index, txn in enumerate(transactions) if txn.credit > 0]
    debits = [index for index, txn in enumerate(transactions) if txn.debit > 0]
    pairs: dict[int, str] = {}
    used_debits: set[int] = set()
    pair_counter = 0
    for credit_index in credits:
        credit_txn = transactions[credit_index]
        for debit_index in debits:
            if debit_index in used_debits:
                continue
            debit_txn = transactions[debit_index]
            if debit_txn.account_identity == credit_txn.account_identity:
                continue
            if debit_txn.debit != credit_txn.credit:
                continue
            if abs((debit_txn.transaction_date - credit_txn.transaction_date).days) > 2:
                continue
            same_ref = bool(
                credit_txn.transaction_reference
                and credit_txn.transaction_reference == debit_txn.transaction_reference
            )
            counterparty_match = any(
                token
                and (
                    token.casefold() in credit_txn.counterparty.casefold()
                    or token.casefold() in debit_txn.counterparty.casefold()
                )
                for token in (debit_txn.account_identity, credit_txn.account_identity)
            )
            self_marked = (
                "self" in credit_txn.counterparty.casefold()
                or "self" in debit_txn.counterparty.casefold()
            )
            both_own = (
                effective[credit_index] == Classification.OWN_ACCOUNT_TRANSFERS
                and effective[debit_index] == Classification.OWN_ACCOUNT_TRANSFERS
            )
            if not (same_ref or counterparty_match or self_marked or both_own):
                continue
            pair_counter += 1
            pair_id = f"own-pair-{pair_counter}"
            pairs[credit_index] = pair_id
            pairs[debit_index] = pair_id
            used_debits.add(debit_index)
            break
    return pairs


def _day_book_rows(
    transactions: list[BankTransaction],
    effective: list[Classification],
    candidate: list[Classification],
    verified: list[Classification | None],
    sources: list[str],
    pairs: dict[int, str],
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
    for index, (original_index, txn) in enumerate(ordered):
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
                "original_narration": txn.original_narration or txn.narration,
                "proposed_narration": txn.narration,
                "narration": txn.narration,
                "debit": _format(txn.debit),
                "credit": _format(txn.credit),
                "running_net": _format(running[key]),
                "candidate_classification": candidate[original_index],
                "verified_classification": verified[original_index],
                "effective_classification": effective[original_index],
                "classification_status": (
                    "verified" if verified[original_index] is not None else "candidate"
                ),
                "classification_source": sources[original_index],
                "verification_status": txn.verification_status,
                "supporting_evidence": txn.supporting_evidence,
                "staff_observation": txn.staff_observation,
                "reviewed_by": txn.reviewed_by,
                "review_note": txn.review_note,
                "evidence_linked": bool(txn.supporting_evidence.strip()),
                "own_account_transfer_pair_id": pairs.get(original_index),
                "explained_for_taxation": False,
            }
        )
    return rows, total_credit, total_debit, running


def _bank_reconciliation(
    transactions: list[BankTransaction],
    statements: list[BankAccountStatement],
    financial_year: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    accounts = sorted({txn.account_identity for txn in transactions})
    expected_months = _fy_months(financial_year)
    gaps: list[dict[str, Any]] = []
    questions: list[str] = []
    statement_accounts = {statement.account_identity for statement in statements}
    rows: list[dict[str, Any]] = []
    if not statements:
        gaps.append(
            {
                "transaction_id": None,
                "account_identity": None,
                "issue": "Bank statements for opening and closing balances are not supplied",
                "detail": (
                    "Provide complete bank statements for the financial year, including "
                    "opening and closing balances, so the movement statement can be "
                    "reconciled to the bank."
                ),
            }
        )
        questions.append(
            "Provide the complete bank statement for each account for the financial year, "
            "including opening and closing balances."
        )
    for account in accounts:
        rows_in = [txn for txn in transactions if txn.account_identity == account]
        credits = sum((txn.credit for txn in rows_in), Decimal("0"))
        debits = sum((txn.debit for txn in rows_in), Decimal("0"))
        net = credits - debits
        account_statements = sorted(
            (statement for statement in statements if statement.account_identity == account),
            key=lambda statement: statement.period_from,
        )
        transaction_months = {txn.transaction_date.strftime("%Y-%m") for txn in rows_in}
        statement_months: set[str] = set()
        for statement in account_statements:
            statement_months |= _months_between(statement.period_from, statement.period_to)
        covered = statement_months if account_statements else transaction_months
        if expected_months:
            missing = [month for month in expected_months if month not in covered]
        else:
            missing = []
        opening: Decimal | None = None
        closing: Decimal | None = None
        difference: Decimal | None = None
        complete = bool(account_statements) and all(
            statement.statement_complete for statement in account_statements
        )
        if account_statements:
            opening = account_statements[0].opening_balance
            closing = account_statements[-1].closing_balance
            difference = opening + net - closing
            if difference == Decimal("0") and complete and not missing:
                status = "reconciled_movement"
            elif not complete:
                status = "incomplete_statement"
            elif missing:
                status = "statement_period_incomplete"
            else:
                status = "balance_mismatch"
        else:
            status = "statement_not_supplied"
        if missing:
            gap = {
                "transaction_id": None,
                "account_identity": account,
                "issue": "Statement or transaction records are missing for some months",
                "detail": (
                    "No statement coverage was recorded for: "
                    + ", ".join(missing)
                    + ". Supply the missing statements or confirm that no entries exist."
                ),
            }
            gaps.append(gap)
            question = (
                f"Provide the bank statement for account {account} for the missing periods: "
                + ", ".join(missing)
                + "."
            )
            if question not in questions:
                questions.append(question)
        if account_statements and not complete:
            gaps.append(
                {
                    "transaction_id": None,
                    "account_identity": account,
                    "issue": "Bank statement is marked incomplete",
                    "detail": (
                        "The supplied statement for this account is missing pages or "
                        "entries. Obtain a complete statement before relying on the totals."
                    ),
                }
            )
        if difference is not None and difference != Decimal("0"):
            gaps.append(
                {
                    "transaction_id": None,
                    "account_identity": account,
                    "issue": (
                        "Opening balance, credits, debits and closing balance do not reconcile"
                    ),
                    "detail": (
                        f"Opening balance plus credits minus debits differs from the "
                        f"closing balance by Rs {_format(abs(difference))} "
                        f"({'excess' if difference > 0 else 'shortfall'}). "
                        "A transaction may be missing or duplicated."
                    ),
                }
            )
        rows.append(
            {
                "account_identity": account,
                "opening_balance": _format(opening) if opening is not None else None,
                "total_credits": _format(credits),
                "total_debits": _format(debits),
                "net_movement": _format(net),
                "closing_movement": _format(net),
                "declared_closing_balance": _format(closing) if closing is not None else None,
                "expected_closing_balance": (
                    _format(opening + net) if opening is not None else None
                ),
                "balance_difference": (_format(difference) if difference is not None else None),
                "statement_count": len(account_statements),
                "statement_complete": complete if account_statements else False,
                "missing_periods": missing,
                "prepared_from_imported_records": True,
                "reconciled_with_independent_cash_book": bool(
                    account_statements and status == "reconciled_movement"
                ),
                "status": status,
                "source_references": [
                    statement.source_reference
                    for statement in account_statements
                    if statement.source_reference
                ],
            }
        )
    for orphan in sorted(statement_accounts - set(accounts)):
        gaps.append(
            {
                "transaction_id": None,
                "account_identity": orphan,
                "issue": "Statement supplied for an account with no imported transactions",
                "detail": (
                    "Import the transactions for this account or remove the statement from "
                    "the assessment scope."
                ),
            }
        )
        questions.append(
            f"Import the transactions for account {orphan}, or confirm that it is outside "
            "this assessment."
        )
    return rows, gaps, questions


def investigate_income_tax(payload: IncomeTaxInvestigationInput) -> dict[str, Any]:
    """Build reports without deciding taxability or admitting any liability."""
    transactions = payload.bank_transactions
    candidates: list[Classification] = []
    sources: list[str] = []
    verified: list[Classification | None] = []
    effective: list[Classification] = []
    for txn in transactions:
        candidate_class, source, verified_class, effective_class = _classify(txn)
        candidates.append(candidate_class)
        sources.append(source)
        verified.append(verified_class)
        effective.append(effective_class)

    pairs = _own_account_pairs(transactions, effective)
    # A matched pair of opposite legs is an own-account transfer for accounting
    # purposes. It is still not treated as explained for taxation.
    for pair_index in pairs:
        if verified[pair_index] is None:
            effective[pair_index] = Classification.OWN_ACCOUNT_TRANSFERS
            if candidates[pair_index] not in AMBIGUOUS_CLASSES:
                candidates[pair_index] = Classification.OWN_ACCOUNT_TRANSFERS
                sources[pair_index] = "own_account_pair_candidate"
    rows, total_credit, total_debit, running = _day_book_rows(
        transactions, effective, candidates, verified, sources, pairs
    )
    difference = total_credit - payload.declared_income
    classifications: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "transaction_count": 0,
            "total_credit": Decimal("0"),
            "total_debit": Decimal("0"),
            "verified_transaction_count": 0,
            "candidate_transaction_count": 0,
        }
    )
    missing_evidence: list[dict[str, Any]] = []
    unexplained_rows: list[dict[str, Any]] = []
    clarification_questions: list[str] = []
    unresolved_credit = Decimal("0")
    unexplained_credit = Decimal("0")
    verified_credit = Decimal("0")
    ambiguous_count = 0
    unmatched_verification_count = 0
    verified_business_receipts = Decimal("0")
    verified_business_receipts_evidence = Decimal("0")

    for index, txn in enumerate(transactions):
        candidate_class = candidates[index]
        classification = effective[index]
        source = sources[index]
        verified_class = verified[index]
        reference = txn.transaction_id or f"TXN-{index + 1:04d}"
        has_evidence = bool(txn.supporting_evidence.strip())
        is_verified = verified_class is not None
        if not is_verified:
            unmatched_verification_count += 1
        if txn.verification_status == VerificationStatus.VERIFIED and not has_evidence:
            missing_evidence.append(
                {
                    "transaction_id": reference,
                    "issue": "Marked verified without supporting evidence",
                    "detail": (
                        "A transaction cannot be treated as verified until the evidence "
                        "reference is recorded."
                    ),
                }
            )
        if candidate_class in AMBIGUOUS_CLASSES and not is_verified:
            ambiguous_count += 1
        entry = classifications[classification]
        entry["transaction_count"] += 1
        entry["total_credit"] += txn.credit
        entry["total_debit"] += txn.debit
        if is_verified:
            entry["verified_transaction_count"] += 1
        else:
            entry["candidate_transaction_count"] += 1

        if txn.verification_status == VerificationStatus.VERIFIED:
            verified_credit += txn.credit
        else:
            unresolved_credit += txn.credit
        if classification in (
            Classification.UNEXPLAINED_TRANSACTION,
            Classification.UNCLASSIFIED,
        ):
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
                    "candidate_classification": candidate_class,
                    "verified_classification": verified_class,
                    "classification_source": source,
                    "verification_status": txn.verification_status,
                    "reason_unresolved": (
                        "No supported classification is available; the nature of the receipt "
                        "is not established."
                    ),
                }
            )
        if verified_class == Classification.BUSINESS_RECEIPTS and txn.credit > 0:
            verified_business_receipts += txn.credit
            if txn.supporting_evidence.strip():
                verified_business_receipts_evidence += txn.credit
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
        if not is_verified:
            question = _question_for(candidate_class)
            if question not in clarification_questions:
                clarification_questions.append(question)

    classification_report = [
        {
            "classification": classification.value,
            "transaction_count": values["transaction_count"],
            "total_credit": _format(values["total_credit"]),
            "total_debit": _format(values["total_debit"]),
            "verified_transaction_count": values["verified_transaction_count"],
            "candidate_transaction_count": values["candidate_transaction_count"],
            "professional_review_required": (
                classification in AMBIGUOUS_CLASSES or values["candidate_transaction_count"] > 0
            ),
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

    bank_reconciliation, statement_gaps, statement_questions = _bank_reconciliation(
        transactions, payload.account_statements, payload.financial_year
    )
    missing_evidence.extend(statement_gaps)
    for question in statement_questions:
        if question not in clarification_questions:
            clarification_questions.append(question)

    own_account_credit = Decimal("0")
    for index, txn in enumerate(transactions):
        if txn.credit > 0 and (
            index in pairs or effective[index] == Classification.OWN_ACCOUNT_TRANSFERS
        ):
            own_account_credit += txn.credit
    external_credits = total_credit - own_account_credit
    credit_by_class = {
        classification: sum(
            (
                txn.credit
                for i, txn in enumerate(transactions)
                if effective[i] == classification and txn.credit > 0
            ),
            Decimal("0"),
        )
        for classification in Classification
    }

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
    if unmatched_verification_count:
        checklist.append(
            {
                "transaction_id": None,
                "issue": "Matched bank credits are not automatically explained for taxation",
                "detail": (
                    "A bank credit, even when matched to a narration or label, does not prove "
                    "its source or taxability. Each receipt needs evidence and a professional "
                    "conclusion before it is treated as explained."
                ),
            }
        )

    return {
        "taxpayer_label": payload.taxpayer_label,
        "assessment_year": payload.assessment_year,
        "financial_year": payload.financial_year,
        "summary": {
            "bank_credit_total": _format(total_credit),
            "bank_debit_total": _format(total_debit),
            "gross_bank_credits": _format(total_credit),
            "own_account_transfer_credit_total": _format(own_account_credit),
            "external_bank_credits": _format(external_credits),
            "business_receipts_total": _format(credit_by_class[Classification.BUSINESS_RECEIPTS]),
            "verified_business_receipts_total": _format(verified_business_receipts),
            "verified_business_receipts_with_evidence_total": _format(
                verified_business_receipts_evidence
            ),
            "loan_receipts_total": _format(credit_by_class[Classification.LOANS]),
            "capital_receipts_total": _format(
                credit_by_class[Classification.CAPITAL_CONTRIBUTIONS]
            ),
            "returned_advances_total": _format(credit_by_class[Classification.RETURNED_ADVANCES]),
            "refund_receipts_total": _format(credit_by_class[Classification.REFUNDS]),
            "interest_receipts_total": _format(credit_by_class[Classification.INTEREST_RECEIPTS]),
            "net_bank_movement": _format(total_credit - total_debit),
            "declared_income": _format(payload.declared_income),
            "difference_credits_over_declared_income": _format(difference),
            "verified_credit_total": _format(verified_credit),
            "unverified_credit_total": _format(unresolved_credit),
            "unexplained_credit_total": _format(unexplained_credit),
            "unresolved_credit_total": _format(unresolved_credit),
            "unresolved_taxability_total": _format(unresolved_credit),
            "explained_for_taxation_credit_total": "0.00",
            "matched_to_declared_income_total": "0.00",
            "matched_credit_is_not_automatically_explained": True,
            "classification_is_not_taxability": True,
            "narration_is_not_source_of_funds": True,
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
