"""Secure Word and PDF export for governed drafts and annexure indexes.

Exports preserve professional formatting, statements of facts, grounds,
preliminary objections, written submissions, prayers, evidence references,
chronology, annexure numbering and draft versus approved status.

Every unapproved or invalidated revision carries a visible internal-preview
banner. Approved export is possible only after the existing advocate approval
boundary has approved that exact revision and the source record is still
current. No portal filing or sending happens here.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import UTC, datetime
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .drafting import current_snapshot
from .matters import require_matter_access
from .models import (
    AuditEvent,
    DraftDocument,
    DraftParagraph,
    DraftRevision,
    EvidenceBundle,
    EvidenceBundleItem,
    Matter,
)
from .permissions import MatterAction
from .verification_integration import verify_draft_revision

router = APIRouter(prefix="/matters/{matter_id}/exports", tags=["governed-export"])

ExportFormat = Literal["docx", "pdf"]
ExportStatus = Literal["preview", "approved"]

PREVIEW_BANNER = "UNAPPROVED INTERNAL PREVIEW - NOT FOR FILING"
APPROVED_BANNER = "PROFESSIONALLY APPROVED DRAFT - EXPORT CONTROLLED"


class DraftExportRequest(BaseModel):
    draft_id: str = Field(min_length=1, max_length=36)
    revision_id: str = Field(min_length=1, max_length=36)
    format: ExportFormat = "docx"
    status: ExportStatus = "preview"


class AnnexureExportRequest(BaseModel):
    format: ExportFormat = "docx"
    status: ExportStatus = "preview"
    bundle_ids: list[str] = Field(default_factory=list, max_length=200)


def _audit(db, user, matter_id, event_type, subject_id, detail) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type="governed_export",
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
        )
    )


def _xml(text: str) -> str:
    return escape(text or "")


def _word_document(title: str, blocks: list[tuple[str, str]], banner: str) -> bytes:
    """Build a minimal, valid .docx without external document libraries."""

    paragraphs: list[str] = []
    paragraphs.append(
        '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/></w:rPr>'
        f"<w:t>{_xml(banner)}</w:t></w:r></w:p>"
    )
    paragraphs.append(
        '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/><w:sz w:val="36"/></w:rPr>'
        f"<w:t>{_xml(title)}</w:t></w:r></w:p>"
    )
    for heading, body in blocks:
        if heading:
            paragraphs.append(
                f"<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{_xml(heading)}</w:t></w:r></w:p>"
            )
        for line in (body or "").splitlines():
            paragraphs.append(f'<w:p><w:r><w:t xml:space="preserve">{_xml(line)}</w:t></w:r></w:p>')
        if not body:
            paragraphs.append("<w:p><w:r><w:t/></w:r></w:p>")
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + "".join(paragraphs) + "<w:sectPr/></w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document_xml)
    return buffer.getvalue()


def _pdf_escape(text: str) -> str:
    cleaned = re.sub(r"[^\x20-\x7e]", "?", text or "")
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_document(title: str, blocks: list[tuple[str, str]], banner: str) -> bytes:
    """Build a small valid PDF with wrapped text, no external library."""

    lines: list[str] = [banner, "", title, ""]
    for heading, body in blocks:
        if heading:
            lines.append(heading.upper())
        for raw in (body or "").splitlines() or [""]:
            while len(raw) > 92:
                cut = raw.rfind(" ", 0, 92)
                if cut < 40:
                    cut = 92
                lines.append(raw[:cut])
                raw = raw[cut:].lstrip()
            lines.append(raw)
        lines.append("")
    pages = [lines[i : i + 48] for i in range(0, len(lines), 48)] or [[""]]
    objects: list[str] = []
    page_object_ids: list[int] = []
    font_id = 3
    objects.append("<< /Type /Catalog /Pages 2 0 R >>")
    objects.append("")  # pages placeholder at object 2
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    next_id = 4
    for page_lines in pages:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_object_ids.append(page_id)
        text_commands = ["BT", "/F1 11 Tf", "50 790 Td", "14 TL"]
        for line in page_lines:
            text_commands.append(f"({_pdf_escape(line)}) Tj")
            text_commands.append("T*")
        text_commands.append("ET")
        stream = "\n".join(text_commands).encode("latin-1", "replace")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n" + stream.decode("latin-1") + "\nendstream"
        )
    kids = " ".join(f"{page_id} 0 R" for page_id in page_object_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_object_ids)} >>"
    output = "%PDF-1.4\n"
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(output.encode("latin-1")))
        output += f"{index} 0 obj\n{body}\nendobj\n"
    xref_pos = len(output.encode("latin-1"))
    output += f"xref\n0 {len(objects) + 1}\n"
    output += "0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += f"{offset:010d} 00000 n \n"
    output += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    return output.encode("latin-1")


def _render(
    format: ExportFormat, title: str, blocks: list[tuple[str, str]], banner: str
) -> tuple[bytes, str]:
    if format == "docx":
        return (
            _word_document(title, blocks, banner),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    return _pdf_document(title, blocks, banner), "application/pdf"


def _filename(title: str, format: ExportFormat, status: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title).strip("-").lower() or "export"
    return f"{slug}-{status}.{format}"


def _draft_blocks(
    db, matter_id: str, revision: DraftRevision, paragraphs: list[DraftParagraph]
) -> list[tuple[str, str]]:
    matter = db.get(Matter, matter_id)
    blocks: list[tuple[str, str]] = [
        ("Matter", f"{matter.reference if matter else ''} - {matter.title if matter else ''}"),
        (
            "Status",
            (
                f"Revision {revision.revision_number} status: {revision.status}. "
                f"Content SHA-256: {revision.content_sha256}."
            ),
        ),
    ]
    section_order: list[str] = []
    grouped: dict[str, list[DraftParagraph]] = {}
    for paragraph in paragraphs:
        key = paragraph.section_title or paragraph.section_key
        if key not in grouped:
            grouped[key] = []
            section_order.append(key)
        grouped[key].append(paragraph)
    for section in section_order:
        rows = grouped[section]
        lines: list[str] = []
        for paragraph in rows:
            if paragraph.heading:
                lines.append(paragraph.heading)
            lines.append(paragraph.text)
            refs: list[str] = []
            finding_ids = json.loads(paragraph.finding_ids_json or "[]")
            evidence_links = json.loads(paragraph.evidence_links_json or "[]")
            authority_ids = json.loads(paragraph.authority_link_ids_json or "[]")
            if finding_ids:
                refs.append("Findings: " + ", ".join(str(item) for item in finding_ids))
            if evidence_links:
                refs.append("Evidence: " + json.dumps(evidence_links, sort_keys=True))
            if authority_ids:
                refs.append("Authorities: " + ", ".join(str(item) for item in authority_ids))
            if refs:
                lines.append("[" + " | ".join(refs) + "]")
            if paragraph.blocked:
                lines.append("[BLOCKED PARAGRAPH - ADVOCATE RESOLUTION REQUIRED]")
            lines.append("")
        blocks.append((section, "\n".join(lines).strip()))
    # Chronology and annexure numbering from governed evidence bundles.
    bundles = db.scalars(
        select(EvidenceBundle)
        .where(EvidenceBundle.matter_id == matter_id)
        .order_by(EvidenceBundle.created_at, EvidenceBundle.id)
    ).all()
    chronology: list[str] = []
    annexures: list[str] = []
    for bundle in bundles:
        reference = getattr(bundle, "annexure_reference", None) or bundle.title
        annexures.append(f"{reference}: {bundle.title} ({bundle.reviewer_decision})")
        items = db.scalars(
            select(EvidenceBundleItem)
            .where(EvidenceBundleItem.bundle_id == bundle.id)
            .order_by(EvidenceBundleItem.occurred_on, EvidenceBundleItem.sequence)
        ).all()
        for index, item in enumerate(items, start=1):
            happened = item.occurred_on.date().isoformat()
            chronology.append(f"{happened} - {bundle.title} item {index}: {item.item_type}")
    if chronology:
        blocks.append(("Chronology", "\n".join(sorted(chronology))))
    if annexures:
        blocks.append(("Annexure index", "\n".join(annexures)))
    return blocks


@router.post("/draft")
def export_draft(
    matter_id: str,
    payload: DraftExportRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> Response:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    draft = db.scalar(
        select(DraftDocument).where(
            DraftDocument.id == payload.draft_id,
            DraftDocument.matter_id == matter_id,
        )
    )
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found")
    revision = db.scalar(
        select(DraftRevision).where(
            DraftRevision.id == payload.revision_id,
            DraftRevision.draft_id == draft.id,
            DraftRevision.matter_id == matter_id,
        )
    )
    if revision is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft revision not found")
    approved = (
        revision.status == "advocate_approved"
        and revision.invalidated_at is None
        and draft.status == "advocate_approved"
    )
    verification: dict[str, object] = {}
    if approved:
        stored = json.loads(revision.source_snapshot_json or "{}")
        snapshot = current_snapshot(db, matter_id)
        if (
            revision.content_sha256
            and stored
            and (stored.get("sha256") is not None and stored.get("sha256") != snapshot["sha256"])
        ):
            approved = False
        matter = db.get(Matter, matter_id)
        if approved and matter is not None:
            verification = verify_draft_revision(db, matter, revision)
            if verification["approval_blocked"]:
                approved = False
    if payload.status == "approved" and not approved:
        detail = (
            "Only a current, professionally approved draft revision can be exported as approved"
        )
        if verification.get("approval_blocked"):
            detail += ": " + "; ".join(
                str(item) for item in verification.get("approval_blockers", [])
            )
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    paragraphs = list(
        db.scalars(
            select(DraftParagraph)
            .where(DraftParagraph.revision_id == revision.id)
            .order_by(DraftParagraph.position, DraftParagraph.id)
        ).all()
    )
    blocks = _draft_blocks(db, matter_id, revision, paragraphs)
    banner = APPROVED_BANNER if approved and payload.status == "approved" else PREVIEW_BANNER
    content, media_type = _render(payload.format, draft.title, blocks, banner)
    _audit(
        db,
        user,
        matter_id,
        "export.draft_generated",
        revision.id,
        {
            "format": payload.format,
            "requested_status": payload.status,
            "revision_status": revision.status,
            "approved": approved,
            "content_sha256": revision.content_sha256,
            "independent_verification_binding_sha256": verification.get("binding_sha256"),
        },
    )
    db.commit()
    filename = _filename(draft.title, payload.format, payload.status if approved else "preview")
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _annexure_blocks(db, matter_id: str, bundles: list[EvidenceBundle]) -> list[tuple[str, str]]:
    matter = db.get(Matter, matter_id)
    blocks: list[tuple[str, str]] = [
        ("Matter", f"{matter.reference if matter else ''} - {matter.title if matter else ''}")
    ]
    chronology: list[str] = []
    for index, bundle in enumerate(bundles, start=1):
        items = list(
            db.scalars(
                select(EvidenceBundleItem)
                .where(EvidenceBundleItem.bundle_id == bundle.id)
                .order_by(EvidenceBundleItem.occurred_on, EvidenceBundleItem.sequence)
            ).all()
        )
        lines = [
            f"Annexure {index}: {bundle.title}",
            f"Transaction reference: {bundle.transaction_reference or 'not recorded'}",
            f"Reviewer decision: {bundle.reviewer_decision}",
        ]
        for item_index, item in enumerate(items, start=1):
            lines.append(
                f"{index}.{item_index} {item.occurred_on.date().isoformat()} - "
                f"{item.item_type} ({item.authority_level})"
            )
            chronology.append(
                f"{item.occurred_on.date().isoformat()} - Annexure {index} item {item_index}: "
                f"{item.item_type}"
            )
        if bundle.missing_documents_json and bundle.missing_documents_json != "[]":
            lines.append(
                "Missing documents: " + ", ".join(json.loads(bundle.missing_documents_json))
            )
        if bundle.contradictions_json and bundle.contradictions_json != "[]":
            lines.append("Contradictions: " + ", ".join(json.loads(bundle.contradictions_json)))
        blocks.append((f"Annexure {index}", "\n".join(lines)))
    if chronology:
        blocks.append(("Chronology", "\n".join(sorted(chronology))))
    return blocks


@router.post("/annexures")
def export_annexures(
    matter_id: str,
    payload: AnnexureExportRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> Response:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    query = select(EvidenceBundle).where(EvidenceBundle.matter_id == matter_id)
    if payload.bundle_ids:
        query = query.where(EvidenceBundle.id.in_(payload.bundle_ids))
    bundles = list(db.scalars(query.order_by(EvidenceBundle.created_at, EvidenceBundle.id)).all())
    if payload.bundle_ids and len(bundles) != len(set(payload.bundle_ids)):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "One or more evidence bundles were not found"
        )
    all_accepted = bool(bundles) and all(
        bundle.reviewer_decision == "accepted" for bundle in bundles
    )
    if payload.status == "approved" and not all_accepted:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only professionally accepted annexure bundles can be exported as approved",
        )
    blocks = _annexure_blocks(db, matter_id, bundles)
    banner = APPROVED_BANNER if payload.status == "approved" and all_accepted else PREVIEW_BANNER
    content, media_type = _render(payload.format, "Annexure index", blocks, banner)
    _audit(
        db,
        user,
        matter_id,
        "export.annexure_index_generated",
        matter_id,
        {
            "format": payload.format,
            "requested_status": payload.status,
            "bundle_count": len(bundles),
            "all_accepted": all_accepted,
        },
    )
    db.commit()
    filename = _filename(
        "annexure-index", payload.format, payload.status if all_accepted else "preview"
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def export_timestamp() -> str:
    return datetime.now(UTC).isoformat()
