"""Deterministic GST financial reconciliation.

This module compares normalized GST records (returns, books, invoices,
amendments and ledgers) with exact Decimal arithmetic. It never uses a model
to compute money and never decides liability, ITC entitlement or the
correctness of a departmental demand. Every discrepancy names the original
records it came from, and every result is a candidate for professional
review.
"""

from __future__ import annotations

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
    "Every line refers to its original record; an advocate must review it."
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


def _discrepancy(
    *,
    kind: str,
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
) -> dict:
    return {
        "kind": kind,
        "classification": classification,
        "invoice_no": invoice_no,
        "supplier_gstin": supplier_gstin,
        "tax_periods": sorted({row.tax_period for row in records}),
        "records": [_ref(row) for row in records],
        "differences": differences,
        "potential_revenue_impact": _money(impact),
        "clerical_candidate": clerical,
        "timing_only": timing,
        "duplicate": duplicate,
        "requires_professional_review": True,
        "explanation": explanation,
    }


def _duplicates(records: list[GstRecord]) -> list[dict]:
    groups: dict[tuple[str, str, str], list[GstRecord]] = {}
    for record in records:
        if record.source_type in {"gstr3b", "gstr9"}:
            continue
        groups.setdefault((record.source_type, *_invoice_key(record)), []).append(record)
    found: list[dict] = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        excess = sum((_tax_total(row) for row in rows[1:]), ZERO)
        first = rows[0]
        found.append(
            _discrepancy(
                kind="duplicate_record",
                classification="duplicate_record",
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
                    f"{len(rows)} records share one invoice in {first.source_type}; "
                    "the repeated rows may double count the same transaction."
                ),
            )
        )
    return found


