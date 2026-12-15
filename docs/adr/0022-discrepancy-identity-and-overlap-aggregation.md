# ADR 0022 — Discrepancy identity and overlap aggregation

Status: Accepted (2026-12-15)

## Context

The GST engine compared pairs of records and added every difference. A supplier
amendment and a GSTR-2B difference could describe the same invoice difference,
so the summary could double-count potential exposure. Departmental demand lines
could also repeat the same allegation with a different GSTIN.

## Decision

1. Every discrepancy has a deterministic `discrepancy_id` derived from its kind,
   comparison, invoice identity and tax heads. Identical input produces identical
   identities.
2. Every discrepancy records a `comparison`, an `exposure_key`, an
   `aggregation_basis` and `overlaps_with` identities. Invoice-level differences
   use an invoice/GSTIN exposure key. Return-total differences use a return/FY
   key.
3. The summary groups invoice-level differences by exposure key and counts the
   maximum involved tax once. Clerical, duplicate and timing groups use the same
   rule.
4. GSTR-1 vs GSTR-3B period differences and GSTR-1 vs GSTR-9 annual differences
   stay in `unallocated_return_difference_total`. They are never added to
   transaction exposure, because a return total may repeat an invoice
   difference.
5. Duplicate demand lines are detected by invoice number regardless of GSTIN;
   the first line is kept for matching, later lines are reported with
   `different_gstin`. Demand amounts never increase the calculated exposure.
6. `liability_admitted` stays false. `legal_entitlement_determined` stays false
   for ITC reversal questions.

## Consequences

- The summary can be lower than the sum of raw differences. That is intentional:
  separate reporting differences remain visible without being counted as
  separate liabilities.
- Regression tests cover overlapping supplier amendment and GSTR-2B differences,
  duplicate demand allegations, cancelled invoices, GSTIN mismatch, rounding,
  partial payments, partial ITC reversals, multiple amendments, duplicate
  notes, complete/incomplete record coverage and exact Decimal arithmetic.
