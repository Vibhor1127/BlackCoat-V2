# ADR 0021 — GST reconciliation workspace and note/review records

Status: Accepted (2026-12-15)

## Context

The deterministic reconciliation engine existed only as an API. Staff and the
advocate need a workspace to enter records, compare returns, inspect demand
allegations and record observations without the system presenting any amount as
admitted or legally due.

## Decision

1. `ReconciliationWorkspace.tsx` is a first-class matter view in the existing
   React shell. It offers financial-year and tax-period selection, structured
   normalized record entry, department demand and line entry, labelled synthetic
   scenario loading, saved run history, and CSV report download.
2. The workspace displays comparison sections for sales register vs GSTR-1,
   ITC claimed vs GSTR-2A, ITC claimed vs GSTR-2B, GSTR-2A vs GSTR-2B,
   GSTR-1 vs GSTR-3B, GSTR-1 vs GSTR-9, credit/debit notes, supplier
   amendments, duplicate records and other checks. Each line shows tax-head
   differences, review tags, source references and record ids.
3. Review tags distinguish reporting mismatch, potential clerical error, timing
   difference, possible unpaid tax, duplicate departmental demand, unexplained
   discrepancy and unresolved legal liability. The result banner always states
   that no amount is admitted and that human review is required.
4. Migration `0020` adds append-only `gst_reconciliation_notes`. Staff with
   finding-write access can record observations without a professional decision.
   Advocate reviews need finding-review permission and professional authority,
   and must choose one of four decisions; none admits an amount as legally due.
5. The engine now also compares GSTR-2A with GSTR-2B and ITC claimed with
   GSTR-2A (only when both sources are present, to avoid false missing-record
   noise), and links credit/debit notes to their original invoice. A note with
   no original invoice becomes a missing-record discrepancy; a matched note is
   listed separately and never added as a second liability.
6. `GET /api/v1/matters/{id}/reconciliation/scenarios` serves the two labelled
   synthetic regression fixtures to the workspace.

## Consequences

- The workspace remains a professional review aid, not a generic chat or
  filing tool.
- The engine still does not parse PDF/CSV returns, GST portal files or GSTR-9C;
  those remain future work.
- Further Priority 2 edge-case coverage (partial payments, cancelled invoices,
  incorrect GSTIN detection, rounding differences, partial ITC reversals,
  multiple amendments to one invoice) is not yet implemented in the engine.