def _compare_pair(records: list[GstRecord], source_a: str, source_b: str) -> list[dict]:
    rows_a = [row for row in records if row.source_type == source_a]
    rows_b = [row for row in records if row.source_type == source_b]
    if not rows_a and not rows_b:
        return []
    by_key_a: dict[tuple[str, str], GstRecord] = {}
    for row in rows_a:
        by_key_a.setdefault(_invoice_key(row), row)
    by_key_b: dict[tuple[str, str], GstRecord] = {}
    for row in rows_b:
        by_key_b.setdefault(_invoice_key(row), row)
    found: list[dict] = []
    for key in sorted(set(by_key_a) | set(by_key_b)):
        a = by_key_a.get(key)
        b = by_key_b.get(key)
        if a is not None and b is not None:
            diff = _difference(a, b)
            total_diff = _tax_total(a) - _tax_total(b)
            taxable_diff = a.taxable_value - b.taxable_value
            if total_diff == ZERO and taxable_diff == ZERO:
                if a.cgst != b.cgst or a.sgst != b.sgst or a.igst != b.igst or a.cess != b.cess:
                    found.append(
                        _discrepancy(
                            kind="tax_head_misallocation",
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
                continue
            if total_diff == ZERO and taxable_diff == ZERO:
                continue
            found.append(
                _discrepancy(
                    kind="amount_difference",
                    classification="amount_difference",
                    records=[a, b],
                    differences=diff,
                    impact=abs(total_diff) if total_diff != ZERO else abs(taxable_diff),
                    invoice_no=a.invoice_no,
                    supplier_gstin=a.supplier_gstin,
                    explanation=(
                        f"{source_a} and {source_b} differ for this invoice. "
                        "The difference is unexplained until reviewed."
                    ),
                )
            )
            continue
        present = a if a is not None else b
        other = source_b if a is not None else source_a
        found.append(
            _discrepancy(
                kind="missing_record",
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
                explanation=(
                    f"This invoice is recorded in {present.source_type} and absent from {other}."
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
        in {"supplier_invoice", "sales_register", "gstr1", "gstr2a", "gstr2b", "purchase_register"}
    ]
    notes: list[dict] = []
    discrepancies: list[dict] = []
    for note in notes_rows:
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
                }
            )
            discrepancies.append(
                _discrepancy(
                    kind=f"{label}_without_original",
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
            }
        )
    return notes, discrepancies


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
                    classification="amount_difference",
                    records=period_rows,
                    differences=differences,
                    impact=abs(total_diff),
                    explanation=(
                        f"{source_a} and {source_b} disagree on total tax for {bucket}. "
                        "The difference is unexplained until reviewed."
                    ),
                )
            )
    return found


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
            "demand_minus_reconciled": _money(demand_total - reconciled_total),
            "demand_correctness_determined": False,
            "notice": (
                "No demand lines were supplied. The demand is compared only with the total "
                "reconciled difference; it is not treated as correct or as admitted."
            ),
        }

    by_key: dict[tuple[str, str], list[DemandLine]] = {}
    for line in demand.lines:
        key = (_key_part(line.supplier_gstin), _key_part(line.invoice_no))
        if not line.invoice_no:
            key = ("", _key_part(line.line_id))
        by_key.setdefault(key, []).append(line)

    impact_by_invoice: dict[str, Decimal] = {}
    for entry in discrepancies:
        invoice = _key_part(entry["invoice_no"])
        if not invoice:
            continue
        impact_by_invoice[invoice] = impact_by_invoice.get(invoice, ZERO) + Decimal(
            entry["potential_revenue_impact"]
        )

    duplicate_amount = ZERO
    duplicate_lines: list[dict] = []
    matched_amount = ZERO
    unmatched_amount = ZERO
    unmatched_lines: list[dict] = []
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
                }
            )
        invoice = _key_part(kept.invoice_no)
        available = impact_by_invoice.get(invoice, ZERO)
        applied = min(kept.amount, available)
        matched_amount += applied
        impact_by_invoice[invoice] = available - applied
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
        "matched_to_reconciled_difference": _money(matched_amount),
        "unmatched_demand_amount": _money(unmatched_amount),
        "unmatched_lines": unmatched_lines,
        "reconciled_difference_total": _money(reconciled_total),
        "demand_minus_reconciled": _money(demand_total - reconciled_total),
        "demand_correctness_determined": False,
        "notice": (
            "The demand is split into duplicated allegations, amounts matched to a "
            "reconciled difference and unmatched amounts. Nothing here confirms that the "
            "demand is correct or that any amount is admitted."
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
    sources = {row.source_type for row in records}
    discrepancies.extend(_compare_pair(records, "sales_register", "gstr1"))
    discrepancies.extend(_compare_pair(records, "purchase_register", "gstr2b"))
    if {"purchase_register", "gstr2a"} <= sources:
        discrepancies.extend(_compare_pair(records, "purchase_register", "gstr2a"))
    if {"gstr2a", "gstr2b"} <= sources:
        discrepancies.extend(_compare_pair(records, "gstr2a", "gstr2b"))
    discrepancies.extend(
        _compare_totals(records, "gstr1", "gstr3b", "tax_period", "period_return_difference")
    )
    discrepancies.extend(
        _compare_totals(records, "gstr1", "gstr9", "financial_year", "annual_return_difference")
    )

    impact_total = ZERO
    clerical_total = ZERO
    timing_total = ZERO
    duplicate_total = ZERO
    unexplained_count = 0
    by_id = {row.record_id: row for row in records}
    for entry in discrepancies:
        involved = ZERO
        for ref in entry["records"]:
            involved += _tax_total(by_id[ref["record_id"]])
        if entry["duplicate"]:
            duplicate_total += Decimal(entry["differences"]["total_tax"])
            continue
        if entry["clerical_candidate"]:
            clerical_total += involved
            continue
        if entry["timing_only"]:
            timing_total += involved
            continue
        impact = Decimal(entry["potential_revenue_impact"])
        impact_total += impact
        unexplained_count += 1

    summary = {
        "record_count": len(records),
        "discrepancy_count": len(discrepancies),
        "gross_potential_revenue_impact": _money(impact_total),
        "unexplained_difference_total": _money(impact_total),
        "unexplained_count": unexplained_count,
        "clerical_candidate_total": _money(clerical_total),
        "timing_difference_total": _money(timing_total),
        "duplicate_record_total": _money(duplicate_total),
        "liability_admitted": False,
        "legal_entitlement_determined": False,
        "notice": NOTICE,
    }
    result = {
        "tax_period": tax_period,
        "records": [
            {
                **_ref(row),
                "supplier_gstin": row.supplier_gstin,
                "recipient_gstin": row.recipient_gstin,
                "taxable_value": _money(row.taxable_value),
                **_heads(row),
            }
            for row in records
        ],
        "discrepancies": discrepancies,
        "notes": notes,
        "summary": summary,
    }
    if demand is not None:
        result["demand"] = _analyze_demand(demand, discrepancies, summary)
    return result
