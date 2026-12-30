"""Governed acquisition of judicial decisions.

The pipeline preserves the original PDF, verifies its SHA-256 digest, extracts
paragraphs with page anchors, records source provenance and places the
decision in the professional review queue. Import never approves an authority.
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import re
import socket
import time
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

import pdfplumber
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .config import get_settings
from .extract import is_pdf
from .models import (
    AuditEvent,
    JudicialDecision,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    UserRole,
)
from .scan import ScannerUnavailableError, build_scanner
from .storage import Storage, get_storage

router = APIRouter(prefix="/legal/judgments", tags=["judgments"])
StorageDependency = Annotated[Storage, Depends(get_storage)]

MAX_JUDGMENT_PAGES = 400
MAX_ACQUISITION_BYTES = 15 * 1024 * 1024
OFFICIAL_COURT_HOSTS = frozenset(
    {
        "allahabadhighcourt.in",
        "www.allahabadhighcourt.in",
        "sci.gov.in",
        "www.sci.gov.in",
        "indiacode.nic.in",
        "www.indiacode.nic.in",
        "gst.gov.in",
        "www.gst.gov.in",
        "cbic.gov.in",
        "www.cbic.gov.in",
        "taxinformation.cbic.gov.in",
        "itat.gov.in",
        "www.itat.gov.in",
        "incometax.gov.in",
        "www.incometax.gov.in",
        "incometaxindia.gov.in",
        "www.incometaxindia.gov.in",
    }
)

TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "gst_reconciliation": (
        "gstr-1",
        "gstr-3b",
        "gstr-9",
        "gstr-2a",
        "gstr-2b",
        "reconciliation",
        "mismatch",
        "discrepancy",
    ),
    "clerical_return_error": ("clerical error", "clerical mistake", "typographical error"),
    "supplier_default": (
        "supplier default",
        "defaulting supplier",
        "supplier has not paid",
        "bogus supplier",
    ),
    "itc_eligibility": ("input tax credit", "section 16", "eligible credit"),
    "supplier_amendment": ("amendment", "amended return", "form gstr-1a"),
    "blocked_credit": ("blocked credit", "section 17(5)"),
    "eway_bill": ("e-way bill", "e way bill", "section 129", "section 68"),
    "natural_justice": ("natural justice", "opportunity of hearing", "audi alteram partem"),
    "limitation": ("limitation", "time-barred", "time barred", "section 107"),
    "condonation_of_delay": ("condonation of delay", "condone the delay", "sufficient cause"),
    "notice_validity": (
        "show cause notice",
        "notice jurisdiction",
        "invalid notice",
        "defective notice",
    ),
    "reassessment_validity": ("reassessment", "section 147", "section 148", "reason to believe"),
    "ex_parte_assessment": ("ex parte", "ex-parte", "opportunity of hearing", "section 144"),
    "unexplained_banking": (
        "unexplained cash credit",
        "unexplained bank",
        "section 68",
        "section 69a",
    ),
    "rectification": ("rectification", "section 154", "mistake apparent from the record"),
    "penalty_distinction": ("penalty", "section 270a", "section 271", "tax and penalty"),
    "recovery_stay_hardship": (
        "stay of recovery",
        "pre-deposit",
        "financial hardship",
        "undue hardship",
    ),
    "input_tax_credit_mismatch": (
        "itc mismatch",
        "gstr-2a mismatch",
        "gstr-2b mismatch",
        "supplier non-compliance",
    ),
}

SECTION_PATTERN = re.compile(
    r"\b(?:Section|Sec\.?|S\.)\s*(\d{1,3}[A-Z]?(?:\([^)]{1,12}\))?)"
    r"(?:\s+(?:of\s+)?(?:the\s+)?"
    r"((?:CGST|IGST|SGST|UTGST|GST|Central Goods and Services Tax|"
    r"Integrated Goods and Services Tax|State Goods and Services Tax)"
    r"[A-Za-z0-9(),. ]{0,60}))?",
    re.IGNORECASE,
)
RULE_PATTERN = re.compile(
    r"\bRule\s+(\d{1,3}[A-Z]?(?:\([^)]{1,12}\))?)\s+of\s+the\s+"
    r"([A-Za-z0-9(),. -]{0,80}(?:Rules|Regulations)[A-Za-z0-9(),. -]{0,20})",
    re.IGNORECASE,
)
NEUTRAL_CITATION = re.compile(r"\b(?:20\d{2})[-:/][A-Z]{2,10}[-:/]\d{1,7}\b")
AIR_CITATION = re.compile(r"\bAIR\s+20\d{2}\s+[A-Z]{2,6}\s+\d{1,6}\b")
DATE_PATTERN = re.compile(
    r"(?:date\s+of\s+(?:judgment|decision|order)|decided\s+on|pronounced\s+on)"
    r"\s*[:\-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})",
    re.IGNORECASE,
)
BENCH_PATTERN = re.compile(
    r"(?:bench|coram)\s*[:\-]\s*([^\n]{3,200})",
    re.IGNORECASE,
)


class JudgmentIngestError(RuntimeError):
    pass


class JudgmentPassage(BaseModel):
    page_number: int
    paragraph_number: int
    anchor: str
    text: str
    text_sha256: str


class JudgmentExtraction(BaseModel):
    paragraphs: list[JudgmentPassage]
    suggested_citation: str = ""
    suggested_judgment_date: str | None = None
    suggested_bench: str = ""
    statutory_provisions: list[str]
    topic_candidates: list[str]
    warnings: list[str]


class JudgmentImportResult(BaseModel):
    source_id: str
    source_version_id: str
    decision_id: str
    case_name: str
    court: str
    sha256: str
    acquisition_method: str
    paragraph_count: int
    review_state: str = "pending"
    review_required: bool = True
    professionally_approved: bool = False
    statutory_provisions: list[str]
    topic_candidates: list[str]
    warnings: list[str]
    malware_scan_state: str = "pending"
    quarantine_required: bool = True


class OfficialFetchRequest(BaseModel):
    url: str = Field(min_length=10, max_length=1000)
    case_name: str = Field(min_length=3, max_length=400)
    court: str = Field(min_length=2, max_length=200)
    bench: str = Field(default="", max_length=300)
    judgment_date: str | None = Field(default=None, max_length=40)
    citation: str = Field(default="", max_length=400)
    jurisdiction: str = Field(default="", max_length=120)


class ReviewQueueEntry(BaseModel):
    decision_id: str
    source_id: str
    source_version_id: str
    case_name: str
    court: str
    bench: str
    judgment_date: datetime | None
    citation: str
    sha256: str
    acquisition_method: str
    source_url: str
    review_state: str
    paragraph_count: int
    statutory_provisions: list[str]
    topic_candidates: list[str]
    quarantined: bool = False


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _page_paragraphs(text: str) -> list[str]:
    """Split one page into paragraphs without dropping any extracted text."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    paragraphs: list[str] = []
    current: list[str] = []
    for line in lines:
        if not line.strip():
            if current:
                paragraphs.append("\n".join(current))
                current = []
            continue
        if current and re.match(r"^\s*\d{1,3}[.)]\s+", line):
            paragraphs.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        paragraphs.append("\n".join(current))
    return [paragraph for paragraph in paragraphs if paragraph.strip()]


