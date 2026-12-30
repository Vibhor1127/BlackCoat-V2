# ADR 0026 — Financial integrity corrections for GST and Income Tax

## Status

Accepted — 16 December 2026.

## Context

The first GST and Income Tax engines needed a financial-integrity review before
workspace and reporting work could rely on them. Duplicate detection grouped
records mainly by invoice reference, GSTIN conflicts could split one
transaction into separate exposure groups, and the Income Tax engine did not
compare imported balances with bank statements or match own-account transfer
legs.

## Decision

### GST

- Duplicate identity now includes document type (`source_type`), supplier
  identity (GSTIN, otherwise supplier name, otherwise unknown), invoice
  reference, financial year derived from the document date or tax period, and
  amendment/reversal lineage. Invoice number alone never establishes a
  duplicate.
- A duplicate is **confirmed** only when identity, all amounts and dates match
  and a supplier identity is known. Missing or inconsistent evidence produces a
  **suspected duplicate** that requires investigation and is excluded from
  confirmed totals.
- The same invoice reference under different GSTINs in one document type and
  year is a `gstin_candidate_match` report. Records are not merged. Entries are
  linked through a candidate exposure key so the largest candidate difference
  is counted once; ambiguous cross-year or multi-record references are not
  paired.
- Transaction exposure remains grouped by exposure key and the largest
  difference counts once. Return-total differences remain unallocated and are
  grouped by financial year with the largest view counted once. Summary fields
  now separate confirmed duplicates, suspected duplicates, GSTIN candidate
  matches, unallocated return differences and overlap-adjusted totals.

### Income Tax

- Narration and client-proposed labels produce only a **candidate
  classification**. A **verified classification** requires an explicit
  professional classification, verified status and supporting evidence.
- A checked statement doubles as a bank reconciliation statement: opening
  balance, total credits, total debits, expected closing balance, declared
  closing balance, difference, statement completeness and missing financial
  year months are reported.
- Own-account transfer pairs are matched deterministically (opposite legs,
  same amount and account, close date, shared reference/self/counterparty
  signal) and count once. Paired credits are excluded from external credits
  and unexplained credits while remaining unverified for taxability.
- A matched or verified bank credit is never treated as automatically explained
  for taxation. The summary keeps gross credits, own-account transfers,
  external credits, business receipts, loans, capital receipts, returned
  advances, refunds, declared income, unexplained credits and unresolved
  taxability separate.

All amounts remain `Decimal` with two-place formatting.

## Consequences

The engine is stricter and produces more investigation items. Existing
arithmetic results remain stable for consistent records. No result admits
liability or determines taxability.
