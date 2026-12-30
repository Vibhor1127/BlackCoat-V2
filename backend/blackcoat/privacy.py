"""Deterministic local AI privacy gateway.

The gateway detects and replaces restricted identifiers before any external
model call. It is local-only: it never calls an external PII service. Detectors
are deterministic regular expressions with checksums where a public format
permits one. Stable placeholders are scoped to one matter and can be restored
from a local mapping under access controls.

Pseudonymization is not proof of anonymity. Unique amounts, dates, transactions
and combinations of facts can still identify a client. External use therefore
also obeys the BlackCoat Guard data-category policy and fails closed on hidden
content or residual high-risk patterns.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from .guard import BlackCoatGuard, DataCategory, GuardDecision, Operation


class PrivacyError(ValueError):
    """The input cannot be sanitized safely for the requested operation."""


class PrivacyBlockedError(PrivacyError):
    """The Guard or the gateway refused an external transmission."""


class EntityKind(StrEnum):
    PAN = "pan"
    GSTIN = "gstin"
    AADHAAR = "aadhaar"
    BANK_ACCOUNT = "bank_account"
    IFSC = "ifsc"
    FINANCIAL_IDENTIFIER = "financial_identifier"
    PHONE = "phone"
    EMAIL = "email"
    PERSON_NAME = "person_name"
    BUSINESS_NAME = "business_name"
    ADDRESS = "address"
    HIDDEN_CONTENT = "hidden_content"


@dataclass(frozen=True)
class DetectedEntity:
    kind: EntityKind
    start: int
    end: int
    value: str
    detector: str


@dataclass(frozen=True)
class SanitizedText:
    text: str
    entities: tuple[dict[str, str], ...]
    external_ready: bool
    residual_notes: tuple[str, ...]
    data_category: DataCategory


@dataclass
class InMemoryMappingStore:
    """Test and single-process mapping store. Production uses the database."""

    _forward: dict[tuple[str, str, str], str] = field(default_factory=dict)
    _reverse: dict[tuple[str, str], str] = field(default_factory=dict)

    def get_or_create(
        self,
        matter_id: str,
        kind: str,
        value: str,
        proposed_placeholder: str,
    ) -> str:
        key = (matter_id, kind, value)
        if key in self._forward:
            return self._forward[key]
        self._forward[key] = proposed_placeholder
        self._reverse[(matter_id, proposed_placeholder)] = value
        return proposed_placeholder

    def restore(self, matter_id: str, placeholder: str) -> str | None:
        return self._reverse.get((matter_id, placeholder))


def _fernet(key: str) -> Fernet:
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return Fernet(_b64(digest))


def _b64(raw: bytes) -> bytes:
    import base64

    return base64.urlsafe_b64encode(raw)


class DatabaseMappingStore:
    """Encrypted matter-scoped mapping persisted under database access controls.

    The encryption key is server-side configuration and is never stored with the
    mapping row. Only the exact matter can restore its placeholders. Callers
    must pass an authorized database session.
    """

    def __init__(self, db: Session, key: str) -> None:
        if len(key) < 16:
            raise PrivacyError("privacy mapping key must contain at least 16 characters")
        self._db = db
        self._fernet = _fernet(key)
        self._hmac_key = hashlib.sha256(key.encode("utf-8")).digest()

    def get_or_create(
        self,
        matter_id: str,
        kind: str,
        value: str,
        proposed_placeholder: str,
    ) -> str:
        from .models import PrivacyPlaceholderMapping

        value_hmac = hmac.new(
            self._hmac_key,
            f"{matter_id}|{kind}|{value}".encode(),
            hashlib.sha256,
        ).hexdigest()
        existing = self._db.scalar(
            select(PrivacyPlaceholderMapping).where(
                PrivacyPlaceholderMapping.matter_id == matter_id,
                PrivacyPlaceholderMapping.entity_kind == kind,
                PrivacyPlaceholderMapping.value_hmac == value_hmac,
            )
        )
        if existing is not None:
            return existing.placeholder
        row = PrivacyPlaceholderMapping(
            matter_id=matter_id,
            placeholder=proposed_placeholder,
            entity_kind=kind,
            encrypted_value=self._fernet.encrypt(value.encode("utf-8")).decode("ascii"),
            value_hmac=value_hmac,
        )
        self._db.add(row)
        self._db.flush()
        return proposed_placeholder

    def restore(self, matter_id: str, placeholder: str) -> str | None:
        from .models import PrivacyPlaceholderMapping

        row = self._db.scalar(
            select(PrivacyPlaceholderMapping).where(
                PrivacyPlaceholderMapping.matter_id == matter_id,
                PrivacyPlaceholderMapping.placeholder == placeholder,
            )
        )
        if row is None:
            return None
        try:
            return self._fernet.decrypt(row.encrypted_value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise PrivacyError("mapping row cannot be decrypted") from exc


PAN_RE = re.compile(r"(?i)\b[A-Z]{5}[ -]?[0-9]{4}[ -]?[A-Z]\b")
GSTIN_RE = re.compile(
    r"(?i)\b[0-9]{2}[ -]?[A-Z]{5}[ -]?[0-9]{4}[ -]?[A-Z][ -]?[0-9A-Z]Z[ -]?[0-9A-Z]\b"
)
AADHAAR_RE = re.compile(r"\b[2-9][0-9]{3}[ -]?[0-9]{4}[ -]?[0-9]{4}\b")
IFSC_RE = re.compile(r"(?i)\b[A-Z]{4}0[A-Z0-9]{6}\b")
TAN_RE = re.compile(r"(?i)\b[A-Z]{4}[0-9]{5}[A-Z]\b")
CIN_RE = re.compile(r"(?i)\b[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}\b")
LLPIN_RE = re.compile(r"(?i)\b[A-Z]{3}-[0-9]{4}\b")
EMAIL_RE = re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[ -]?)?(?:[6-9]\d(?:[ -]?\d){8}|0\d{2,4}[ -]?\d{6,8})(?!\d)")
BANK_ACCOUNT_RE = re.compile(
    r"(?i)\b(?:bank\s+)?(?:a/?c|account)\s*(?:no\.?|number|#)?\s*[:=-]?\s*([0-9]{9,18})\b"
)
PERSON_CONTEXT_RE = re.compile(
    r"(?i)\b(?:name|proprietor|authorised\s+signatory|authorized\s+signatory|"
    r"partner|director|karta|assessee|taxpayer)\s*[:=-]\s*"
    r"([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,4})"
)
HONORIFIC_NAME_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|M/s|Shri|Smt|Dr)\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b"
)
BUSINESS_RE = re.compile(
    r"\b(?:M/s\.?\s+)?(?:[A-Z][A-Za-z0-9&.'-]*\s+){0,6}"
    r"(?:Private\s+Limited|Pvt\.?\s+Ltd\.?|Limited|LLP|Enterprises|Traders|"
    r"Industries|Solutions|Associates)\b"
)
ADDRESS_LABEL_RE = re.compile(
    r"(?i)\b(?:residential|registered|business|office|correspondence)?\s*"
    r"address\s*[:=-]\s*([^\n;]{8,240})"
)
ADDRESS_PIN_RE = re.compile(
    r"(?i)\b(?:address|residing\s+at|situated\s+at)\b[^\n]{0,200}?\b[1-9][0-9]{5}\b"
)
INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
HIDDEN_CONTENT_RE = re.compile(
    r"(?i)(<!--|font-size\s*:\s*0(?:px|pt)?\b|display\s*:\s*none\b|"
    r"visibility\s*:\s*hidden\b|<\s*meta\b|data-hidden\s*=|xmp|exif)"
)
LONG_OPAQUE_RE = re.compile(r"\b(?=[A-Za-z0-9_-]{16,}\b)(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]+\b")
DATE_RE = re.compile(r"\b(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.](?:19|20)\d{2}\b")
AMOUNT_RE = re.compile(r"(?:₹|Rs\.?|INR)\s?[0-9][0-9,]*(?:\.[0-9]{1,2})?")


def _valid_aadhaar(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return len(digits) == 12 and digits[0] not in {"0", "1"}


def _mask_overlaps(entities: Iterable[DetectedEntity]) -> list[DetectedEntity]:
    """Keep the longer, higher-priority entity when spans overlap."""
    ordered = sorted(entities, key=lambda item: (item.start, -(item.end - item.start)))
    kept: list[DetectedEntity] = []
    for entity in ordered:
        if kept and entity.start < kept[-1].end:
            continue
        kept.append(entity)
    return kept


def detect_sensitive(text: str) -> list[DetectedEntity]:
    """Detect restricted identifiers using local deterministic rules only."""
    found: list[DetectedEntity] = []
    for detector, kind, pattern in (
        ("gstin", EntityKind.GSTIN, GSTIN_RE),
        ("pan", EntityKind.PAN, PAN_RE),
        ("aadhaar", EntityKind.AADHAAR, AADHAAR_RE),
        ("ifsc", EntityKind.IFSC, IFSC_RE),
        ("tan", EntityKind.FINANCIAL_IDENTIFIER, TAN_RE),
        ("cin", EntityKind.FINANCIAL_IDENTIFIER, CIN_RE),
        ("llpin", EntityKind.FINANCIAL_IDENTIFIER, LLPIN_RE),
    ):
        for match in pattern.finditer(text):
            if kind is EntityKind.AADHAAR and not _valid_aadhaar(match.group(0)):
                continue
            found.append(DetectedEntity(kind, match.start(), match.end(), match.group(0), detector))
    for match in EMAIL_RE.finditer(text):
        found.append(
            DetectedEntity(EntityKind.EMAIL, match.start(), match.end(), match.group(0), "email")
        )
    for match in PHONE_RE.finditer(text):
        found.append(
            DetectedEntity(EntityKind.PHONE, match.start(), match.end(), match.group(0), "phone")
        )
    for match in BANK_ACCOUNT_RE.finditer(text):
        start, end = match.span(1)
        found.append(
            DetectedEntity(EntityKind.BANK_ACCOUNT, start, end, match.group(1), "bank_account")
        )
    for match in PERSON_CONTEXT_RE.finditer(text):
        start, end = match.span(1)
        found.append(
            DetectedEntity(EntityKind.PERSON_NAME, start, end, match.group(1), "person_context")
        )
    for match in HONORIFIC_NAME_RE.finditer(text):
        start, end = match.span(1)
        found.append(
            DetectedEntity(EntityKind.PERSON_NAME, start, end, match.group(1), "honorific_name")
        )
    for match in BUSINESS_RE.finditer(text):
        value = match.group(0).strip()
        if value.casefold() in {"central goods and services tax act", "goods and services tax"}:
            continue
        found.append(
            DetectedEntity(
                EntityKind.BUSINESS_NAME,
                match.start(),
                match.end(),
                value,
                "business_name",
            )
        )
    for match in ADDRESS_LABEL_RE.finditer(text):
        start, end = match.span(1)
        found.append(
            DetectedEntity(EntityKind.ADDRESS, start, end, match.group(1).strip(), "address_label")
        )
    for match in ADDRESS_PIN_RE.finditer(text):
        found.append(
            DetectedEntity(
                EntityKind.ADDRESS,
                match.start(),
                match.end(),
                match.group(0).strip(),
                "address_pin",
            )
        )
    return _mask_overlaps(found)


def detect_hidden_content(text: str) -> list[str]:
    """Return reasons when text carries invisible or hidden-content markers."""
    reasons: list[str] = []
    if INVISIBLE_RE.search(text):
        reasons.append("invisible_unicode")
    if HIDDEN_CONTENT_RE.search(text):
        reasons.append("hidden_markup_or_metadata")
    return reasons


class PrivacyGateway:
    """Fail-closed policy and pseudonymization boundary for external AI."""

    def __init__(
        self,
        secret: str,
        *,
        guard: BlackCoatGuard | None = None,
        store: object | None = None,
    ) -> None:
        if len(secret) < 16:
            raise PrivacyError("privacy secret must contain at least 16 characters")
        self._secret = secret.encode("utf-8")
        self.guard = guard or BlackCoatGuard()
        self.store = store

    def _placeholder(self, matter_id: str, kind: EntityKind, value: str) -> str:
        digest = (
            hmac.new(
                self._secret,
                f"{matter_id}|{kind.value}|{value.casefold()}".encode(),
                hashlib.sha256,
            )
            .hexdigest()[:10]
            .upper()
        )
        prefix = {
            EntityKind.PAN: "PAN",
            EntityKind.GSTIN: "GSTIN",
            EntityKind.AADHAAR: "AADHAAR",
            EntityKind.BANK_ACCOUNT: "BANK",
            EntityKind.IFSC: "IFSC",
            EntityKind.FINANCIAL_IDENTIFIER: "FID",
            EntityKind.PHONE: "PHONE",
            EntityKind.EMAIL: "EMAIL",
            EntityKind.PERSON_NAME: "PERSON",
            EntityKind.BUSINESS_NAME: "BUSINESS",
            EntityKind.ADDRESS: "ADDRESS",
            EntityKind.HIDDEN_CONTENT: "HIDDEN",
        }[kind]
        return f"[{prefix}_{digest}]"

    def sanitize(
        self,
        text: str,
        *,
        matter_id: str,
        data_category: DataCategory = DataCategory.CONFIDENTIAL_CLIENT,
    ) -> SanitizedText:
        if not isinstance(text, str):
            raise PrivacyError("text must be a string")
        if not matter_id.strip() or len(matter_id) > 128:
            raise PrivacyError("matter_id must contain 1 to 128 characters")
        hidden = detect_hidden_content(text)
        if hidden:
            raise PrivacyBlockedError(
                "hidden or invisible content detected; external sanitization refused: "
                + ", ".join(hidden)
            )
        normalized = unicodedata.normalize("NFKC", text)
        if normalized != text:
            normalized_hidden = detect_hidden_content(normalized)
            normalized_entities = detect_sensitive(normalized)
            if normalized_entities:
                raise PrivacyBlockedError(
                    "Unicode-normalized text contains a restricted identifier; "
                    "submit plain normalized text so it can be sanitized deterministically"
                )
            if normalized_hidden:
                raise PrivacyBlockedError(
                    "Unicode-normalized text contains hidden content; external call refused"
                )
        entities = detect_sensitive(text)
        pieces: list[str] = []
        cursor = 0
        summaries: list[dict[str, str]] = []
        for entity in entities:
            pieces.append(text[cursor : entity.start])
            placeholder = self._placeholder(matter_id, entity.kind, entity.value)
            if self.store is not None:
                placeholder = self.store.get_or_create(  # type: ignore[attr-defined]
                    matter_id,
                    entity.kind.value,
                    entity.value,
                    placeholder,
                )
            pieces.append(placeholder)
            summaries.append(
                {
                    "kind": entity.kind.value,
                    "placeholder": placeholder,
                    "detector": entity.detector,
                }
            )
            cursor = entity.end
        pieces.append(text[cursor:])
        sanitized = "".join(pieces)

        without_placeholders = re.sub(r"\[[A-Z]+_[0-9A-F]{10}\]", " ", sanitized)
        opaque = [match.group(0) for match in LONG_OPAQUE_RE.finditer(without_placeholders)]
        if opaque:
            raise PrivacyBlockedError(
                "unclassified long identifier remains after sanitization; fail closed"
            )
        residual: list[str] = []
        if sanitized != text:
            residual.append(
                "Pseudonymization is not anonymity: unique amounts, dates, transactions and "
                "fact combinations can still identify a person."
            )
        if AMOUNT_RE.search(sanitized):
            residual.append("Unique financial amounts may remain identifying.")
        if DATE_RE.search(sanitized):
            residual.append("Unique dates may remain identifying.")
        return SanitizedText(
            text=sanitized,
            entities=tuple(summaries),
            external_ready=not opaque,
            residual_notes=tuple(residual),
            data_category=data_category,
        )

    def restore(
        self,
        text: str,
        *,
        matter_id: str,
        store: object | None = None,
        strict: bool = False,
    ) -> str:
        active = store or self.store
        if active is None:
            raise PrivacyError("no local mapping store is available for restoration")
        if not matter_id.strip():
            raise PrivacyError("matter_id is required for restoration")
        placeholders = sorted(
            {match.group(0) for match in re.finditer(r"\[[A-Z]+_[0-9A-F]{10}\]", text)}
        )
        restored = text
        unresolved: list[str] = []
        for placeholder in placeholders:
            value = active.restore(matter_id, placeholder)  # type: ignore[attr-defined]
            if value is None:
                unresolved.append(placeholder)
                continue
            restored = restored.replace(placeholder, value)
        if strict and unresolved:
            raise PrivacyBlockedError(
                "model output contained a placeholder not owned by this matter"
            )
        return restored

    def external_decision(
        self,
        *,
        operation: Operation,
        data_category: DataCategory,
        text: str,
        matter_id: str,
        approved_anonymized_external: bool = False,
    ) -> tuple[GuardDecision, SanitizedText | None]:
        """Authorize and sanitize one external call. Never calls the network."""
        guard_decision = self.guard.decide(
            operation,
            data_category,
            approved_anonymized_external=approved_anonymized_external,
        )
        if not guard_decision.allowed:
            raise PrivacyBlockedError(f"{guard_decision.code}: {guard_decision.reason}")
        sanitized = self.sanitize(text, matter_id=matter_id, data_category=data_category)
        if data_category is DataCategory.PUBLIC_LEGAL and sanitized.entities:
            # Public legal material should not carry personal identifiers. Do
            # not silently accept a mixed public/confidential document.
            raise PrivacyBlockedError(
                "public legal material contains identifying content; external call refused"
            )
        if (
            data_category
            in {
                DataCategory.PUBLIC_LEGAL,
                DataCategory.SYNTHETIC,
            }
            and sanitized.entities
        ):
            # Synthetic fixtures can be sanitized; residual identifiers fail closed.
            residual_text = sanitized.text
            if detect_sensitive(residual_text):
                raise PrivacyBlockedError("sensitive identifiers remain after sanitization")
        return guard_decision, sanitized