def _provisions(text: str) -> list[str]:
    found: list[str] = []
    for match in SECTION_PATTERN.finditer(text):
        number = match.group(1)
        suffix = (match.group(2) or "").strip(" ,.;")
        label = f"Section {number}" + (f" of the {suffix}" if suffix else "")
        if label not in found:
            found.append(label)
    for match in RULE_PATTERN.finditer(text):
        label = f"Rule {match.group(1)} of the {match.group(2).strip(' ,.;')}"
        if label not in found:
            found.append(label)
    return found[:30]


def _topics(text: str) -> list[str]:
    lowered = text.casefold()
    return [
        topic
        for topic, keywords in TOPIC_KEYWORDS.items()
        if any(keyword in lowered for keyword in keywords)
    ]


def extract_judgment(data: bytes, *, max_pages: int = MAX_JUDGMENT_PAGES) -> JudgmentExtraction:
    """Extract page-anchored paragraphs and deterministic metadata suggestions."""
    if not is_pdf(data):
        raise JudgmentIngestError("Source is not a PDF")
    paragraphs: list[JudgmentPassage] = []
    warnings: list[str] = []
    page_texts: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > max_pages:
                raise JudgmentIngestError("Judgment exceeds the page limit")
            for page in pdf.pages:
                text = page.extract_text() or ""
                if not text.strip():
                    continue
                page_texts.append(text)
                for number, paragraph in enumerate(_page_paragraphs(text), start=1):
                    paragraphs.append(
                        JudgmentPassage(
                            page_number=page.page_number,
                            paragraph_number=number,
                            anchor=f"para:{page.page_number}:{number}",
                            text=paragraph,
                            text_sha256=_sha256(paragraph.encode()),
                        )
                    )
    except JudgmentIngestError:
        raise
    except Exception as exc:
        raise JudgmentIngestError("Judgment text extraction failed") from exc
    if not paragraphs:
        raise JudgmentIngestError(
            "No extractable text found; run OCR and review the scanned judgment manually"
        )
    full_text = "\n".join(page_texts)
    citation_match = NEUTRAL_CITATION.search(full_text) or AIR_CITATION.search(full_text)
    date_match = DATE_PATTERN.search(full_text)
    bench_match = BENCH_PATTERN.search(full_text)
    suggested_date: str | None = None
    if date_match:
        parsed = _parse_date(date_match.group(1))
        suggested_date = parsed.isoformat() if parsed else None
    provisions = _provisions(full_text)
    if not provisions:
        warnings.append("No statutory provision pattern recognised; reviewer must confirm.")
    if not suggested_date:
        warnings.append("Judgment date not recognised; reviewer must confirm from the PDF.")
    return JudgmentExtraction(
        paragraphs=paragraphs,
        suggested_citation=citation_match.group(0) if citation_match else "",
        suggested_judgment_date=suggested_date,
        suggested_bench=bench_match.group(1).strip() if bench_match else "",
        statutory_provisions=provisions,
        topic_candidates=_topics(full_text),
        warnings=warnings,
    )


