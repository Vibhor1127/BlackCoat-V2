"""Deterministic cross-paragraph consistency checks for draft revisions.

These checks complement authority verification. They never approve a draft. They
return explicit blockers when a draft contradicts the persisted record on
identity, period, figures, chronology or the requested relief.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    DraftParagraph,
    DraftRevision,
    GstReconciliationRun,
    IncomeTaxRun,
    InvestigationFinding,
    Matter,
    MatterAllegation,
)

GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
AMOUNT_RE = re.compile(r"(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")
PERIOD_RE = re.compile(
    r"(?i)\b(?:FY|AY|financial\s+year|assessment\s+year)\s*[:\-]?\s*([0-9]{4}\s*[-/]\s*[0-9]{2,4})"
)
DATE_RES = (
    re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
    re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-](?:19|20)\d{2})\b"),
    re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+((?:19|20)\d{2})\b"),
)
MONTHS = {
    name.casefold(): index
    for index, name in enumerate(
        (
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ),
        start=1,
    )
}
RELIEF_KEYWORDS: dict[str, tuple[str, ...]] = {
    "gst_first_appeal": ("appeal", "appellate", "set aside", "modify", "quash"),
    "income_tax_first_appeal": ("appeal", "appellate", "set aside", "modify", "quash"),
    "gst_notice_reply": ("reply", "objection", "submit", "set aside", "drop"),
    "income_tax_scrutiny_reply": ("reply", "objection", "submit", "set aside", "drop"),
    "rectification": ("rectif", "correct the mistake", "amend the order"),
    "condonation": ("condone", "condonation", "delay"),
    "stay_application": ("stay", "recovery"),
    "early_fixation": ("early", "fixation", "hearing"),
    "additional_submissions": ("additional", "submission", "further"),
}
WRONG_RELIEF: dict[str, tuple[str, ...]] = {
    "gst_first_appeal": ("rectify the order", "rectification application only"),
    "income_tax_first_appeal": ("rectify the order", "rectification application only"),
    "condonation": ("stay the recovery",),
    "rectification": ("condone the delay",),
}


def _normal_money(value: str) -> Decimal | None:
    try:
        return Decimal(value.replace(",", "")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _parse_date(match: re.Match[str]) -> str | None:
    raw = match.group(1)
    if "T" in raw or raw.count("-") == 2 and len(raw) == 10:
        return raw
    parts = re.split(r"[/-]", raw)
    if len(parts) == 3 and len(parts[2]) == 4:
        day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
        try:
            from datetime import date

            return date(year, month, day).isoformat()
        except ValueError:
            return None
    day_text, month_text, year_text = match.groups()
    month = MONTHS.get(month_text.casefold())
    if month:
        try:
            from datetime import date

            return date(int(year_text), month, int(day_text)).isoformat()
        except ValueError:
            return None
    return None


def _period_tokens(value: str) -> set[str]:
    match = re.search(r"(\d{4})\s*[-/]\s*(\d{2,4})", value)
    if not match:
        return set()
    start = match.group(1)
    end = match.group(2)
    if len(end) == 2:
        end = start[:2] + end
    return {f"{start}-{end[-2:]}"}


def _walk_amounts(payload: object, out: set[Decimal]) -> None:
    if isinstance(payload, dict):
        for value in payload.values():
            _walk_amounts(value, out)
    elif isinstance(payload, list):
        for value in payload:
            _walk_amounts(value, out)
    elif isinstance(payload, (int, float, str)):
        text = str(payload)
        for match in AMOUNT_RE.finditer(text):
            amount = _normal_money(match.group(1))
            if amount is not None:
                out.add(amount)
        if isinstance(payload, (int, float)):
            amount = _normal_money(str(payload))
            if amount is not None:
                out.add(amount)


def _source_figures(db: Session, matter_id: str) -> set[Decimal]:
    allowed: set[Decimal] = set()
    for row in db.scalars(
        select(MatterAllegation).where(MatterAllegation.matter_id == matter_id)
    ).all():
        if row.amount is not None:
            amount = _normal_money(str(row.amount))
            if amount is not None:
                allowed.add(amount)
        for match in AMOUNT_RE.finditer(row.text):
            amount = _normal_money(match.group(1))
            if amount is not None:
                allowed.add(amount)
    for row in db.scalars(
        select(InvestigationFinding).where(InvestigationFinding.matter_id == matter_id)
    ).all():
        for match in AMOUNT_RE.finditer(row.text):
            amount = _normal_money(match.group(1))
            if amount is not None:
                allowed.add(amount)
    for row in db.scalars(
        select(GstReconciliationRun).where(GstReconciliationRun.matter_id == matter_id)
    ).all():
        try:
            _walk_amounts(json.loads(row.result_json or "{}"), allowed)
        except json.JSONDecodeError:
            pass
    for row in db.scalars(select(IncomeTaxRun).where(IncomeTaxRun.matter_id == matter_id)).all():
        try:
            _walk_amounts(json.loads(row.result_json or "{}"), allowed)
        except json.JSONDecodeError:
            pass
    return allowed


def _recorded_periods(db: Session, matter_id: str) -> set[str]:
    periods: set[str] = set()
    for row in db.scalars(
        select(MatterAllegation).where(MatterAllegation.matter_id == matter_id)
    ).all():
        if row.tax_period:
            periods |= _period_tokens(row.tax_period)
    for row in db.scalars(
        select(GstReconciliationRun).where(GstReconciliationRun.matter_id == matter_id)
    ).all():
        if row.tax_period:
            periods |= _period_tokens(row.tax_period)
    for row in db.scalars(select(IncomeTaxRun).where(IncomeTaxRun.matter_id == matter_id)).all():
        for value in (row.financial_year, row.assessment_year):
            if value:
                periods |= _period_tokens(value)
    return periods


def check_draft_consistency(db: Session, matter: Matter, revision: DraftRevision) -> dict[str, Any]:
    """Return deterministic consistency findings and blocking reasons."""
    paragraphs = list(
        db.scalars(
            select(DraftParagraph)
            .where(DraftParagraph.revision_id == revision.id)
            .order_by(DraftParagraph.position, DraftParagraph.id)
        ).all()
    )
    blockers: list[str] = []
    findings: list[dict[str, Any]] = []
    template_key = revision.template_key or ""

    def block(code: str, detail: str) -> None:
        blockers.append(code)
        findings.append({"code": code, "detail": detail})

    # 1. Party / GSTIN / PAN consistency.
    gstins: dict[str, list[str]] = {}
    pans: dict[str, list[str]] = {}
    for paragraph in paragraphs:
        for token in GSTIN_RE.findall(paragraph.text):
            gstins.setdefault(token, []).append(paragraph.id)
        for token in PAN_RE.findall(paragraph.text):
            pans.setdefault(token, []).append(paragraph.id)
    if len(gstins) > 1:
        block(
            "identity_inconsistency",
            "The draft contains more than one GSTIN: " + ", ".join(sorted(gstins)),
        )
    if len(pans) > 1:
        block(
            "identity_inconsistency",
            "The draft contains more than one PAN: " + ", ".join(sorted(pans)),
        )

    # 2. Financial-year / assessment-year consistency with the record.
    recorded_periods = _recorded_periods(db, matter.id)
    stated_periods: dict[str, list[str]] = {}
    for paragraph in paragraphs:
        for match in PERIOD_RE.finditer(paragraph.text):
            for token in _period_tokens(match.group(1)):
                stated_periods.setdefault(token, []).append(paragraph.id)
    if recorded_periods:
        foreign = sorted(set(stated_periods) - recorded_periods)
        if foreign:
            block(
                "financial_year_inconsistency",
                "The draft states a period not recorded in the matter: " + ", ".join(foreign),
            )

    # 3. Figures must come from the recorded reconciliation or source record.
    allowed_figures = _source_figures(db, matter.id)
    if allowed_figures:
        unknown_figures: set[str] = set()
        for paragraph in paragraphs:
            for match in AMOUNT_RE.finditer(paragraph.text):
                amount = _normal_money(match.group(1))
                if amount is not None and amount not in allowed_figures:
                    unknown_figures.add(f"{amount:.2f}")
        if unknown_figures:
            block(
                "figure_not_in_reconciliation",
                "The draft contains amounts not present in the recorded reconciliation or "
                "source record: Rs " + ", Rs ".join(sorted(unknown_figures)),
            )

    # 4. Chronology in the statement of facts.
    fact_dates: list[tuple[int, str, str]] = []
    for paragraph in paragraphs:
        if paragraph.section_key != "statement_of_facts":
            continue
        found: list[str] = []
        for pattern in DATE_RES:
            for match in pattern.finditer(paragraph.text):
                parsed = _parse_date(match)
                if parsed is not None:
                    found.append(parsed)
        if len(found) == 1:
            fact_dates.append((paragraph.position, found[0], paragraph.id))
    for previous, current in zip(fact_dates, fact_dates[1:], strict=False):
        if current[1] < previous[1]:
            block(
                "chronology_out_of_order",
                f"Statement of facts date {current[1]} appears after {previous[1]}.",
            )

    # 5. Relief must match the actual proceeding.
    prayer_paragraphs = [p for p in paragraphs if p.section_key == "prayer"]
    if prayer_paragraphs and template_key in RELIEF_KEYWORDS:
        prayer_text = " ".join(p.text for p in prayer_paragraphs).casefold()
        if not any(word in prayer_text for word in RELIEF_KEYWORDS[template_key]):
            block(
                "prayer_relief_mismatch",
                f"The prayer does not request relief appropriate to the {template_key} draft.",
            )
        if any(phrase in prayer_text for phrase in WRONG_RELIEF.get(template_key, ())):
            block(
                "prayer_relief_mismatch",
                f"The prayer appears to request a remedy for a different proceeding than "
                f"{template_key}.",
            )

    # 6. Unauthorized liability admission language.
    admission_re = re.compile(
        r"(?i)\b(?:admit(?:s|ted)?\s+(?:the\s+)?liability|liable to pay\s+Rs|"
        r"hereby concedes?\s+the\s+demand)\b"
    )
    for paragraph in paragraphs:
        if admission_re.search(paragraph.text):
            block(
                "unauthorized_liability_admission",
                f"Paragraph {paragraph.id} contains language admitting liability.",
            )

    # 7. Annexure numbering and evidence references.
    annexure_refs = sorted(
        {
            match.group(0)
            for p in paragraphs
            for match in re.finditer(r"ANN-[A-Z]+-[0-9A-F]{8}", p.text + " " + p.heading)
        }
    )
    if not annexure_refs and any(p.section_key == "annexure_index" for p in paragraphs):
        block("annexure_reference_missing", "The annexure index has no annexure reference number.")

    return {
        "engine": "draft_consistency_v1",
        "revision_id": revision.id,
        "content_sha256": revision.content_sha256,
        "approval_blocked": bool(blockers),
        "approval_blockers": list(dict.fromkeys(blockers)),
        "findings": findings,
        "checked_dimensions": [
            "party_and_identity_consistency",
            "financial_year_consistency",
            "figure_reconciliation",
            "chronology",
            "relief_matches_proceeding",
            "liability_admission",
            "annexure_references",
        ],
    }
