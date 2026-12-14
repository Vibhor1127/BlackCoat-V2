# Judicial decision corpus

No judgment text is stored here yet. This folder holds the ingestion format and the
rules for adding a decision.

## Rule

A decision enters BlackCoat only from an authoritative source that permits reuse.
The acquisition keeps the exact version, hash and source URL, and the decision
record points at that version. A citation string alone is never enough.

Do not add a decision from memory, from a summary, from proprietary annotation
content, or from a source whose licence forbids reuse. If the source cannot be
verified, the decision stays out of the registry.

## Required fields

- case name
- court or tribunal, and bench
- judgment date
- citation, and jurisdiction
- the governed source and exact version
- the statutory provisions addressed
- material facts
- questions of law
- relevant paragraph or page references (stored as passages)
- judicial reasoning
- ratio decidendi
- outcome
- subsequent judicial treatment, with a source for each treatment

## Priority issues for the first corpus

The office meets these issues most often:

1. GST return discrepancies.
2. Clerical reporting errors.
3. Actual revenue loss.
4. Supplier default.
5. Supplier invoice amendments.
6. ITC eligibility.
7. Blocked credit.
8. E-way bill discrepancies.
9. Natural justice.
10. Limitation.
11. Condonation of delay.

## Synthetic scenarios

Test scenarios live in the test suite and are marked `synthetic = true`. The
review endpoint refuses to approve them. They exercise the registry; they are not
authority and must never appear in a professional draft.