def _parse_date(value: str) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        pass
    for pattern in ("%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None


def _to_datetime(value: date | None) -> datetime | None:
    if value is None:
        return None
    return datetime(value.year, value.month, value.day, tzinfo=UTC)


def _audit(
    db: DbDependency,
    user: CurrentUser,
    event_type: str,
    subject_id: str,
    detail: dict[str, object],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            subject_type="judicial_decision",
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":"), default=str),
        )
    )


def _require_reviewer(user: CurrentUser) -> None:
    if str(user.role) not in (UserRole.ADMIN, "legal_reviewer"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Legal reviewer or admin role required to import judgments",
        )


def _citation_key(case_name: str, court: str, citation: str) -> str:
    basis = (
        f"{case_name.strip().casefold()}|{court.strip().casefold()}|{citation.strip().casefold()}"
    )
    return hashlib.sha256(basis.encode()).hexdigest()[:64]


def _import_pdf(
    db: DbDependency,
    user: CurrentUser,
    storage: Storage,
    data: bytes,
    *,
    case_name: str,
    court: str,
    bench: str,
    judgment_date: date | None,
    citation: str,
    jurisdiction: str,
    source_url: str,
    acquisition_method: str,
    max_pages: int = MAX_JUDGMENT_PAGES,
) -> tuple[JudgmentImportResult, str, str]:
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "File is empty")
    if len(data) > MAX_ACQUISITION_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Judgment PDF is too large")
    if not is_pdf(data):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only PDF judgment files are accepted"
        )
    # Malware scanning fails closed when ClamAV is configured. In development
    # without a scanner the file stays quarantined for professional review only
    # and is never exposed as an approved authority.
    settings = get_settings()
    scanner = build_scanner(settings)
    scan_state = "clean"
    try:
        verdict = scanner.scan(data)
        if not verdict.clean:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Malware detected in the judgment PDF; the file was quarantined and rejected",
            )
    except ScannerUnavailableError as exc:
        if settings.malware_scan_backend == "clamav":
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Malware scanner is unavailable; the file stays quarantined",
            ) from exc
        scan_state = "quarantined_scanner_unavailable"
    sha256 = _sha256(data)
    duplicate_version = db.scalar(
        select(LegalSourceVersion).where(LegalSourceVersion.sha256 == sha256)
    )
    if duplicate_version is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "message": "Duplicate judgment PDF: identical SHA-256 already preserved",
                "existing_source_id": duplicate_version.source_id,
                "existing_version_id": duplicate_version.id,
                "sha256": sha256,
            },
        )
    duplicate_decision = db.scalar(
        select(JudicialDecision).where(
            JudicialDecision.case_name == case_name.strip(),
            JudicialDecision.court == court.strip(),
        )
    )
    if duplicate_decision is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "message": "A decision with this case name and court already exists",
                "existing_decision_id": duplicate_decision.id,
                "existing_source_id": duplicate_decision.source_id,
            },
        )
    try:
        extraction = extract_judgment(data, max_pages=max_pages)
    except JudgmentIngestError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    scanned_clean = scan_state == "clean"
    verification_state = "source_authentic" if scanned_clean else "quarantined_scanner_unavailable"
    source = LegalSource(
        source_key=f"judgment:{_citation_key(case_name, court, citation)[:24]}",
        source_type="judgment",
        title=case_name.strip(),
        short_title=case_name.strip()[:240],
        issuing_authority=court.strip(),
        jurisdiction=jurisdiction.strip(),
        citation=citation.strip(),
        citation_key=_citation_key(case_name, court, citation),
        canonical_url=source_url.strip(),
        license_status="official_public_document" if source_url.strip() else "manual_upload",
        reuse_allowed=False,
        verification_state=verification_state,
    )
    db.add(source)
    db.flush()
    version = LegalSourceVersion(
        source_id=source.id,
        version_label=f"judgment-{sha256[:16]}",
        sha256=sha256,
        media_type="application/pdf",
        byte_size=len(data),
        source_url=source_url.strip(),
        acquisition_method=acquisition_method,
        verification_state=verification_state,
        professional_review_state="pending",
        version_status="current",
    )
    db.add(version)
    db.flush()
    decision = JudicialDecision(
        source_id=source.id,
        source_version_id=version.id,
        case_name=case_name.strip(),
        court=court.strip(),
        bench=bench.strip(),
        judgment_date=_to_datetime(judgment_date),
        citation=citation.strip(),
        jurisdiction=jurisdiction.strip(),
        synthetic=False,
        verification_state=verification_state,
        professional_review_state="pending",
        created_by_id=user.id,
    )
    db.add(decision)
    db.flush()
    for paragraph in extraction.paragraphs:
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=paragraph.page_number,
                paragraph_number=paragraph.paragraph_number,
                anchor=paragraph.anchor,
                citation=(
                    f"{citation.strip()}, para {paragraph.paragraph_number}"
                    if citation.strip()
                    else extraction.suggested_citation
                ),
                text=paragraph.text,
                char_count=len(paragraph.text),
                text_sha256=paragraph.text_sha256,
                source_verified=False,
                source_authenticated=scanned_clean,
                extraction_state="machine_extracted",
                kind="paragraph",
                review_state="pending",
                professional_reviewed=False,
            )
        )
    key = f"legal/judgments/{source.id}/{version.id}/original.pdf"
    try:
        storage.put(key, data)
        version.storage_key = key
        _audit(
            db,
            user,
            "judgment.imported",
            decision.id,
            {
                "sha256": sha256,
                "case_name": case_name.strip(),
                "court": court.strip(),
                "acquisition_method": acquisition_method,
                "source_url": source_url.strip(),
                "paragraph_count": len(extraction.paragraphs),
                "statutory_provisions": extraction.statutory_provisions,
                "topic_candidates": extraction.topic_candidates,
                "review_state": "pending",
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        if storage.exists(key):
            storage.delete(key)
        raise
    result = JudgmentImportResult(
        source_id=source.id,
        source_version_id=version.id,
        decision_id=decision.id,
        case_name=decision.case_name,
        court=decision.court,
        sha256=sha256,
        acquisition_method=acquisition_method,
        paragraph_count=len(extraction.paragraphs),
        statutory_provisions=extraction.statutory_provisions,
        topic_candidates=extraction.topic_candidates,
        warnings=extraction.warnings
        + (
            [
                "Malware scanner is not configured; the file stays quarantined and "
                "unreviewed until a clean scan and professional approval exist."
            ]
            if scan_state != "clean"
            else []
        ),
        malware_scan_state=scan_state,
        quarantine_required=scan_state != "clean",
    )
    return result, extraction.suggested_citation, extraction.suggested_bench


@router.post("/import", response_model=JudgmentImportResult, status_code=status.HTTP_201_CREATED)
def import_judgment(
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
    storage: StorageDependency,
    file: Annotated[UploadFile, File()],
    case_name: Annotated[str, Form(min_length=3, max_length=400)],
    court: Annotated[str, Form(min_length=2, max_length=200)],
    bench: Annotated[str, Form(max_length=300)] = "",
    judgment_date: Annotated[str | None, Form(max_length=40)] = None,
    citation: Annotated[str, Form(max_length=400)] = "",
    jurisdiction: Annotated[str, Form(max_length=120)] = "India",
    source_url: Annotated[str, Form(max_length=1000)] = "",
    acquisition_method: Annotated[
        Literal["manual_upload", "official_download"], Form()
    ] = "manual_upload",
) -> JudgmentImportResult:
    _require_reviewer(user)
    parsed_date = _parse_date(judgment_date or "")
    if judgment_date and parsed_date is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "judgment_date must be ISO (YYYY-MM-DD) or DD-MM-YYYY",
        )
    data = file.file.read(MAX_ACQUISITION_BYTES + 1)
    result, _, _ = _import_pdf(
        db,
        user,
        storage,
        data,
        case_name=case_name,
        court=court,
        bench=bench,
        judgment_date=parsed_date,
        citation=citation,
        jurisdiction=jurisdiction,
        source_url=source_url,
        acquisition_method=acquisition_method,
    )
    return result


def _validate_official_url(url: str, allowed_hosts: frozenset[str]) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Only HTTPS official repository URLs are allowed")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port in official repository URL") from exc
    if port not in (None, 443):
        raise ValueError("Only HTTPS port 443 is allowed for official repository URLs")
    host = (parsed.hostname or "").casefold()
    if host not in allowed_hosts:
        raise ValueError(f"Host {host or '(missing)'} is not in the official repository allowlist")
    if parsed.username or parsed.password:
        raise ValueError("Credentials in source URLs are not accepted")
    return host


