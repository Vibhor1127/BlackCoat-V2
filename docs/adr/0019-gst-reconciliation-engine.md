# ADR 0019 — Deterministic GST reconciliation engine

Date: 2026-12-15
Status: Accepted

## Context

M2d records individual reconciliation items with exact decimals, but the office
needs an engine that compares whole sets of normalized GST records: returns,
books, invoices, amendments and payment records. The engine must apply the
advocate's order: reconcile the numbers before any liability or entitlement
conclusion, keep every result tied to its original record, and never use a
language model as a calculator.

## Decision

1. **Normalized input with exact money.** `gst_reconciliation.py` accepts
   typed records with a stable `record_id`, a source type among returns, books,
   invoices, notes, amendments, ledgers and e-way bills, a tax period
   (`YYYY-MM`), invoice number, optional GSTINs, taxable value, optional rate
   and the four tax heads. Money uses `Decimal` with at most two decimal
   places and no negative values; invalid input is refused with 422.

2. **Deterministic matching, no model.** The engine:
   - flags duplicate records that repeat the same invoice in one source;
   - compares sales register against GSTR-1 and purchase register against
     GSTR-2B by supplier and normalized invoice number;
   - aligns a supplier amendment to its original invoice and reports the
     difference while keeping both reporting periods and the recipient
     records;
   - compares period totals of GSTR-1 against GSTR-3B and financial-year
     totals of GSTR-1 against GSTR-9;
   - classifies a same-total, different-tax-head difference (and a same-amount
     period shift) as a clerical candidate or a timing difference with zero
     revenue impact;
   - reports remaining amount differences and missing records as unexplained
     differences with a potential revenue impact.

3. **Every result references its records.** Each discrepancy carries the
   original `record_id`, source type, tax period and source reference for
   every record it used. The stored input and result sit together in one
   append-only run row.

4. **A demand is analysed, never admitted.** When a demand with lines is
   supplied, the engine separates duplicated allegations (the same invoice
   claimed more than once), amounts matched to a reconciled difference and
   unmatched amounts. It always reports `demand_correctness_determined=false`.
   Without demand lines it compares the total only. Every result has
   `liability_admitted=false`, `legal_entitlement_determined=false` and
   `requires_professional_review=true` on each discrepancy.

5. **Persistence and scope.** Migration `0018` adds `gst_reconciliation_runs`
   (matter, optional tax period, status, input JSON, result JSON, creator,
   time; 40 tables total). Routes live under
   `/api/v1/matters/{matter_id}/reconciliation/runs` (create, list, detail).
   Creation needs `finding.write` and records an audit event; reading needs
   matter read access; outsiders get 404.

6. **Advocate-derived regression fixtures.** `data/evaluation/gst_reconciliation_scenarios.json`
   holds two synthetic scenarios:
   - a departmental demand of Rs 5,64,000 against an apparent difference of
     Rs 562, with a GSTR-9 tax-head clerical error and a repeated invoice
     allegation in the demand;
   - original invoice tax Rs 100, recipient ITC of Rs 100 and a later supplier
     amendment to Rs 2, producing a difference of Rs 98 with both periods
     preserved.

## Consequences

- The office can reconcile a period from structured records before making any
  liability statement, and the advocate sees duplicated allegations and
  clerical candidates separately from unexplained differences.
- Record ingestion from real PDFs or CSV files is not built yet; callers pass
  normalized records. The engine is backend-only; no screen was added in this
  slice.
- `reconcile_gst` remains a pure function, so it is tested without a database
  and can be reused by the Income Tax investigation slice later.

## Rejected alternatives

- Computing totals in SQL floats or in the language model: exact decimals in
  one deterministic module keep every figure reproducible.
- Treating a matched invoice difference as admitted tax: the order of work puts
  reconciliation before liability and keeps the conclusion with the advocate.
- Storing only the result: without the input snapshot and record references a
  later reviewer cannot re-check the arithmetic.
