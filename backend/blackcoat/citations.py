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

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import LegalPassage, LegalSource, LegalSourceVersion

SECTION_PATTERN = re.compile(
    r"\b(?:section|sec\.?|s\.?)\s*[-:]?\s*(\d{1,3}[A-Z]?)\b", re.IGNORECASE
)
ACT_ALIASES = {
    "cgst": "cgst act 2017",
    "central goods and services tax": "cgst act 2017",
    "igst": "igst act 2017",
    "integrated goods and services tax": "igst act 2017",
    "sgst": "sgst act 2017",
    "state goods and services tax": "sgst act 2017",
}
VERIFIED_STATES = ("source_authentic", "professionally_verified")


def _normalise_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = text.replace("§", " section ").replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def canonical_citation(value: str) -> str:
    """Return one stable string for common GST citation spellings."""
    normalised = _normalise_text(value)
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
    professional_review_state: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    anchor: str | None = None
    passage_id: str | None = None
    reason: str = ""


def verify_citation(db: Session, value: str) -> CitationCheck:
    canonical = canonical_citation(value)
    section_match = re.match(
        r"^(cgst act 2017|igst act 2017|sgst act 2017) section (\d{1,3}[A-Z]?)$",
        canonical,
    )
    lookup_key = hashlib.sha256(
        (section_match.group(1) if section_match else canonical).encode()
    ).hexdigest()
    source = db.scalar(select(LegalSource).where(LegalSource.citation_key == lookup_key))
    if source is None:
        return CitationCheck(
            status="not_found",
            citation=value,
            canonical=canonical,
            reason="No governed source has this citation identity",
        )
    version = db.scalar(
        select(LegalSourceVersion)
        .where(
            LegalSourceVersion.source_id == source.id,
            LegalSourceVersion.verification_state.in_(VERIFIED_STATES),
        )
        .order_by(LegalSourceVersion.retrieved_at.desc())
        .limit(1)
    )
    if version is None:
        return CitationCheck(
            status="source_unverified",
            citation=value,
            canonical=canonical,
            source_id=source.id,
            source_title=source.title,
            reason="The source exists but no version has passed hash verification",
        )
    anchor = f"section:{section_match.group(2).upper()}" if section_match else None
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
                anchor=anchor,
                reason="The source is verified but has no passage with this section anchor",
            )
    return CitationCheck(
        status="verified",
        citation=value,
        canonical=canonical,
        source_id=source.id,
        source_title=source.title,
        version_id=version.id,
        version_label=version.version_label,
        professional_review_state=version.professional_review_state,
        effective_from=version.effective_from.date().isoformat()
        if version.effective_from
        else None,
        effective_to=version.effective_to.date().isoformat() if version.effective_to else None,
        anchor=anchor,
        passage_id=passage.id if passage else None,
        reason="Citation identity matches a hash-verified source version and passage",
    )