def _resolve_host(host: str) -> list[str]:
    """Resolve a hostname to IP addresses for SSRF destination checks."""
    infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def _validate_resolved_addresses(host: str, resolver: object | None = None) -> None:
    resolve = resolver or _resolve_host
    try:
        addresses = resolve(host)  # type: ignore[operator]
    except OSError as exc:
        raise ValueError("Official host could not be resolved") from exc
    if not addresses:
        raise ValueError("Official host resolved to no address")
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global:
            raise ValueError("Official host resolves to a non-public address; request blocked")


class _ValidatedRedirectHandler(HTTPRedirectHandler):
    """Validate each redirect destination before urllib connects to it."""

    def __init__(self, allowed_hosts: frozenset[str], resolver: object | None = None) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts
        self._resolver = resolver

    def redirect_request(  # type: ignore[no-untyped-def]
        self, req, fp, code, msg, headers, newurl
    ):
        host = _validate_official_url(newurl, self._allowed_hosts)
        _validate_resolved_addresses(host, self._resolver)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_request(request: Request, timeout: float, handler: object) -> object:
    return build_opener(handler).open(request, timeout=timeout)  # type: ignore[arg-type]


def fetch_official_pdf(
    url: str,
    *,
    allowed_hosts: frozenset[str] = OFFICIAL_COURT_HOSTS,
    timeout: float = 15.0,
    retries: int = 2,
    max_bytes: int = MAX_ACQUISITION_BYTES,
    resolver: object | None = None,
) -> bytes:
    """Download an official judgment with bounded timeout, retries and size."""
    host = _validate_official_url(url, allowed_hosts)
    _validate_resolved_addresses(host, resolver)
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            request = Request(  # noqa: S310 - scheme and allowlist checked above
                url,
                headers={"User-Agent": "BlackCoat-Legal-Acquisition/1.0"},
                method="GET",
            )
            handler = _ValidatedRedirectHandler(allowed_hosts, resolver)
            with _open_request(request, timeout, handler) as response:  # type: ignore[attr-defined]
                final_url = response.geturl()
                final_host = _validate_official_url(final_url, allowed_hosts)
                _validate_resolved_addresses(final_host, resolver)
                length_header = response.headers.get("Content-Length")
                if length_header and int(length_header) > max_bytes:
                    raise ValueError("Official judgment PDF exceeds the size limit")
                data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("Official judgment PDF exceeds the size limit")
            if not is_pdf(data):
                raise ValueError("Official response is not a PDF judgment")
            return data
        except ValueError:
            raise
        except Exception as exc:  # network failures retry, then fail closed
            last_error = exc
            if attempt < retries:
                time.sleep(min(0.5 * (attempt + 1), 2.0))
    raise JudgmentIngestError(
        f"Official source could not be reached after {retries + 1} attempts: {last_error}"
    )


