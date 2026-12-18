"""Deterministic citation identity.

A citation key is built from a canonical form, never from model output. Two
spellings of the same GST section therefore produce one key, while different
sections or Acts do not collide.

Source authenticity and legal applicability are separate: a matching key proves
that a source record exists, not that the provision applies to a given period.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .legal_versions import VERIFIED_STATES, select_version
from .models import LegalPassage, LegalSource

SECTION_PATTERN = re.compile(
    r"\b(?:section|sec\.?|s\.?)\s*[-:]?\s*(\d{1,3}[A-Z]?)\b", re.IGNORECASE
)
RULE_PATTERN = re.compile(r"\b(?:rule|r\.)\s*[-:]?\s*(\d{1,3}[A-Za-z]?)\b", re.IGNORECASE)
SCHEDULE_PATTERN = re.compile(r"\bschedule\s+([IVXLC]+)\b", re.IGNORECASE)
ACT_ALIASES = {
    "cgst": "cgst act 2017",
    "central goods and services tax": "cgst act 2017",
    "igst": "igst act 2017",
    "integrated goods and services tax": "igst act 2017",
    "sgst": "sgst act 2017",
    "state goods and services tax": "sgst act 2017",
}
RULES_CITATION = "cgst rules 2017"


def _normalise_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = text.replace("§", " section ").replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def canonical_citation(value: str) -> str:
    """Return one stable string for common GST citation spellings."""
    normalised = _normalise_text(value)
    if "rules" in normalised and ("cgst" in normalised or "central goods" in normalised):
        rule = RULE_PATTERN.search(value)
        if rule:
            return f"{RULES_CITATION} rule {rule.group(1).upper()}"
        return RULES_CITATION
    schedule = SCHEDULE_PATTERN.search(value)
    if schedule:
        alias = next(
            (canonical for key, canonical in ACT_ALIASES.items() if key in normalised),
            None,
        )
        if alias:
            return f"{alias} schedule {schedule.group(1).upper()}"
    section = SECTION_PATTERN.search(value)
    if section:
        alias = next(
            (canonical for key, canonical in ACT_ALIASES.items() if key in normalised),
            None,
        )
        if alias:
            return f"{alias} section {section.group(1).upper()}"
    return normalised


def citation_key(value: str) -> str:
    return hashlib.sha256(canonical_citation(value).encode()).hexdigest()


@dataclass(frozen=True)
class CitationCheck:
    status: str
    citation: str
    canonical: str
    source_id: str | None = None
    source_title: str | None = None
    version_id: str | None = None
    version_label: str | None = None
    version_status: str | None = None
    applicability_state: str | None = None
    professional_review_state: str | None = None
    source_authenticated: bool = False
    professional_reviewed: bool = False
    passage_review_state: str | None = None
    published_at: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    retrieved_at: str | None = None
    amended_at: str | None = None
    as_of: str | None = None
    anchor: str | None = None
    passage_id: str | None = None
    reason: str = ""


def _date(value) -> str | None:
    return value.date().isoformat() if value else None


def verify_citation(db: Session, value: str, *, as_of: date | None = None) -> CitationCheck:
    canonical = canonical_citation(value)
    section_match = re.match(
        r"^(cgst act 2017|igst act 2017|sgst act 2017) section (\d{1,3}[A-Z]?)$",
        canonical,
    )
    rule_match = re.match(r"^(cgst rules 2017) rule (\d{1,3}[A-Za-z]?)$", canonical)
    schedule_match = re.match(
        r"^(cgst act 2017|igst act 2017|sgst act 2017) schedule ([IVXLC]+)$",
        canonical,
    )
    identity_match = section_match or rule_match or schedule_match
    lookup_key = hashlib.sha256(
        (identity_match.group(1) if identity_match else canonical).encode()
    ).hexdigest()
    source = db.scalar(select(LegalSource).where(LegalSource.citation_key == lookup_key))
    if source is None:
        return CitationCheck(
            status="not_found",
            citation=value,
            canonical=canonical,
            as_of=as_of.isoformat() if as_of else None,
            reason="No governed source has this citation identity",
        )
    version, applicability = select_version(
        db, source.id, as_of=as_of, include_historical=as_of is not None
    )
    if version is None:
        return CitationCheck(
            status="source_unverified" if as_of is None else "outside_effective_period",
            citation=value,
            canonical=canonical,
            source_id=source.id,
            source_title=source.title,
            as_of=as_of.isoformat() if as_of else None,
            reason=(
                "The source exists but no version has passed hash verification"
                if as_of is None
                else "No hash-verified version was in force on the requested date"
            ),
        )
    if section_match:
        anchor = f"section:{section_match.group(2).upper()}"
    elif rule_match:
        anchor = f"rule:{rule_match.group(2).upper()}"
    elif schedule_match:
        anchor = f"schedule:{schedule_match.group(2).upper()}"
    else:
        anchor = None
    passage = None
    if anchor:
        passage = db.scalar(
            select(LegalPassage)
            .where(
                LegalPassage.source_version_id == version.id,
                LegalPassage.anchor == anchor,
            )
            .order_by(LegalPassage.page_number, LegalPassage.paragraph_number)
            .limit(1)
        )
        if passage is None:
            return CitationCheck(
                status="citation_not_found_in_source",
                citation=value,
                canonical=canonical,
                source_id=source.id,
                source_title=source.title,
                version_id=version.id,
                version_label=version.version_label,
                version_status=version.version_status,
                applicability_state=applicability,
                source_authenticated=version.verification_state in VERIFIED_STATES,
                anchor=anchor,
                as_of=as_of.isoformat() if as_of else None,
                reason="The source is authenticated but has no passage with this anchor",
            )
    reviewed = bool(
        version.professional_review_state == "approved"
        and passage is not None
        and passage.review_state == "accepted"
    )
    status = "professionally_verified" if reviewed else "source_authenticated"
    if applicability in ("superseded", "repealed"):
        status = "not_current"
    elif applicability == "not_yet_effective":
        status = "not_yet_effective"
    return CitationCheck(
        status=status,
        citation=value,
        canonical=canonical,
        source_id=source.id,
        source_title=source.title,
        version_id=version.id,
        version_label=version.version_label,
        version_status=version.version_status,
        applicability_state=applicability,
        professional_review_state=version.professional_review_state,
        source_authenticated=version.verification_state in VERIFIED_STATES,
        professional_reviewed=reviewed,
        passage_review_state=passage.review_state if passage else None,
        published_at=_date(version.published_at),
        effective_from=_date(version.effective_from),
        effective_to=_date(version.effective_to),
        retrieved_at=_date(version.retrieved_at),
        amended_at=_date(version.amended_at),
        as_of=as_of.isoformat() if as_of else None,
        anchor=anchor,
        passage_id=passage.id if passage else None,
        reason=(
            "Exact text matches a governed version; professional acceptance is complete"
            if reviewed
            else (
                "Exact text matches a hash-authenticated version; professional review is incomplete"
            )
        ),
    )
