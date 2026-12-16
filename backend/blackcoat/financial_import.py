"""Governed deterministic import of financial documents.

CSV and XLSX records are parsed with explicit column mapping. Every normalized
value keeps its source file hash, sheet/row and original cell text. Invalid
rows are rejected with reasons; duplicates are reported and never imported
silently. PDF and return adapters that need OCR are declared as unverified
and require professional review before any value is used.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal
from xml.etree import ElementTree
from zipfile import ZipFile

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
MAX_XLSX_MEMBERS = 64
MAX_XLSX_MEMBER_BYTES = 8 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_XLSX_COLUMNS = 200
MAX_SHARED_STRINGS = 100_000
MONEY = Decimal("0.01")


@dataclass(frozen=True)
class Adapter:
    key: str
    label: str
    target: Literal["bank_transaction", "gst_record", "manual"]
    required: tuple[str, ...]
    optional: tuple[str, ...]
    supported: bool = True
    requires_review: bool = False
    note: str = ""


ADAPTERS: dict[str, Adapter] = {
    "bank_statement_csv": Adapter(
        "bank_statement_csv",
        "Bank statement (CSV)",
        "bank_transaction",
        ("transaction_date", "narration", "debit", "credit", "account_identity"),
        ("transaction_id", "value_date", "counterparty", "transaction_reference"),
    ),
    "bank_statement_xlsx": Adapter(
        "bank_statement_xlsx",
        "Bank statement (Excel .xlsx)",
        "bank_transaction",
        ("transaction_date", "narration", "debit", "credit", "account_identity"),
        ("transaction_id", "value_date", "counterparty", "transaction_reference"),
    ),
    "gstr1": Adapter(
        "gstr1",
        "GSTR-1 export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        (
            "supplier_gstin",
            "document_date",
            "cgst",
            "sgst",
            "igst",
            "cess",
            "rate",
            "source_reference",
        ),
    ),
    "gstr3b": Adapter(
        "gstr3b",
        "GSTR-3B export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
    ),
    "gstr9": Adapter(
        "gstr9",
        "GSTR-9 export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
    ),
    "gstr2a": Adapter(
        "gstr2a",
        "GSTR-2A export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
    ),
    "gstr2b": Adapter(
        "gstr2b",
        "GSTR-2B export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
    ),
    "ais": Adapter(
        "ais",
        "AIS export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
        requires_review=True,
        note="AIS values are informational; verify against the portal and underlying return.",
    ),
    "tis": Adapter(
        "tis",
        "TIS export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
        requires_review=True,
    ),
    "form26as": Adapter(
        "form26as",
        "Form 26AS export",
        "gst_record",
        ("tax_period", "invoice_no", "taxable_value"),
        ("supplier_gstin", "document_date", "cgst", "sgst", "igst", "cess", "source_reference"),
        requires_review=True,
    ),
    "bank_statement_pdf": Adapter(
        "bank_statement_pdf",
        "Bank statement PDF (OCR path)",
        "manual",
        (),
        (),
        supported=False,
        requires_review=True,
        note=(
            "Upload the PDF as a document; OCR-derived amounts remain unverified until a "
            "professional compares each row with the PDF page."
        ),
    ),
}

MEDIA_BY_SUFFIX = {
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _parse_date(value: str, date_format: str) -> str:
    if not value:
        raise ValueError("date is missing")
    fmt = date_format.strip()
    if not fmt:
        raise ValueError("date_format is required for the mapping")
    try:
        return datetime.strptime(value, fmt).date().isoformat()
    except ValueError as exc:
        raise ValueError(f"date does not match {fmt}") from exc


def _parse_amount(value: str, field: str) -> str:
    raw = value.replace(",", "").replace("₹", "").strip()
    if raw in {"", "-"}:
        return "0.00"
    try:
        amount = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{field} is not a decimal number") from exc
    if amount < 0:
        raise ValueError(f"{field} cannot be negative")
    quantum = amount.quantize(MONEY, rounding=ROUND_HALF_UP)
    if quantum != amount:
        raise ValueError(f"{field} must have at most two decimal places")
    return str(quantum)


def _read_csv(data: bytes) -> list[list[str]]:
    text = data.decode("utf-8-sig", errors="strict")
    rows: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text), strict=True):
            rows.append(list(row))
            if len(rows) > MAX_IMPORT_ROWS + 1:
                raise ValueError("Import file exceeds the 5,000 row limit")
    except csv.Error as exc:
        raise ValueError("CSV file could not be parsed; check the quoting and field size") from exc
    return rows


def _xlsx_cell_value(cell: ElementTree.Element, shared: list[str]) -> str:
    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    cell_type = cell.get("t", "")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(f"{namespace}t"))
    value_node = cell.find(f"{namespace}v")
    if value_node is None or value_node.text is None:
        return ""
    if cell_type == "s":
        try:
            index = int(value_node.text)
        except ValueError as exc:
            raise ValueError("Excel shared string reference is invalid") from exc
        if index < 0 or index >= len(shared):
            raise ValueError("Excel shared string reference is out of range")
        return shared[index]
    return value_node.text


def _read_xlsx(data: bytes) -> list[list[str]]:
    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_XLSX_MEMBERS:
                raise ValueError("Excel workbook contains too many archive members")
            total_size = 0
            names: set[str] = set()
            for info in infos:
                if info.flag_bits & 0x1:
                    raise ValueError("Encrypted Excel workbooks are not supported")
                if info.file_size > MAX_XLSX_MEMBER_BYTES:
                    raise ValueError("Excel workbook member exceeds the decompression limit")
                total_size += info.file_size
                if total_size > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise ValueError("Excel workbook exceeds the total decompression limit")
                names.add(info.filename)
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                # noqa: S314 - archive sizes are capped above before parsing in memory.
                root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))  # noqa: S314
                items = root.findall(f"{namespace}si")
                if len(items) > MAX_SHARED_STRINGS:
                    raise ValueError("Excel shared string table is too large")
                for item in items:
                    shared.append("".join(node.text or "" for node in item.iter(f"{namespace}t")))
            sheet_name = "xl/worksheets/sheet1.xml"
            if sheet_name not in names:
                raise ValueError("Workbook has no first worksheet")
            root = ElementTree.fromstring(archive.read(sheet_name))  # noqa: S314
    except (ValueError, KeyError):
        raise
    except Exception as exc:
        raise ValueError("Excel workbook could not be read") from exc
    rows: list[list[str]] = []
    for row in root.iter(f"{namespace}row"):
        if len(rows) > MAX_IMPORT_ROWS:
            raise ValueError("Import file exceeds the 5,000 row limit")
        cells = row.findall(f"{namespace}c")
        if len(cells) > MAX_XLSX_COLUMNS:
            raise ValueError("Excel worksheet row has too many columns")
        values: list[str] = []
        for cell in cells:
            reference = cell.get("r", "")
            letters = "".join(ch for ch in reference if ch.isalpha())
            column_index = 0
            for letter in letters:
                column_index = column_index * 26 + (ord(letter.upper()) - 64)
            if column_index > MAX_XLSX_COLUMNS:
                raise ValueError("Excel worksheet column is above the supported limit")
            while len(values) < max(column_index - 1, 0):
                values.append("")
            values.append(_xlsx_cell_value(cell, shared))
        rows.append(values)
    if len(rows) > MAX_IMPORT_ROWS + 1:
        raise ValueError("Import file exceeds the 5,000 row limit")
    return rows


def _parse_rows(data: bytes, filename: str) -> list[list[str]]:
    suffix = Path(filename or "").suffix.casefold()
    if suffix == ".csv":
        return _read_csv(data)
    if suffix == ".xlsx":
        return _read_xlsx(data)
    raise ValueError("Only .csv and .xlsx files are supported by deterministic import")


def _validate_mapping(adapter: Adapter, mapping: dict[str, str], headers: list[str]) -> list[str]:
    issues: list[str] = []
    if not mapping:
        issues.append("column_mapping is required; no column is guessed silently")
        return issues
    allowed = set(adapter.required) | set(adapter.optional)
    for canonical, column in mapping.items():
        if canonical not in allowed:
            issues.append(f"unknown mapping field {canonical}")
        if _text(column) == "":
            issues.append(f"no source column mapped for {canonical}")
        elif column not in headers:
            issues.append(f"mapped column {column!r} is not in the file header")
    for field in adapter.required:
        if field not in mapping:
            issues.append(f"required field {field} is not mapped")
    if "debit" in adapter.required and "credit" in adapter.required:
        pass
    return issues


def _normalize_bank_row(
    row: dict[str, str], mapping: dict[str, str], date_format: str
) -> dict[str, str]:
    def pick(field: str) -> str:
        column = mapping.get(field)
        return _text(row.get(column, "")) if column else ""

    debit = _parse_amount(pick("debit"), "debit")
    credit = _parse_amount(pick("credit"), "credit")
    if Decimal(debit) == 0 and Decimal(credit) == 0:
        raise ValueError("a row needs a debit or a credit")
    if Decimal(debit) > 0 and Decimal(credit) > 0:
        raise ValueError("a row cannot have both a debit and a credit")
    normalized = {
        "transaction_id": pick("transaction_id"),
        "transaction_date": _parse_date(pick("transaction_date"), date_format),
        "value_date": _parse_date(pick("value_date"), date_format) if pick("value_date") else "",
        "narration": pick("narration"),
        "account_identity": pick("account_identity"),
        "counterparty": pick("counterparty"),
        "transaction_reference": pick("transaction_reference"),
        "debit": debit,
        "credit": credit,
    }
    if not normalized["account_identity"]:
        raise ValueError("account_identity is required")
    if not normalized["narration"]:
        raise ValueError("narration is missing; original narration is never invented")
    return {key: value for key, value in normalized.items() if value != ""}


def _normalize_gst_row(
    row: dict[str, str],
    mapping: dict[str, str],
    adapter: Adapter,
    date_format: str,
    tax_period: str,
) -> dict[str, str]:
    def pick(field: str) -> str:
        column = mapping.get(field)
        return _text(row.get(column, "")) if column else ""

    period = pick("tax_period") or tax_period
    if not period:
        raise ValueError("tax_period is required (YYYY-MM)")
    try:
        datetime.strptime(period, "%Y-%m")
    except ValueError as exc:
        raise ValueError("tax_period must be YYYY-MM") from exc
    invoice_no = pick("invoice_no")
    if not invoice_no:
        raise ValueError("invoice_no is missing")
    normalized: dict[str, str] = {
        "source_type": adapter.key,
        "tax_period": period,
        "invoice_no": invoice_no,
        "supplier_gstin": pick("supplier_gstin"),
        "taxable_value": _parse_amount(pick("taxable_value"), "taxable_value"),
        "cgst": _parse_amount(pick("cgst"), "cgst"),
        "sgst": _parse_amount(pick("sgst"), "sgst"),
        "igst": _parse_amount(pick("igst"), "igst"),
        "cess": _parse_amount(pick("cess"), "cess"),
        "source_reference": pick("source_reference"),
    }
    rate = pick("rate")
    if rate:
        normalized["rate"] = str(Decimal(rate.replace(",", "")))
    date_raw = pick("document_date")
    if date_raw:
        normalized["document_date"] = _parse_date(date_raw, date_format)
    return normalized


def preview_import(
    data: bytes,
    *,
    filename: str,
    adapter_key: str,
    column_mapping: dict[str, str],
    date_format: str = "%Y-%m-%d",
    tax_period: str = "",
    known_duplicates: set[str] | None = None,
) -> dict[str, Any]:
    """Validate and preview without saving anything. Returns rows and rejects."""
    if adapter_key not in ADAPTERS:
        raise ValueError(f"Unknown import adapter: {adapter_key}")
    adapter = ADAPTERS[adapter_key]
    if not data:
        raise ValueError("Import file is empty")
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError("Import file exceeds the 10 MB limit")
    sha256 = hashlib.sha256(data).hexdigest()
    if not adapter.supported:
        return {
            "adapter": adapter.key,
            "label": adapter.label,
            "sha256": sha256,
            "supported": False,
            "requires_review": True,
            "note": adapter.note,
            "headers": [],
            "mapping": column_mapping,
            "accepted_rows": [],
            "rejected_rows": [],
            "duplicate_rows": [],
            "row_count": 0,
            "ready_to_confirm": False,
            "original_preserved": False,
        }
    if adapter.target == "bank_transaction" and Path(filename or "").suffix.casefold() == ".xlsx":
        if adapter_key != "bank_statement_xlsx":
            raise ValueError("Select bank_statement_xlsx for an Excel bank statement")
    if adapter.target == "gst_record" and Path(filename or "").suffix.casefold() != ".csv":
        raise ValueError("Structured GST/tax return exports are imported from CSV in this slice")
    try:
        rows = _parse_rows(data, filename)
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be UTF-8 encoded") from exc
    if len(rows) < 2:
        raise ValueError("File must contain a header row and at least one data row")
    headers = [_text(cell) for cell in rows[0]]
    if len(headers) != len(set(headers)):
        raise ValueError("Duplicate column names in header; rename them before import")
    mapping_issues = _validate_mapping(adapter, column_mapping, headers)
    if mapping_issues:
        raise ValueError("; ".join(mapping_issues))
    if len(rows) - 1 > MAX_IMPORT_ROWS:
        raise ValueError("Import file exceeds the 5,000 row limit")
    known_duplicates = known_duplicates or set()
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for index, values in enumerate(rows[1:], start=2):
        record = {
            header: (values[pos] if pos < len(values) else "") for pos, header in enumerate(headers)
        }
        original = {
            header: (values[pos] if pos < len(values) else "")
            for header in headers
            for pos in [headers.index(header)]
        }
        try:
            if adapter.target == "bank_transaction":
                normalized = _normalize_bank_row(record, column_mapping, date_format)
                duplicate_key = "|".join(
                    [
                        adapter.target,
                        normalized.get("account_identity", ""),
                        normalized.get("transaction_date", ""),
                        normalized.get("debit", "0.00"),
                        normalized.get("credit", "0.00"),
                        normalized.get("transaction_reference", ""),
                    ]
                )
            else:
                normalized = _normalize_gst_row(
                    record, column_mapping, adapter, date_format, tax_period
                )
                duplicate_key = "|".join(
                    [
                        adapter.target,
                        normalized.get("source_type", ""),
                        normalized.get("supplier_gstin", "").upper(),
                        normalized.get("invoice_no", "").upper(),
                        normalized.get("tax_period", ""),
                    ]
                )
        except ValueError as exc:
            rejected.append({"row_number": index, "reason": str(exc), "original": original})
            continue
        if duplicate_key in seen or duplicate_key in known_duplicates:
            duplicates.append(
                {
                    "row_number": index,
                    "duplicate_of_row": seen.get(duplicate_key),
                    "reason": "duplicate key already present in this file or a confirmed import",
                    "normalized": normalized,
                    "original": original,
                }
            )
            continue
        seen[duplicate_key] = index
        record_id = f"imp:{sha256[:8]}:{index}"
        normalized["record_id"] = record_id
        normalized["source_reference"] = (
            f"{filename} row {index} (sha256 {sha256[:12]}"
            + (
                f"; {normalized.get('source_reference', '')}"
                if normalized.get("source_reference")
                else ""
            )
            + ")"
        )
        accepted.append(
            {
                "row_number": index,
                "record_id": record_id,
                "normalized": normalized,
                "original": original,
                "source_reference": normalized["source_reference"],
            }
        )
    return {
        "adapter": adapter.key,
        "label": adapter.label,
        "target": adapter.target,
        "sha256": sha256,
        "supported": True,
        "requires_review": adapter.requires_review or adapter.target == "gst_record",
        "note": adapter.note
        or ("Values are normalized from the original row. Review the preview before confirmation."),
        "headers": headers,
        "mapping": column_mapping,
        "date_format": date_format,
        "tax_period": tax_period,
        "accepted_rows": accepted,
        "rejected_rows": rejected,
        "duplicate_rows": duplicates,
        "row_count": len(rows) - 1,
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "duplicate_count": len(duplicates),
        "ready_to_confirm": len(accepted) > 0,
        "original_preserved": True,
        "original_not_modified": True,
        "confirmation_required": True,
    }


def batch_duplicate_keys(preview: dict[str, Any]) -> set[str]:
    """Return duplicate keys from accepted preview rows for audit comparisons."""
    keys: set[str] = set()
    target = preview.get("adapter", "")
    for row in preview.get("accepted_rows", []):
        normalized = row["normalized"]
        if target.startswith("bank"):
            keys.add(
                "|".join(
                    [
                        "bank_transaction",
                        normalized.get("account_identity", ""),
                        normalized.get("transaction_date", ""),
                        normalized.get("debit", "0.00"),
                        normalized.get("credit", "0.00"),
                        normalized.get("transaction_reference", ""),
                    ]
                )
            )
        else:
            keys.add(
                "|".join(
                    [
                        "gst_record",
                        normalized.get("source_type", ""),
                        normalized.get("supplier_gstin", "").upper(),
                        normalized.get("invoice_no", "").upper(),
                        normalized.get("tax_period", ""),
                    ]
                )
            )
    return keys
