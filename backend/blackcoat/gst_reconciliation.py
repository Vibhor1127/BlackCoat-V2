"""Deterministic GST financial reconciliation.

This module compares normalized GST records (returns, books, invoices,
amendments and ledgers) with exact Decimal arithmetic. It never uses a model
to compute money and never decides liability, ITC entitlement or the
correctness of a departmental demand. Every discrepancy names the original
records it came from, and every result is a candidate for professional review.

Every discrepancy has a deterministic identity and an exposure aggregation key.
Separate reporting differences stay visible, but the same underlying
transaction difference is never added twice to an exposure summary.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MONEY = Decimal("0.01")
ZERO = Decimal("0.00")

SOURCE_TYPES = (
    "gstr1",
    "gstr3b",
    "gstr9",
    "gstr2a",
    "gstr2b",
    "sales_register",
    "purchase_register",
    "supplier_invoice",
    "credit_note",
    "debit_note",
    "supplier_amendment",
    "electronic_ledger",
    "eway_bill",
    "payment_record",
)

NOTICE = (
    "Deterministic arithmetic reconciliation of recorded figures. It does not decide "
    "liability, input tax credit entitlement or the correctness of any demand. "
    "Every line refers to its original record; an advocate must review it. "
    "Overlapping discrepancies are aggregated by transaction identity and are not "
    "added as separate liabilities."
)

AGGREGATION_RULES = (
    "Every discrepancy has a deterministic discrepancy_id and an exposure_key.",
    "Invoice-specific differences share one transaction exposure group; the largest "
    "difference is counted once and smaller/overlapping views are preserved as "
    "separate discrepancies with overlaps_with references.",
    "Return-total differences (GSTR-1 vs GSTR-3B, GSTR-1 vs GSTR-9) are reported as "
    "unallocated return differences and are never added to transaction exposure.",
    "Clerical candidates and timing differences are grouped by exposure_key and the "
    "largest involved amount in the group is counted once.",
    "Repeated departmental demand lines for the same invoice are duplicate allegations; "
    "only the first line is matched against reconciled exposure.",
)


def _money(value: Decimal) -> str:
    return str(value.quantize(MONEY))


def _check_money(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    try:
        quantum = value.quantize(MONEY)
    except InvalidOperation as exc:  # pragma: no cover - pydantic catches malformed input
        raise ValueError("Amount is not a valid decimal") from exc
    if quantum != value:
        raise ValueError("Amount must have at most two decimal places")
    if value < ZERO:
        raise ValueError("Amount must not be negative")
    return quantum


class GstRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1, max_length=80)
    source_type: Literal[SOURCE_TYPES]  # type: ignore[valid-type]
    tax_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    invoice_no: str = Field(min_length=1, max_length=120)
    supplier_gstin: str = Field(default="", max_length=20)
    supplier_name: str = Field(default="", max_length=200)
    recipient_gstin: str = Field(default="", max_length=20)
    document_date: str | None = Field(default=None, max_length=40)
    taxable_value: Decimal = Field(default=ZERO)
    rate: Decimal | None = Field(default=None, ge=0, le=100)
    cgst: Decimal = Field(default=ZERO)
    sgst: Decimal = Field(default=ZERO)
    igst: Decimal = Field(default=ZERO)
    cess: Decimal = Field(default=ZERO)
    amendment_of: str | None = Field(default=None, max_length=120)
    amendment_kind: Literal["increase", "decrease", "other"] | None = None
    document_status: Literal["active", "cancelled"] = "active"
    reversal_of: str | None = Field(default=None, max_length=120)
    source_reference: str = Field(default="", max_length=200)

    @field_validator("taxable_value", "cgst", "sgst", "igst", "cess")
    @classmethod
    def _validate_money(cls, value: Decimal) -> Decimal:
        checked = _check_money(value)
        assert checked is not None
        return checked


class DemandLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: str = Field(min_length=1, max_length=80)
    invoice_no: str = Field(default="", max_length=120)
    supplier_gstin: str = Field(default="", max_length=20)
    tax_period: str = Field(default="", max_length=10)
    amount: Decimal
    description: str = Field(default="", max_length=500)

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, value: Decimal) -> Decimal:
        checked = _check_money(value)
        assert checked is not None
        return checked


class DemandInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: str = Field(default="", max_length=200)
    amount: Decimal
    lines: list[DemandLine] = Field(default_factory=list, max_length=2000)

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, value: Decimal) -> Decimal:
        checked = _check_money(value)
        assert checked is not None
        return checked


def _key_part(value: str) -> str:
    return "".join(ch for ch in value.upper() if ch.isalnum())


def _invoice_key(record: GstRecord) -> tuple[str, str]:
    return (_key_part(record.supplier_gstin), _key_part(record.invoice_no))


def _record_financial_year(record: GstRecord) -> str:
    """Use the document date when valid; fall back to the tax period."""
    raw = (record.document_date or "").strip()
    year: int | None = None
    month: int | None = None
    parts = raw.replace("/", "-").split("-")
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        if len(parts[0]) == 4:
            year, month = int(parts[0]), int(parts[1])
        elif len(parts[2]) == 4:
            year, month = int(parts[2]), int(parts[1])
    if year is not None and month is not None and 1 <= month <= 12:
        if month >= 4:
            return f"{year}-{(year + 1) % 100:02d}"
        return f"{year - 1}-{year % 100:02d}"
    return _financial_year(record.tax_period)


def _supplier_identity(record: GstRecord) -> str:
    gstin = _key_part(record.supplier_gstin)
    if gstin:
        return f"gstin:{gstin}"
    name = _key_part(record.supplier_name)
    if name:
        return f"name:{name}"
    return "unknown"


def _lineage(record: GstRecord) -> str:
    return _key_part(record.amendment_of or record.reversal_of or "")


def _invoice_group(gstin: str, invoice_no: str) -> str:
    return f"invoice:{_key_part(gstin)}:{_key_part(invoice_no)}"


def _tax_total(record: GstRecord) -> Decimal:
    return record.cgst + record.sgst + record.igst + record.cess


def _financial_year(tax_period: str) -> str:
    year, month = (int(part) for part in tax_period.split("-"))
    if month >= 4:
        return f"{year}-{(year + 1) % 100:02d}"
    return f"{year - 1}-{year % 100:02d}"


def _expected_tax(record: GstRecord) -> Decimal | None:
    if record.rate is None:
        return None
    return (record.taxable_value * record.rate / Decimal("100")).quantize(MONEY)


def _ref(record: GstRecord) -> dict[str, str]:
    return {
        "record_id": record.record_id,
        "source_type": record.source_type,
        "tax_period": record.tax_period,
        "invoice_no": record.invoice_no,
        "source_reference": record.source_reference,
    }


def _heads(record: GstRecord) -> dict[str, str]:
    return {
        "cgst": _money(record.cgst),
        "sgst": _money(record.sgst),
        "igst": _money(record.igst),
        "cess": _money(record.cess),
        "total_tax": _money(_tax_total(record)),
    }


def _difference(a: GstRecord, b: GstRecord) -> dict[str, str]:
    return {
        "taxable_value": _money(a.taxable_value - b.taxable_value),
        "cgst": _money(a.cgst - b.cgst),
        "sgst": _money(a.sgst - b.sgst),
        "igst": _money(a.igst - b.igst),
        "cess": _money(a.cess - b.cess),
        "total_tax": _money(_tax_total(a) - _tax_total(b)),
    }


def _discrepancy_id(
    *,
    kind: str,
    comparison: str,
    records: list[GstRecord],
    invoice_no: str,
    periods: list[str],
) -> str:
    payload = "|".join(
        [
            kind,
            comparison,
            _key_part(invoice_no),
            ",".join(periods),
            ",".join(sorted(ref.record_id for ref in records)),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _discrepancy(
    *,
    kind: str,
    comparison: str,
    classification: str,
    records: list[GstRecord],
    differences: dict[str, str],
    impact: Decimal,
    clerical: bool = False,
    timing: bool = False,
    duplicate: bool = False,
    invoice_no: str = "",
    supplier_gstin: str = "",
    explanation: str,
    gstin_conflict: bool = False,
) -> dict:
    periods = sorted({row.tax_period for row in records})
    refs = [_ref(row) for row in records]
    gstin_conflict_candidate = False
    if invoice_no:
        gstin_conflict_candidate = gstin_conflict and bool(supplier_gstin)
        if gstin_conflict_candidate:
            years = sorted({_record_financial_year(row) for row in records})
            waiver = _key_part(invoice_no)
            exposure_key = f"candidate:{waiver}:{','.join(years)}"
            aggregation_basis = "candidate_match"
        else:
            exposure_key = _invoice_group(supplier_gstin, invoice_no)
            aggregation_basis = "transaction"
    else:
        exposure_key = f"return:{comparison}:{','.join(periods)}"
        aggregation_basis = "return_total"
    return {
        "discrepancy_id": _discrepancy_id(
            kind=kind,
            comparison=comparison,
            records=records,
            invoice_no=invoice_no,
            periods=periods,
        ),
        "kind": kind,
        "comparison": comparison,
        "classification": classification,
        "invoice_no": invoice_no,
        "supplier_gstin": supplier_gstin,
        "tax_periods": periods,
        "records": refs,
        "differences": differences,
        "potential_revenue_impact": _money(impact),
        "exposure_key": exposure_key,
        "aggregation_basis": aggregation_basis,
        "gstin_conflict_candidate": gstin_conflict_candidate,
        "duplicate_confidence": None,
        "clerical_candidate": clerical,
        "timing_only": timing,
        "duplicate": duplicate,
        "requires_professional_review": True,
        "requires_investigation": gstin_conflict_candidate,
        "explanation": explanation,
    }


def _gstin_conflict_records(records: list[GstRecord]) -> set[str]:
    """Find invoice references that appear under different GSTINs in one year."""
    buckets: dict[tuple[str, str, str], set[str]] = {}
    for record in records:
        if record.source_type in {"gstr3b", "gstr9", "payment_record"}:
            continue
        gstin = _key_part(record.supplier_gstin)
        if not gstin:
            continue
        key = (record.source_type, _key_part(record.invoice_no), _record_financial_year(record))
        buckets.setdefault(key, set()).add(gstin)
    conflicted: set[str] = set()
    for record in records:
        key = (record.source_type, _key_part(record.invoice_no), _record_financial_year(record))
        gstins = buckets.get(key, set())
        if len(gstins) > 1:
            conflicted.add(record.record_id)
    return conflicted


def _duplicates(records: list[GstRecord]) -> list[dict]:
    """Group by document type, supplier, invoice, year and amendment lineage.

    A duplicate is confirmed only when the identity and all amounts match. Rows
    that share an invoice reference but differ in date, amount, year, supplier or
    lineage are suspected duplicates that need investigation.
    """
    conflicted = _gstin_conflict_records(records)
    groups: dict[tuple[str, ...], list[GstRecord]] = {}
    for record in records:
        if record.source_type in {"gstr3b", "gstr9", "payment_record"}:
            continue
        if record.document_status == "cancelled":
            continue
        if record.record_id in conflicted:
            continue
        key = (
            record.source_type,
            _supplier_identity(record),
            _key_part(record.invoice_no),
            _record_financial_year(record),
            _lineage(record),
        )
        groups.setdefault(key, []).append(record)
    found: list[dict] = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        first = rows[0]
        amounts = {(row.taxable_value, row.cgst, row.sgst, row.igst, row.cess) for row in rows}
        dates = {(row.document_date or "").strip() for row in rows}
        same_amounts = len(amounts) == 1
        same_date = len(dates) == 1
        known_supplier = _supplier_identity(first) != "unknown"
        confirmed = same_amounts and same_date and known_supplier
        excess = sum((_tax_total(row) for row in rows[1:]), ZERO)
        entry = _discrepancy(
            kind="duplicate_record" if confirmed else "suspected_duplicate_record",
            comparison=f"duplicate:{first.source_type}",
            classification="duplicate_record" if confirmed else "suspected_duplicate",
            records=rows,
            differences={
                "taxable_value": "0.00",
                "cgst": "0.00",
                "sgst": "0.00",
                "igst": "0.00",
                "cess": "0.00",
                "total_tax": _money(excess),
            },
            impact=ZERO,
            duplicate=True,
            invoice_no=first.invoice_no,
            supplier_gstin=first.supplier_gstin,
            explanation=(
                f"{len(rows)} records share one invoice reference in {first.source_type}. "
                + (
                    "Supplier, financial year, document type and amounts match; treat as a "
                    "confirmed duplicate pending review."
                    if confirmed
                    else "Supplier, date or amounts are missing or inconsistent; treat this "
                    "only as a suspected duplicate requiring investigation, not as a merge "
                    "of unrelated transactions."
                )
            ),
        )
        entry["duplicate_confidence"] = "confirmed" if confirmed else "suspected"
        found.append(entry)

    # Same invoice reference under different GSTINs in one document type and year.
    buckets: dict[tuple[str, str, str], list[GstRecord]] = {}
    for record in records:
        if record.source_type in {"gstr3b", "gstr9", "payment_record"}:
            continue
        if record.document_status == "cancelled":
            continue
        if record.record_id not in conflicted:
            continue
        key = (record.source_type, _key_part(record.invoice_no), _record_financial_year(record))
        buckets.setdefault(key, []).append(record)
    for rows in buckets.values():
        first = rows[0]
        entry = _discrepancy(
            kind="gstin_candidate_match",
            comparison=f"gstin_conflict:{first.source_type}",
            classification="candidate_match_requires_investigation",
            records=rows,
            differences={
                "taxable_value": "0.00",
                "cgst": "0.00",
                "sgst": "0.00",
                "igst": "0.00",
                "cess": "0.00",
                "total_tax": "0.00",
            },
            impact=ZERO,
            duplicate=True,
            invoice_no=first.invoice_no,
            supplier_gstin=first.supplier_gstin,
            gstin_conflict=True,
            explanation=(
                "The same invoice reference appears with different GSTINs in "
                f"{first.source_type} for {_record_financial_year(first)}. This is a "
                "candidate match for investigation; do not merge the records or treat "
                "them as confirmed duplicates."
            ),
        )
        entry["duplicate_confidence"] = "suspected"
        found.append(entry)
    return found


def _pair_context(
    a: GstRecord, b: GstRecord, source_a: str, source_b: str
) -> tuple[str, dict[str, str], Decimal, Decimal]:
    diff = _difference(a, b)
    total_diff = _tax_total(a) - _tax_total(b)
    taxable_diff = a.taxable_value - b.taxable_value
    return diff, {"diff": diff, "total": total_diff, "taxable": taxable_diff}


def _compare_one_pair(
    a: GstRecord,
    b: GstRecord,
    source_a: str,
    source_b: str,
    comparison: str,
    *,
    candidate_match: bool = False,
) -> list[dict]:
    diff, totals = _pair_context(a, b, source_a, source_b)
    total_diff = totals["total"]
    taxable_diff = totals["taxable"]
    found: list[dict] = []
    gstin_differs = _key_part(a.supplier_gstin) != _key_part(b.supplier_gstin)
    conflict = candidate_match or gstin_differs
    if gstin_differs:
        found.append(
            _discrepancy(
                kind="gstin_mismatch",
                comparison=comparison,
                classification="reporting_mismatch",
                records=[a, b],
                differences=diff,
                impact=ZERO,
                invoice_no=a.invoice_no or b.invoice_no,
                supplier_gstin=a.supplier_gstin or b.supplier_gstin,
                gstin_conflict=True,
                explanation=(
                    f"The same invoice reference appears in {source_a} and {source_b} "
                    "with different GSTINs. Treat this as a reporting mismatch and a "
                    "candidate match for investigation until the correct GSTIN is "
                    "confirmed from the invoice."
                ),
            )
        )
    if a.document_status != b.document_status:
        found.append(
            _discrepancy(
                kind="cancelled_invoice_mismatch",
                comparison=comparison,
                classification="reporting_mismatch",
                records=[a, b],
                differences=diff,
                impact=ZERO,
                invoice_no=a.invoice_no or b.invoice_no,
                supplier_gstin=a.supplier_gstin or b.supplier_gstin,
                explanation=(
                    f"This invoice is {a.document_status} in {source_a} but "
                    f"{b.document_status} in {source_b}. Reporting mismatch only; "
                    "no liability is inferred from a cancelled invoice."
                ),
            )
        )
        return found
    if a.document_status == "cancelled" and b.document_status == "cancelled":
        return found
    if total_diff == ZERO and taxable_diff == ZERO:
        if a.cgst != b.cgst or a.sgst != b.sgst or a.igst != b.igst or a.cess != b.cess:
            found.append(
                _discrepancy(
                    kind="tax_head_misallocation",
                    comparison=comparison,
                    classification="clerical_reporting_error",
                    records=[a, b],
                    differences=diff,
                    impact=ZERO,
                    clerical=True,
                    invoice_no=a.invoice_no,
                    supplier_gstin=a.supplier_gstin,
                    explanation=(
                        f"{source_a} and {source_b} report the same total tax under "
                        "different tax heads."
                    ),
                )
            )
        elif a.tax_period != b.tax_period:
            found.append(
                _discrepancy(
                    kind="reporting_period_difference",
                    comparison=comparison,
                    classification="reporting_period_difference",
                    records=[a, b],
                    differences=diff,
                    impact=ZERO,
                    timing=True,
                    invoice_no=a.invoice_no,
                    supplier_gstin=a.supplier_gstin,
                    explanation=(
                        f"The invoice appears in {source_a} for {a.tax_period} and "
                        f"in {source_b} for {b.tax_period} with the same amounts."
                    ),
                )
            )
        return found
    if total_diff == ZERO and taxable_diff == ZERO:
        return found
    found.append(
        _discrepancy(
            kind="amount_difference",
            comparison=comparison,
            classification="amount_difference",
            records=[a, b],
            differences=diff,
            impact=abs(total_diff) if total_diff != ZERO else abs(taxable_diff),
            invoice_no=a.invoice_no,
            supplier_gstin=a.supplier_gstin,
            gstin_conflict=conflict,
            explanation=(
                f"{source_a} and {source_b} differ for this invoice. "
                "The difference is unexplained until reviewed."
                + (
                    " GSTINs differ, so this is also a candidate match requiring investigation."
                    if conflict
                    else ""
                )
            ),
        )
    )
    return found


def _compare_pair(records: list[GstRecord], source_a: str, source_b: str) -> list[dict]:
    rows_a = [row for row in records if row.source_type == source_a]
    rows_b = [row for row in records if row.source_type == source_b]
    conflicted = _gstin_conflict_records(records)
    if not rows_a or not rows_b:
        return []
    comparison = f"{source_a}__{source_b}"
    by_key_a: dict[tuple[str, str], GstRecord] = {}
    for row in rows_a:
        by_key_a.setdefault(_invoice_key(row), row)
    by_key_b: dict[tuple[str, str], GstRecord] = {}
    for row in rows_b:
        by_key_b.setdefault(_invoice_key(row), row)
    found: list[dict] = []
    used_a: set[str] = set()
    used_b: set[str] = set()
    for key in sorted(set(by_key_a) & set(by_key_b)):
        a = by_key_a[key]
        b = by_key_b[key]
        used_a.add(a.record_id)
        used_b.add(b.record_id)
        found.extend(_compare_one_pair(a, b, source_a, source_b, comparison))

    # Match conflicting references with the same invoice number but different GSTIN.
    unmatched_a_by_invoice: dict[str, list[GstRecord]] = {}
    for row in rows_a:
        if row.record_id not in used_a:
            unmatched_a_by_invoice.setdefault(_key_part(row.invoice_no), []).append(row)
    unmatched_b_by_invoice: dict[str, list[GstRecord]] = {}
    for row in rows_b:
        if row.record_id not in used_b:
            unmatched_b_by_invoice.setdefault(_key_part(row.invoice_no), []).append(row)
    for invoice in sorted(set(unmatched_a_by_invoice) & set(unmatched_b_by_invoice)):
        left = unmatched_a_by_invoice[invoice]
        right = unmatched_b_by_invoice[invoice]
        # Only pair unique references in the same financial year. Ambiguous
        # references stay separate so unrelated transactions are not merged.
        if len(left) != 1 or len(right) != 1:
            continue
        a, b = left[0], right[0]
        if _record_financial_year(a) != _record_financial_year(b):
            continue
        used_a.add(a.record_id)
        used_b.add(b.record_id)
        context = _compare_one_pair(a, b, source_a, source_b, comparison, candidate_match=True)
        found.extend(context)

    for key in sorted(set(by_key_a) | set(by_key_b)):
        a = by_key_a.get(key)
        b = by_key_b.get(key)
        present = a if a is not None else b
        other = source_b if a is not None else source_a
        assert present is not None
        if present.record_id in used_a or present.record_id in used_b:
            continue
        if present.document_status == "cancelled":
            continue
        found.append(
            _discrepancy(
                kind="missing_record",
                comparison=comparison,
                classification="missing_record",
                records=[present],
                differences={
                    "taxable_value": _money(present.taxable_value),
                    "cgst": _money(present.cgst),
                    "sgst": _money(present.sgst),
                    "igst": _money(present.igst),
                    "cess": _money(present.cess),
                    "total_tax": _money(_tax_total(present)),
                },
                impact=_tax_total(present),
                invoice_no=present.invoice_no,
                supplier_gstin=present.supplier_gstin,
                gstin_conflict=present.record_id in conflicted,
                explanation=(
                    f"This invoice is recorded in {present.source_type} and absent from {other}."
                    + (
                        " The same invoice reference also appears under another GSTIN; "
                        "this is a candidate match requiring investigation."
                        if present.record_id in conflicted
                        else ""
                    )
                ),
            )
        )
    return found


def _rounding_differences(records: list[GstRecord]) -> list[dict]:
    found: list[dict] = []
    for record in records:
        if record.source_type in {"payment_record", "electronic_ledger", "gstr3b", "gstr9"}:
            continue
        if record.document_status == "cancelled":
            continue
        expected = _expected_tax(record)
        if expected is None:
            continue
        actual = _tax_total(record)
        delta = actual - expected
        if delta == ZERO or abs(delta) > Decimal("1.00"):
            continue
        found.append(
            _discrepancy(
                kind="rounding_difference",
                comparison=f"rounding:{record.source_type}",
                classification="rounding_difference",
                records=[record],
                differences={
                    "taxable_value": "0.00",
                    "cgst": "0.00",
                    "sgst": "0.00",
                    "igst": "0.00",
                    "cess": "0.00",
                    "total_tax": _money(delta),
                },
                impact=ZERO,
                clerical=True,
                invoice_no=record.invoice_no,
                supplier_gstin=record.supplier_gstin,
                explanation=(
                    f"Tax on this record differs from taxable value x rate by {_money(delta)} "
                    "(within one rupee). Treated as a rounding candidate, not a liability."
                ),
            )
        )
    return found


def _note_reconciliation(records: list[GstRecord]) -> tuple[list[dict], list[dict]]:
    """Link credit and debit notes to their original invoice without double counting."""
    notes_rows = [row for row in records if row.source_type in {"credit_note", "debit_note"}]
    originals = [
        row
        for row in records
        if row.source_type
        in {
            "supplier_invoice",
            "sales_register",
            "gstr1",
            "gstr2a",
            "gstr2b",
            "purchase_register",
        }
    ]
    notes: list[dict] = []
    discrepancies: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for note in notes_rows:
        note_key = (note.source_type, *_invoice_key(note))
        if note_key in seen:
            continue
        seen.add(note_key)
        lookup = _key_part(note.amendment_of or note.invoice_no)
        original = next(
            (
                row
                for row in originals
                if _key_part(row.supplier_gstin) == _key_part(note.supplier_gstin)
                and _key_part(row.invoice_no) == lookup
            ),
            None,
        )
        label = "credit_note" if note.source_type == "credit_note" else "debit_note"
        if original is None:
            notes.append(
                {
                    "note": _ref(note),
                    "original": None,
                    "differences": _difference(note, note),
                    "status": "missing_original",
                    "cross_period": False,
                    "duplicate_note": False,
                }
            )
            discrepancies.append(
                _discrepancy(
                    kind=f"{label}_without_original",
                    comparison=label,
                    classification="missing_record",
                    records=[note],
                    differences={
                        "taxable_value": _money(note.taxable_value),
                        "cgst": _money(note.cgst),
                        "sgst": _money(note.sgst),
                        "igst": _money(note.igst),
                        "cess": _money(note.cess),
                        "total_tax": _money(_tax_total(note)),
                    },
                    impact=_tax_total(note),
                    invoice_no=note.amendment_of or note.invoice_no,
                    supplier_gstin=note.supplier_gstin,
                    explanation=(
                        "The note names an original invoice that is not in the record set; "
                        "it is a missing record, not an admitted liability."
                    ),
                )
            )
            continue
        notes.append(
            {
                "note": _ref(note),
                "original": _ref(original),
                "differences": _difference(original, note),
                "status": "matched_original",
                "cross_period": original.tax_period != note.tax_period,
                "duplicate_note": False,
            }
        )
    return notes, discrepancies


def _amendment_history(records: list[GstRecord]) -> list[dict]:
    originals = {_invoice_key(row): row for row in records if row.source_type == "supplier_invoice"}
    histories: list[dict] = []
    grouped: dict[tuple[str, str], list[GstRecord]] = {}
    for row in records:
        if row.source_type != "supplier_amendment":
            continue
        key = (
            _key_part(row.supplier_gstin),
            _key_part(row.amendment_of or row.invoice_no),
        )
        grouped.setdefault(key, []).append(row)
    for key in sorted(grouped):
        amendments = sorted(grouped[key], key=lambda row: (row.tax_period, row.record_id))
        original = originals.get(key)
        histories.append(
            {
                "original": _ref(original) if original else None,
                "invoice_no": (
                    original.invoice_no
                    if original
                    else (amendments[0].amendment_of or amendments[0].invoice_no)
                ),
                "supplier_gstin": amendments[0].supplier_gstin,
                "amendments": [
                    {
                        "record": _ref(row),
                        "tax_period": row.tax_period,
                        "tax_total": _money(_tax_total(row)),
                        "difference_from_original": (
                            _difference(original, row) if original is not None else None
                        ),
                    }
                    for row in amendments
                ],
                "lineage_complete": original is not None,
                "amendment_count": len(amendments),
            }
        )
    return histories


def _supplier_amendments(records: list[GstRecord]) -> list[dict]:
    originals = {_invoice_key(row): row for row in records if row.source_type == "supplier_invoice"}
    found: list[dict] = []
    for amendment in (row for row in records if row.source_type == "supplier_amendment"):
        lookup_no = amendment.amendment_of or amendment.invoice_no
        key = (_key_part(amendment.supplier_gstin), _key_part(lookup_no))
        original = originals.get(key)
        if original is None:
            found.append(
                _discrepancy(
                    kind="amendment_without_original",
                    comparison="supplier_amendment",
                    classification="amendment_without_original",
                    records=[amendment],
                    differences={
                        "taxable_value": _money(amendment.taxable_value),
                        "cgst": _money(amendment.cgst),
                        "sgst": _money(amendment.sgst),
                        "igst": _money(amendment.igst),
                        "cess": _money(amendment.cess),
                        "total_tax": _money(_tax_total(amendment)),
                    },
                    impact=_tax_total(amendment),
                    invoice_no=amendment.invoice_no,
                    supplier_gstin=amendment.supplier_gstin,
                    explanation=(
                        "The amendment names an original invoice that is not in the record set."
                    ),
                )
            )
            continue
        diff = _difference(original, amendment)
        total_diff = _tax_total(original) - _tax_total(amendment)
        recipients = [
            row
            for row in records
            if row.source_type in {"purchase_register", "gstr2b", "gstr2a"}
            and _invoice_key(row) == _invoice_key(original)
        ]
        found.append(
            _discrepancy(
                kind="supplier_amendment_difference",
                comparison="supplier_amendment",
                classification="supplier_amendment_difference",
                records=[original, amendment, *recipients],
                differences=diff,
                impact=abs(total_diff),
                invoice_no=original.invoice_no,
                supplier_gstin=original.supplier_gstin,
                explanation=(
                    f"The supplier first reported {_money(_tax_total(original))} and later "
                    f"amended it to {_money(_tax_total(amendment))} in period "
                    f"{amendment.tax_period}. Entitlement is not determined by this difference."
                ),
            )
        )
    return found


def _payment_reconciliation(records: list[GstRecord]) -> tuple[list[dict], list[dict]]:
    invoices = [
        row
        for row in records
        if row.source_type in {"sales_register", "purchase_register", "supplier_invoice"}
    ]
    payments = [row for row in records if row.source_type == "payment_record"]
    payments_out: list[dict] = []
    discrepancies: list[dict] = []
    grouped: dict[tuple[str, str], list[GstRecord]] = {}
    for payment in payments:
        lookup = _key_part(payment.amendment_of or payment.invoice_no)
        key = (_key_part(payment.supplier_gstin), lookup)
        original = next(
            (
                row
                for row in invoices
                if _key_part(row.invoice_no) == lookup
                and (not payment.supplier_gstin or _invoice_key(row) == key)
            ),
            None,
        )
        if original is None:
            payments_out.append(
                {
                    "payment": _ref(payment),
                    "invoice": None,
                    "payment_amount": _money(payment.taxable_value),
                    "invoice_amount": None,
                    "paid_to_date": _money(payment.taxable_value),
                    "remaining_amount": None,
                    "status": "unlinked_payment",
                }
            )
            discrepancies.append(
                _discrepancy(
                    kind="payment_without_invoice",
                    comparison="payment_record",
                    classification="reporting_mismatch",
                    records=[payment],
                    differences={
                        "taxable_value": _money(payment.taxable_value),
                        "cgst": "0.00",
                        "sgst": "0.00",
                        "igst": "0.00",
                        "cess": "0.00",
                        "total_tax": "0.00",
                    },
                    impact=ZERO,
                    invoice_no=payment.amendment_of or payment.invoice_no,
                    supplier_gstin=payment.supplier_gstin,
                    explanation=(
                        "This payment record does not match an invoice in the record set. "
                        "It is a missing evidence item, not a tax liability."
                    ),
                )
            )
            continue
        grouped.setdefault(_invoice_key(original), []).append(payment)
    for key, rows in sorted(grouped.items()):
        original = next(row for row in invoices if _invoice_key(row) == key)
        paid = sum((row.taxable_value for row in rows), ZERO)
        invoice_amount = original.taxable_value
        remaining = invoice_amount - paid
        if paid == ZERO:
            status = "unpaid"
        elif paid < invoice_amount:
            status = "partially_paid"
        elif paid == invoice_amount:
            status = "fully_paid"
        else:
            status = "over_paid"
        payments_out.append(
            {
                "payment": _ref(rows[0]),
                "payment_record_ids": [row.record_id for row in rows],
                "invoice": _ref(original),
                "payment_amount": _money(paid),
                "invoice_amount": _money(invoice_amount),
                "paid_to_date": _money(paid),
                "remaining_amount": _money(max(remaining, ZERO)),
                "status": status,
            }
        )
    return payments_out, discrepancies


def _itc_reversals(records: list[GstRecord]) -> tuple[list[dict], list[dict]]:
    reversals = [
        row
        for row in records
        if row.source_type == "electronic_ledger" and row.reversal_of is not None
    ]
    claimed_rows = [
        row
        for row in records
        if row.source_type in {"purchase_register", "supplier_invoice", "gstr2b"}
    ]
    output: list[dict] = []
    discrepancies: list[dict] = []
    grouped: dict[tuple[str, str], list[GstRecord]] = {}
    for row in reversals:
        lookup = _key_part(row.reversal_of or row.invoice_no)
        original = next(
            (
                candidate
                for candidate in claimed_rows
                if _key_part(candidate.invoice_no) == lookup
                and _key_part(candidate.supplier_gstin) == _key_part(row.supplier_gstin)
            ),
            None,
        )
        if original is None:
            output.append(
                {
                    "reversal": _ref(row),
                    "invoice": None,
                    "gross_itc": None,
                    "partial_reversal": _money(_tax_total(row)),
                    "net_itc": None,
                    "status": "unlinked_reversal",
                }
            )
            discrepancies.append(
                _discrepancy(
                    kind="itc_reversal_without_invoice",
                    comparison="electronic_ledger",
                    classification="missing_record",
                    records=[row],
                    differences={
                        "taxable_value": _money(row.taxable_value),
                        "cgst": _money(row.cgst),
                        "sgst": _money(row.sgst),
                        "igst": _money(row.igst),
                        "cess": _money(row.cess),
                        "total_tax": _money(_tax_total(row)),
                    },
                    impact=ZERO,
                    invoice_no=row.reversal_of or row.invoice_no,
                    supplier_gstin=row.supplier_gstin,
                    explanation=(
                        "The reversal names an invoice that is not in the purchase records."
                    ),
                )
            )
            continue
        grouped.setdefault(_invoice_key(original), []).append(row)
    for key, rows in sorted(grouped.items()):
        original = next(row for row in claimed_rows if _invoice_key(row) == key)
        gross = _tax_total(original)
        reversed_total = sum((_tax_total(row) for row in rows), ZERO)
        if reversed_total < gross:
            status = "partial_reversal"
        elif reversed_total == gross:
            status = "full_reversal"
        else:
            status = "excess_reversal"
        net = gross - reversed_total
        output.append(
            {
                "reversal": _ref(rows[0]),
                "reversal_record_ids": [row.record_id for row in rows],
                "invoice": _ref(original),
                "gross_itc": _money(gross),
                "partial_reversal": _money(reversed_total),
                "net_itc": _money(net if net >= ZERO else ZERO),
                "excess_reversal": _money(max(-net, ZERO)),
                "status": status,
            }
        )
        if reversed_total > gross:
            discrepancies.append(
                _discrepancy(
                    kind="itc_reversal_excess",
                    comparison="electronic_ledger",
                    classification="reporting_mismatch",
                    records=[original, *rows],
                    differences={
                        "taxable_value": "0.00",
                        "cgst": "0.00",
                        "sgst": "0.00",
                        "igst": "0.00",
                        "cess": "0.00",
                        "total_tax": _money(net),
                    },
                    impact=ZERO,
                    invoice_no=original.invoice_no,
                    supplier_gstin=original.supplier_gstin,
                    explanation=(
                        "Reversals recorded exceed the ITC on the matched purchase record. "
                        "This is a reporting mismatch; entitlement is not decided here."
                    ),
                )
            )
    return output, discrepancies


def _period_totals(
    records: list[GstRecord], source_type: str, key_name: str
) -> dict[str, dict[str, Decimal]]:
    totals: dict[str, dict[str, Decimal]] = {}
    for row in records:
        if row.source_type != source_type:
            continue
        bucket_key = row.tax_period if key_name == "tax_period" else _financial_year(row.tax_period)
        bucket = totals.setdefault(
            bucket_key, {"cgst": ZERO, "sgst": ZERO, "igst": ZERO, "cess": ZERO}
        )
        bucket["cgst"] += row.cgst
        bucket["sgst"] += row.sgst
        bucket["igst"] += row.igst
        bucket["cess"] += row.cess
    return totals


def _compare_totals(
    records: list[GstRecord],
    source_a: str,
    source_b: str,
    key_name: str,
    kind: str,
) -> list[dict]:
    totals_a = _period_totals(records, source_a, key_name)
    totals_b = _period_totals(records, source_b, key_name)
    if not totals_a or not totals_b:
        return []
    comparison = f"{source_a}__{source_b}"
    found: list[dict] = []
    common = sorted(set(totals_a) & set(totals_b))
    for bucket in common:
        a = totals_a[bucket]
        b = totals_b[bucket]
        diff = {head: _money(a[head] - b[head]) for head in ("cgst", "sgst", "igst", "cess")}
        total_a = sum(a.values(), ZERO)
        total_b = sum(b.values(), ZERO)
        total_diff = total_a - total_b
        if all(value == "0.00" for value in diff.values()):
            continue
        period_rows = [
            row
            for row in records
            if row.source_type in {source_a, source_b}
            and (row.tax_period if key_name == "tax_period" else _financial_year(row.tax_period))
            == bucket
        ]
        differences = {
            "taxable_value": "0.00",
            **diff,
            "total_tax": _money(total_diff),
        }
        if total_diff == ZERO:
            found.append(
                _discrepancy(
                    kind=kind,
                    comparison=comparison,
                    classification="clerical_reporting_error",
                    records=period_rows,
                    differences=differences,
                    impact=ZERO,
                    clerical=True,
                    explanation=(
                        f"{source_a} and {source_b} agree on total tax for {bucket} but "
                        "report it under different tax heads. This is a clerical candidate."
                    ),
                )
            )
        else:
            found.append(
                _discrepancy(
                    kind=kind,
                    comparison=comparison,
                    classification="unallocated_return_difference",
                    records=period_rows,
                    differences=differences,
                    impact=abs(total_diff),
                    explanation=(
                        f"{source_a} and {source_b} disagree on total tax for {bucket}. "
                        "This is an unallocated return-level difference; it is not added "
                        "to transaction exposure without matching underlying transactions."
                    ),
                )
            )
    return found


def _coverage(records: list[GstRecord]) -> dict:
    sources = sorted({row.source_type for row in records})
    present = set(sources)
    gaps: list[str] = []
    expectations = [
        ("sales_register", "gstr1", "sales register and GSTR-1"),
        ("purchase_register", "gstr2b", "purchase register and GSTR-2B"),
        ("purchase_register", "gstr2a", "purchase register and GSTR-2A"),
        ("gstr2a", "gstr2b", "GSTR-2A and GSTR-2B"),
        ("gstr1", "gstr3b", "GSTR-1 and GSTR-3B"),
        ("gstr1", "gstr9", "GSTR-1 and GSTR-9"),
    ]
    available: list[str] = []
    unavailable: list[str] = []
    for left, right, label in expectations:
        if {left, right} <= present:
            available.append(label)
        else:
            unavailable.append(label)
            missing = [row for row in (left, right) if row not in present]
            gaps.append(f"{label} comparison unavailable: no {', '.join(missing)} records.")
    missing_reference = [
        row.record_id
        for row in records
        if row.source_type not in {"gstr3b", "gstr9"} and not row.source_reference.strip()
    ]
    if missing_reference:
        gaps.append(
            f"{len(missing_reference)} record(s) have no source_reference for "
            "evidence traceability."
        )
    return {
        "sources_present": sources,
        "comparisons_available": available,
        "comparisons_unavailable": unavailable,
        "missing_source_references": missing_reference,
        "gaps": gaps,
        "complete": not gaps,
    }


def _aggregate_discrepancies(discrepancies: list[dict], records: list[GstRecord]) -> dict:
    by_id = {row.record_id: row for row in records}
    for entry in discrepancies:
        involved = ZERO
        for ref in entry["records"]:
            involved += _tax_total(by_id[ref["record_id"]])
        entry["involved_tax_total"] = _money(involved)
    overlap_map: dict[str, list[str]] = {}
    for entry in discrepancies:
        overlap_map.setdefault(entry["exposure_key"], []).append(entry["discrepancy_id"])
    for entry in discrepancies:
        entry["overlaps_with"] = sorted(
            item for item in overlap_map[entry["exposure_key"]] if item != entry["discrepancy_id"]
        )

    def grouped_max(entries: list[dict], amount_field: str) -> Decimal:
        groups: dict[str, Decimal] = {}
        for entry in entries:
            value = Decimal(entry[amount_field])
            key = entry["exposure_key"]
            groups[key] = max(groups.get(key, ZERO), value)
        return sum(groups.values(), ZERO)

    clerical_entries = [entry for entry in discrepancies if entry["clerical_candidate"]]
    timing_entries = [entry for entry in discrepancies if entry["timing_only"]]
    duplicate_entries = [entry for entry in discrepancies if entry["duplicate"]]
    confirmed_duplicates = [
        entry for entry in duplicate_entries if entry["duplicate_confidence"] == "confirmed"
    ]
    suspected_duplicates = [
        entry for entry in duplicate_entries if entry["duplicate_confidence"] == "suspected"
    ]
    exposure_entries = [
        entry
        for entry in discrepancies
        if not entry["duplicate"]
        and not entry["clerical_candidate"]
        and not entry["timing_only"]
        and Decimal(entry["potential_revenue_impact"]) > ZERO
    ]
    transaction_entries = [
        entry
        for entry in exposure_entries
        if entry["aggregation_basis"] in {"transaction", "candidate_match"}
    ]
    return_entries = [
        entry for entry in exposure_entries if entry["aggregation_basis"] == "return_total"
    ]
    duplicate_total = sum(
        (Decimal(entry["differences"]["total_tax"]) for entry in confirmed_duplicates), ZERO
    )
    suspected_duplicate_total = sum(
        (Decimal(entry["differences"]["total_tax"]) for entry in suspected_duplicates), ZERO
    )
    candidate_entries = [
        entry
        for entry in discrepancies
        if entry["aggregation_basis"] == "candidate_match"
        and (not entry["duplicate"] or entry["kind"] == "gstin_candidate_match")
        and not entry["clerical_candidate"]
        and not entry["timing_only"]
    ]
    candidate_exposure_entries = [
        entry for entry in candidate_entries if Decimal(entry["potential_revenue_impact"]) > ZERO
    ]
    candidate_groups = {entry["exposure_key"] for entry in candidate_entries}
    candidate_total = grouped_max(candidate_exposure_entries, "potential_revenue_impact")
    transaction_total = grouped_max(transaction_entries, "potential_revenue_impact")
    # Return-total differences can overlap across monthly and annual comparisons.
    # Count the largest return-level difference per financial year only; never add
    # GSTR-3B and GSTR-9 views as independent liabilities.
    return_by_fy: dict[str, Decimal] = {}
    for entry in return_entries:
        years = sorted({_financial_year(period) for period in entry["tax_periods"]})
        key = ",".join(years)
        value = Decimal(entry["potential_revenue_impact"])
        return_by_fy[key] = max(return_by_fy.get(key, ZERO), value)
    return_total = sum(return_by_fy.values(), ZERO)
    clerical_total = grouped_max(clerical_entries, "involved_tax_total")
    timing_total = grouped_max(timing_entries, "involved_tax_total")
    all_entry_impact = sum(
        (Decimal(entry["potential_revenue_impact"]) for entry in exposure_entries), ZERO
    )
    transaction_groups = {entry["exposure_key"] for entry in transaction_entries}
    return_groups = set(return_by_fy)
    return {
        "gross_potential_revenue_impact": _money(transaction_total),
        "unexplained_difference_total": _money(transaction_total),
        "unexplained_count": len(transaction_groups | return_groups),
        "unallocated_return_difference_total": _money(return_total),
        "unallocated_return_group_count": len(return_groups),
        "overlap_adjusted_total": _money(all_entry_impact - transaction_total - return_total),
        "clerical_candidate_total": _money(clerical_total),
        "clerical_candidate_count": len({entry["exposure_key"] for entry in clerical_entries}),
        "timing_difference_total": _money(timing_total),
        "timing_difference_count": len({entry["exposure_key"] for entry in timing_entries}),
        "duplicate_record_total": _money(duplicate_total),
        "duplicate_record_count": len({entry["exposure_key"] for entry in confirmed_duplicates}),
        "suspected_duplicate_total": _money(suspected_duplicate_total),
        "suspected_duplicate_count": len({entry["exposure_key"] for entry in suspected_duplicates}),
        "gstin_candidate_match_total": _money(candidate_total),
        "gstin_candidate_match_count": len(candidate_groups),
        "transaction_exposure_group_count": len(transaction_groups),
        "reporting_mismatch_count": len(
            [entry for entry in discrepancies if entry["classification"] == "reporting_mismatch"]
        ),
        "liability_admitted": False,
        "legal_entitlement_determined": False,
    }


def _analyze_demand(demand: DemandInput, discrepancies: list[dict], summary: dict) -> dict:
    demand_total = demand.amount.quantize(MONEY)
    reconciled_total = Decimal(summary["gross_potential_revenue_impact"])
    if not demand.lines:
        return {
            "reference": demand.reference,
            "demand_total": _money(demand_total),
            "demand_line_count": 0,
            "duplicate_allegation_amount": "0.00",
            "duplicate_lines": [],
            "matched_to_reconciled_difference": _money(min(demand_total, reconciled_total)),
            "unmatched_demand_amount": _money(max(demand_total - reconciled_total, ZERO)),
            "unmatched_lines": [],
            "reconciled_difference_total": _money(reconciled_total),
            "unallocated_return_difference_total": summary["unallocated_return_difference_total"],
            "demand_minus_reconciled": _money(demand_total - reconciled_total),
            "demand_correctness_determined": False,
            "notice": (
                "No demand lines were supplied. The demand is compared only with the total "
                "reconciled transaction exposure; it is not treated as correct or as admitted."
            ),
        }

    by_key: dict[tuple[str, str], list[DemandLine]] = {}
    for line in demand.lines:
        if line.invoice_no.strip():
            # Same invoice reference is one allegation even if the GSTIN differs.
            key = ("invoice", _key_part(line.invoice_no))
        else:
            key = ("line", _key_part(line.line_id))
        by_key.setdefault(key, []).append(line)

    exposure_by_invoice: dict[str, Decimal] = {}
    for entry in discrepancies:
        if entry["aggregation_basis"] != "transaction":
            continue
        invoice = _key_part(entry["invoice_no"])
        if not invoice:
            continue
        impact = Decimal(entry["potential_revenue_impact"])
        exposure_by_invoice[invoice] = max(exposure_by_invoice.get(invoice, ZERO), impact)

    duplicate_amount = ZERO
    duplicate_lines: list[dict] = []
    matched_amount = ZERO
    unmatched_amount = ZERO
    unmatched_lines: list[dict] = []
    kept_line_total = ZERO
    for lines in by_key.values():
        kept = lines[0]
        repeated = lines[1:]
        if repeated:
            repeated_total = sum((line.amount for line in repeated), ZERO)
            duplicate_amount += repeated_total
            duplicate_lines.append(
                {
                    "kept_line_id": kept.line_id,
                    "duplicate_line_ids": [line.line_id for line in repeated],
                    "invoice_no": kept.invoice_no,
                    "amount": _money(repeated_total),
                    "different_gstin": any(
                        _key_part(line.supplier_gstin) != _key_part(kept.supplier_gstin)
                        for line in repeated
                    ),
                }
            )
        kept_line_total += kept.amount
        invoice = _key_part(kept.invoice_no)
        available = exposure_by_invoice.get(invoice, ZERO)
        applied = min(kept.amount, available)
        matched_amount += applied
        exposure_by_invoice[invoice] = available - applied
        if kept.amount > applied:
            remainder = kept.amount - applied
            unmatched_amount += remainder
            unmatched_lines.append(
                {
                    "line_id": kept.line_id,
                    "invoice_no": kept.invoice_no,
                    "amount": _money(remainder),
                    "description": kept.description,
                }
            )

    return {
        "reference": demand.reference,
        "demand_total": _money(demand_total),
        "demand_line_count": len(demand.lines),
        "duplicate_allegation_amount": _money(duplicate_amount),
        "duplicate_lines": duplicate_lines,
        "kept_line_total": _money(kept_line_total),
        "matched_to_reconciled_difference": _money(matched_amount),
        "unmatched_demand_amount": _money(unmatched_amount),
        "unmatched_lines": unmatched_lines,
        "reconciled_difference_total": _money(reconciled_total),
        "unallocated_return_difference_total": summary["unallocated_return_difference_total"],
        "demand_minus_reconciled": _money(demand_total - reconciled_total),
        "demand_correctness_determined": False,
        "notice": (
            "The demand is split into duplicated allegations, amounts matched to a "
            "reconciled transaction exposure and unmatched amounts. Repeated lines on the "
            "same invoice are counted once. Nothing here confirms that the demand is "
            "correct or that any amount is admitted."
        ),
    }


def reconcile_gst(
    records: list[GstRecord],
    demand: DemandInput | None = None,
    tax_period: str | None = None,
) -> dict:
    """Reconcile normalized GST records and return referenced discrepancies."""
    if not records:
        raise ValueError("At least one record is needed for reconciliation")
    identifiers = [row.record_id for row in records]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Every record needs a distinct record_id")

    discrepancies: list[dict] = []
    discrepancies.extend(_duplicates(records))
    discrepancies.extend(_supplier_amendments(records))
    notes, note_discrepancies = _note_reconciliation(records)
    discrepancies.extend(note_discrepancies)
    discrepancies.extend(_rounding_differences(records))
    payments, payment_discrepancies = _payment_reconciliation(records)
    discrepancies.extend(payment_discrepancies)
    itc_reversals, reversal_discrepancies = _itc_reversals(records)
    discrepancies.extend(reversal_discrepancies)
    discrepancies.extend(_compare_pair(records, "sales_register", "gstr1"))
    discrepancies.extend(_compare_pair(records, "purchase_register", "gstr2b"))
    discrepancies.extend(_compare_pair(records, "purchase_register", "gstr2a"))
    discrepancies.extend(_compare_pair(records, "gstr2a", "gstr2b"))
    discrepancies.extend(
        _compare_totals(records, "gstr1", "gstr3b", "tax_period", "period_return_difference")
    )
    discrepancies.extend(
        _compare_totals(records, "gstr1", "gstr9", "financial_year", "annual_return_difference")
    )

    aggregated = _aggregate_discrepancies(discrepancies, records)
    summary = {
        "record_count": len(records),
        "discrepancy_count": len(discrepancies),
        **aggregated,
        "notice": NOTICE,
        "aggregation_rules": list(AGGREGATION_RULES),
    }
    result = {
        "tax_period": tax_period,
        "records": [
            {
                **_ref(row),
                "supplier_gstin": row.supplier_gstin,
                "recipient_gstin": row.recipient_gstin,
                "document_status": row.document_status,
                "reversal_of": row.reversal_of,
                "taxable_value": _money(row.taxable_value),
                **_heads(row),
            }
            for row in records
        ],
        "discrepancies": discrepancies,
        "notes": notes,
        "amendments": _amendment_history(records),
        "payments": payments,
        "itc_reversals": itc_reversals,
        "coverage": _coverage(records),
        "summary": summary,
    }
    if demand is not None:
        result["demand"] = _analyze_demand(demand, discrepancies, summary)
    return result
