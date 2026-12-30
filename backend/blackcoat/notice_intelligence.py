"""Deterministic notice and order understanding for synthetic/public text.

Extraction is a first-pass reading aid. It never declares a notice invalid and
never computes a binding legal deadline. Limitation and validity conclusions
need verified applicable sources and professional review.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

NOTICE_TYPES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("gst", "ASMT-10", "GST scrutiny notice", ("ASMT-10", "ASMT 10")),
    ("gst", "DRC-01A", "GST pre-show-cause communication", ("DRC-01A", "DRC 01A")),
    ("gst", "DRC-01", "GST show cause notice", ("DRC-01", "DRC 01", "show cause notice")),
    ("gst", "DRC-07", "GST summary order", ("DRC-07", "DRC 07", "summary of order")),
    ("gst", "REG-17", "GST registration show cause", ("REG-17", "REG 17")),
    ("gst", "MOV-09", "GST inspection or interception order", ("MOV-09", "MOV 09")),
    ("income_tax", "143(2)", "Income-tax scrutiny notice", ("143(2)", "143 (2)")),
    ("income_tax", "142(1)", "Income-tax inquiry notice", ("142(1)", "142 (1)")),
    ("income_tax", "148A", "Income-tax information inquiry", ("148A", "148 A")),
    ("income_tax", "148", "Income-tax reassessment notice", ("section 148", "148 notice")),
    ("income_tax", "139(9)", "Income-tax defective return notice", ("139(9)", "139 (9)")),
    ("income_tax", "154", "Income-tax rectification order or notice", ("154", "rectification")),
    ("income_tax", "156", "Income-tax notice of demand", ("notice of demand", "156")),
)
DATE_PATTERNS = (
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),
    re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-]((?:19|20)\d{2})\b"),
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
SECTION_RE = re.compile(
    r"\b(?:section|sec\.?|u/s|under\s+section)\s*([0-9]{1,3}[A-Z]?(?:\s*\([^)]{1,30}\))?)",
    re.IGNORECASE,
)
AUTHORITY_RE = re.compile(
    r"\b(Principal\s+Commissioner|Joint\s+Commissioner|Additional\s+Commissioner|"
    r"Deputy\s+Commissioner|Assistant\s+Commissioner|Income[\s-]tax\s+Officer|"
    r"TDS\s+Officer|Assessing\s+Officer|Commissioner|GSTO|ITO|AO)\b",
    re.IGNORECASE,
)
ISSUE_DATE_RE = re.compile(
    r"(?i)\b(?:issued\s+on|notice\s+dated|order\s+dated|dated|date\s+of\s+issue)\s*[:=-]?\s*"
    r"([0-9]{1,2}[/-][0-9]{1,2}[/-](?:19|20)\d{2}|[0-9]{4}-[0-9]{2}-[0-9]{2}|"
    r"[0-9]{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+(?:19|20)\d{2})"
)
SERVICE_DATE_RE = re.compile(
    r"(?i)\b(?:served\s+on|date\s+of\s+service|service\s+date)\s*[:=-]?\s*"
    r"([0-9]{1,2}[/-][0-9]{1,2}[/-](?:19|20)\d{2}|[0-9]{4}-[0-9]{2}-[0-9]{2}|"
    r"[0-9]{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+(?:19|20)\d{2})"
)
TAX_PERIOD_RE = re.compile(
    r"\b(?:FY|AY|financial\s+year|assessment\s+year|tax\s+period)\s*[:=-]?\s*"
    r"([0-9]{4}\s*[-/]\s*[0-9]{2,4}|[A-Za-z]+\s+[0-9]{4}\s+to\s+[A-Za-z]+\s+[0-9]{4})",
    re.IGNORECASE,
)
AMOUNT_PATTERNS = (
    re.compile(
        r"(?i)\b(?:total\s+demand|demand|tax\s+amount|penalty|interest|late\s+fee|"
        r"CGST|SGST|IGST|UTGST)[^0-9.\n]{0,18}(?:Rs\.?|INR|₹)?\s*"
        r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    ),
    re.compile(r"(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"),
)
ALLEGATION_HINT_RE = re.compile(
    r"(?i)(allege|alleged|allegation|mismatch|discrepancy|short\s+payment|"
    r"excess\s+claim|excess\s+input|unreported|under[- ]?report|not\s+reconcil|"
    r"difference\s+of|default\s+in|failed\s+to|non[- ]?disclosure)"
)


def _parse_date(value: str) -> date | None:
    cleaned = value.strip()
    for index, pattern in enumerate(DATE_PATTERNS):
        match = pattern.search(cleaned)
        if not match:
            continue
        try:
            if index == 0:
                return date.fromisoformat(cleaned[:10])
            if index == 1:
                day, month, year = (int(part) for part in match.groups())
                return date(year, month, day)
            day_text, month_text, year_text = match.groups()
            month = MONTHS.get(month_text.casefold())
            if month:
                return date(int(year_text), month, int(day_text))
        except ValueError:
            return None
    return None


def _decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value.replace(",", "")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [" ".join(part.split()) for part in parts if part.strip()]


def classify_notice(text: str) -> dict[str, str | None]:
    cleaned = text.casefold()
    for regime, code, label, needles in NOTICE_TYPES:
        if any(needle.casefold() in cleaned for needle in needles):
            return {"regime": regime, "notice_type": code, "label": label}
    if "goods and services tax" in cleaned or "cgst" in cleaned or "sgst" in cleaned:
        return {"regime": "gst", "notice_type": "unspecified_gst", "label": "GST communication"}
    if "income-tax" in cleaned or "income tax" in cleaned:
        return {
            "regime": "income_tax",
            "notice_type": "unspecified_income_tax",
            "label": "Income-tax communication",
        }
    return {"regime": "unknown", "notice_type": "unclassified", "label": "Unclassified notice"}


@dataclass
class NoticeAnalysis:
    regime: str
    notice_type: str
    notice_label: str
    statutory_sections: tuple[str, ...]
    issuing_authority: str | None
    jurisdiction_hint: str | None
    issue_date: str | None
    service_date: str | None
    tax_periods: tuple[str, ...]
    demands: tuple[dict[str, str], ...]
    allegations: tuple[str, ...]
    missing_information: tuple[str, ...]
    procedural_observations: tuple[str, ...]
    limitation_review: dict[str, object]
    prior_comparison: dict[str, object] | None = None
    validity_concluded: bool = False
    binding_deadline_calculated: bool = False
    professional_review_required: bool = True
    notes: tuple[str, ...] = field(
        default_factory=lambda: (
            "Extraction is a reading aid, not a legal conclusion.",
            "No notice is declared invalid by this analysis.",
            "No binding limitation or response deadline is calculated without verified "
            "applicable sources and professional review.",
        )
    )

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _extract_sections(text: str) -> tuple[str, ...]:
    sections = []
    for match in SECTION_RE.finditer(text):
        raw = re.sub(r"\s+", " ", match.group(1)).strip()
        if raw and raw not in sections:
            sections.append(raw)
    return tuple(sections)


def _extract_amounts(text: str) -> tuple[dict[str, str], ...]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for pattern in AMOUNT_PATTERNS:
        for match in pattern.finditer(text):
            amount = _decimal(match.group(1))
            if amount is None or amount == Decimal("0.00"):
                continue
            key = str(amount)
            if key in seen:
                continue
            seen.add(key)
            context = " ".join(match.group(0).split())[:120]
            found.append({"amount": key, "context": context})
    return tuple(found)


def _extract_allegations(text: str) -> tuple[str, ...]:
    picked: list[str] = []
    for sentence in _sentences(text):
        if ALLEGATION_HINT_RE.search(sentence) and len(sentence) >= 18:
            clipped = sentence[:1200]
            if clipped not in picked:
                picked.append(clipped)
    return tuple(picked[:20])


def _extract_authority(text: str) -> str | None:
    match = AUTHORITY_RE.search(text)
    if not match:
        return None
    return " ".join(match.group(1).split()).title()


def _extract_jurisdiction(text: str) -> str | None:
    match = re.search(
        r"(?i)\b(?:jurisdiction|state|circle|ward|range|commissionerate)\s*[:=-]\s*([^\n;.]{2,120})",
        text,
    )
    if match:
        return " ".join(match.group(1).split())
    state = re.search(r"\bState\s+of\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\b", text)
    return state.group(1) if state else None


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]{4,}", text.casefold())}


def compare_prior_submission(notice_text: str, prior_submission_text: str) -> dict[str, object]:
    """Compare a prior reply with a current notice or order without deciding merits."""
    notice_sections = set(_extract_sections(notice_text))
    prior_sections = set(_extract_sections(prior_submission_text))
    notice_amounts = {row["amount"] for row in _extract_amounts(notice_text)}
    prior_amounts = {row["amount"] for row in _extract_amounts(prior_submission_text)}
    notice_allegations = _extract_allegations(notice_text)
    prior_tokens = _tokens(prior_submission_text)
    unmatched_allegations: list[str] = []
    for allegation in notice_allegations:
        words = _tokens(allegation)
        if not words:
            continue
        covered = len(words & prior_tokens) / len(words)
        if covered < 0.34:
            unmatched_allegations.append(allegation)
    missing: list[str] = []
    new_sections = sorted(notice_sections - prior_sections)
    if new_sections:
        missing.append(
            "The prior submission does not mention statutory section(s): " + ", ".join(new_sections)
        )
    new_amounts = sorted(notice_amounts - prior_amounts)
    if new_amounts:
        missing.append("The prior submission does not address amount(s): " + ", ".join(new_amounts))
    if unmatched_allegations:
        missing.append("One or more notice allegations have no clear prior reply coverage.")
    return {
        "new_sections_in_notice": new_sections,
        "sections_only_in_prior_submission": sorted(prior_sections - notice_sections),
        "amounts_only_in_notice": new_amounts,
        "amounts_only_in_prior_submission": sorted(prior_amounts - notice_amounts),
        "allegations_without_clear_prior_coverage": unmatched_allegations,
        "clarification_required": missing,
        "merits_concluded": False,
    }


def analyze_notice(text: str, *, prior_submission_text: str | None = None) -> NoticeAnalysis:
    if len(text.strip()) < 30:
        raise ValueError("notice text is too short to analyse")
    classification = classify_notice(text)
    sections = _extract_sections(text)
    authority = _extract_authority(text)
    jurisdiction = _extract_jurisdiction(text)
    issue_match = ISSUE_DATE_RE.search(text)
    service_match = SERVICE_DATE_RE.search(text)
    issue_date = _parse_date(issue_match.group(1)) if issue_match else None
    service_date = _parse_date(service_match.group(1)) if service_match else None
    periods = tuple(
        dict.fromkeys(" ".join(match.group(1).split()) for match in TAX_PERIOD_RE.finditer(text))
    )
    demands = _extract_amounts(text)
    allegations = _extract_allegations(text)
    missing: list[str] = []
    observations: list[str] = []
    if not sections:
        missing.append(
            "No statutory section was extracted; confirm the provision from the original."
        )
    if not authority:
        missing.append("Issuing authority was not extracted.")
    if not issue_date:
        missing.append("Issue date was not extracted.")
    if not service_date:
        missing.append("Service date was not extracted.")
    if not periods:
        missing.append("Tax period or assessment year was not extracted.")
    if not demands:
        missing.append("Demand, penalty or interest amount was not extracted.")
    if not allegations:
        missing.append("No clear allegation sentence was extracted.")
    if issue_date and service_date and service_date < issue_date:
        observations.append(
            "Extracted service date is before extracted issue date. "
            "Check both dates against the original."
        )
    if service_date is None:
        observations.append("Service evidence is missing; limitation review is blocked.")
    limitation_review: dict[str, object] = {
        "status": "not_concluded",
        "binding_deadline_calculated": False,
        "required_checks": [
            "Confirm the exact notice or order type and governing provision text.",
            "Confirm issue date and authenticated service date from the original record.",
            "Confirm the applicable statutory period, exclusions and any condonation route.",
            "Confirm whether a prior reply, adjournment or order changes the procedural position.",
        ],
        "professional_review_required": True,
    }
    return NoticeAnalysis(
        regime=str(classification["regime"]),
        notice_type=str(classification["notice_type"]),
        notice_label=str(classification["label"]),
        statutory_sections=sections,
        issuing_authority=authority,
        jurisdiction_hint=jurisdiction,
        issue_date=issue_date.isoformat() if issue_date else None,
        service_date=service_date.isoformat() if service_date else None,
        tax_periods=periods,
        demands=demands,
        allegations=allegations,
        missing_information=tuple(missing),
        procedural_observations=tuple(observations),
        limitation_review=limitation_review,
        prior_comparison=(
            compare_prior_submission(text, prior_submission_text) if prior_submission_text else None
        ),
    )