@router.post(
    "/fetch-official",
    response_model=JudgmentImportResult,
    status_code=status.HTTP_201_CREATED,
)
def fetch_official_judgment(
    payload: OfficialFetchRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
    storage: StorageDependency,
) -> JudgmentImportResult:
    _require_reviewer(user)
    parsed_date = _parse_date(payload.judgment_date or "")
    if payload.judgment_date and parsed_date is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "judgment_date format is not recognised"
        )
    try:
        data = fetch_official_pdf(payload.url, resolver=_resolve_host)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except JudgmentIngestError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    result, _, _ = _import_pdf(
        db,
        user,
        storage,
        data,
        case_name=payload.case_name,
        court=payload.court,
        bench=payload.bench,
        judgment_date=parsed_date,
        citation=payload.citation,
        jurisdiction=payload.jurisdiction,
        source_url=payload.url,
        acquisition_method="official_download",
    )
    return result


@router.get("/review-queue", response_model=list[ReviewQueueEntry])
def judgment_review_queue(
    db: DbDependency, user: CurrentUser, _csrf: CsrfProtection | None = None
) -> list[ReviewQueueEntry]:
    del _csrf
    _require_reviewer(user)
    rows = db.scalars(
        select(JudicialDecision)
        .where(JudicialDecision.professional_review_state == "pending")
        .order_by(JudicialDecision.created_at.desc())
    ).all()
    entries: list[ReviewQueueEntry] = []
    for row in rows:
        version = db.get(LegalSourceVersion, row.source_version_id)
        passages = db.scalars(
            select(LegalPassage)
            .where(LegalPassage.source_version_id == row.source_version_id)
            .order_by(LegalPassage.page_number, LegalPassage.paragraph_number)
        ).all()
        full_text = "\n".join(passage.text for passage in passages)
        entries.append(
            ReviewQueueEntry(
                decision_id=row.id,
                source_id=row.source_id,
                source_version_id=row.source_version_id,
                case_name=row.case_name,
                court=row.court,
                bench=row.bench,
                judgment_date=row.judgment_date,
                citation=row.citation,
                sha256=version.sha256 if version else "",
                acquisition_method=version.acquisition_method if version else "",
                source_url=version.source_url if version else "",
                review_state=row.professional_review_state,
                paragraph_count=len(passages),
                statutory_provisions=_provisions(full_text),
                topic_candidates=_topics(full_text),
                quarantined=(
                    version is not None
                    and version.verification_state
                    not in ("source_authentic", "professionally_verified")
                ),
            )
        )
    return entries
