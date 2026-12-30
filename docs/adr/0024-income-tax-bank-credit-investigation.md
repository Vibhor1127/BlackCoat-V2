# ADR 0024 — Income Tax bank-credit investigation

Status: Accepted (2026-12-15)

## Context

The advocate-derived scenario has Rs 50 lakh of bank credits and Rs 8 lakh of
declared income. Treating the Rs 42 lakh difference as undisclosed income would
reverse the burden of investigation and conflict with the professional
methodology. The engine must first investigate the nature of each credit.

## Decision

1. `income_tax.py` normalizes bank transactions with transaction date, value
   date, debit, credit, narration, account identity, counterparty, reference,
   supporting evidence, proposed classification and verification status.
2. Amounts use Decimal, are quantized to paise with half-up rounding, cannot be
   negative, and a transaction cannot have both debit and credit. Invalid input
   is rejected.
3. Classifications are business receipts, loans, loan repayments, own-account
   transfers, refunds, reversals, capital contributions, advances, returned
   advances, investments, interest receipts and unexplained transactions. An
   unclassified receipt stays visibly unclassified.
4. A narration keyword can only propose a candidate. It does not verify a
   classification. Every ambiguous, unverified or evidence-free transaction
   needs professional review.
5. The engine produces a transaction-wise day book, per-account movement
   statement, receipt classification report, cash flow summary, unexplained
   transaction report, missing evidence checklist and client clarification
   questions.
6. The summary reports the credit/declared-income difference but marks
   `difference_is_not_automatically_income`, `taxability_determined: false`,
   `potential_addition_not_determined: true` and `liability_admitted: false`.
   `unexplained_credit_total` includes only unexplained or unclassified
   credits, not the whole difference.
7. Bank reconciliation is explicitly a movement statement from imported
   records. It states that an independent cash book was not available.

## Consequences

- The Rs 42 lakh difference remains an investigation lead, not an addition.
- Loan agreements, own-account counterpart entries, capital records, advance
  contracts and interest calculations are requested as evidence before any
  position is taken.
- No tax is computed and no return is filed by this engine.
