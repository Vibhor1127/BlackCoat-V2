"""Editable draft workspace: paragraph edits, section locks, regeneration, compare.

Every edit creates a new immutable revision. An approval on an earlier revision
is invalidated when a later revision is created, so an outdated revision cannot
be exported as the approved final document. A locked section cannot be edited or
regenerated until an authorised user unlocks it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .drafting import (
    SECTION_TITLES,
    _audit,
    _build_paragraphs,
    _content_hash,
    _draft,
    _draft_view,
    _paragraph_state_sha256,
    current_snapshot,
)
from .matters import has_professional_authority, require_matter_access
from .models import (
    DraftDocument,
    DraftParagraph,
    DraftParagraphReview,
    DraftRevision,
    DraftSectionLock,
)
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/drafting", tags=["drafting-workspace"])


class ParagraphEditRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    note: str | None = Field(default=None, max_length=1000)


class ParagraphReviewRequest(BaseModel):
    decision: Literal["approved", "changes_requested", "rejected"]
    note: str = Field(min_length=3, max_length=8000)
    expected_paragraph_state_sha256: str = Field(min_length=64, max_length=64)


def _source_paragraphs(db: DbDependency, revision: DraftRevision) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(DraftParagraph)
        .where(DraftParagraph.revision_id == revision.id)
        .order_by(DraftParagraph.position, DraftParagraph.id)
    ).all()
    return [
        {
            "position": row.position,
            "section_key": row.section_key,
            "section_title": row.section_title,
            "heading": row.heading,
            "chain_step": row.chain_step,
            "text": row.text,
            "finding_ids": json.loads(row.finding_ids_json),
            "evidence_links": json.loads(row.evidence_links_json),
            "authority_link_ids": json.loads(row.authority_link_ids_json),
            "blocked": row.blocked,
        }
        for row in rows
    ]


def _revision(db: DbDependency, draft: DraftDocument, revision_id: str) -> DraftRevision:
    row = db.scalar(
        select(DraftRevision).where(
            DraftRevision.id == revision_id,
            DraftRevision.draft_id == draft.id,
            DraftRevision.matter_id == draft.matter_id,
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft revision not found")
    return row


def _latest_revision(db: DbDependency, draft: DraftDocument) -> DraftRevision:
    row = db.scalar(
        select(DraftRevision)
        .where(DraftRevision.draft_id == draft.id)
        .order_by(DraftRevision.revision_number.desc())
        .limit(1)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft has no revision")
    return row


def _active_lock(db: DbDependency, draft_id: str, section_key: str) -> DraftSectionLock | None:
    return db.scalar(
        select(DraftSectionLock).where(
            DraftSectionLock.draft_id == draft_id,
            DraftSectionLock.section_key == section_key,
            DraftSectionLock.unlocked_at.is_(None),
        )
    )


def _new_revision_from_paragraphs(
    db: DbDependency,
    user: CurrentUser,
    draft: DraftDocument,
    paragraphs_data: list[dict[str, Any]],
    blockers: list[str],
    warnings: list[str],
    *,
    source_revision_id: str,
    action: str,
) -> DraftRevision:
    snapshot = current_snapshot(db, draft.matter_id)
    content_sha = _content_hash(draft.draft_type, paragraphs_data)
    now = datetime.now(UTC)
    # Any earlier approval is superseded by new content and can no longer be
    # exported as the approved final document.
    approved_rows = db.scalars(
        select(DraftRevision).where(
            DraftRevision.draft_id == draft.id,
            DraftRevision.status == "advocate_approved",
            DraftRevision.invalidated_at.is_(None),
        )
    ).all()
    for row in approved_rows:
        row.invalidated_at = now
        row.invalidated_reason = "Superseded by a later draft revision"
    number = draft.current_revision_number + 1
    revision = DraftRevision(
        draft_id=draft.id,
        matter_id=draft.matter_id,
        revision_number=number,
        status="preliminary_skeleton",
        template_key=draft.draft_type,
        content_sha256=content_sha,
        source_snapshot_json=json.dumps(
            snapshot, sort_keys=True, separators=(",", ":"), default=str
        ),
        blockers_json=json.dumps(blockers),
        warnings_json=json.dumps(warnings),
        created_by_id=user.id,
    )
    db.add(revision)
    db.flush()
    for item in paragraphs_data:
        db.add(
            DraftParagraph(
                revision_id=revision.id,
                matter_id=draft.matter_id,
                position=item["position"],
                section_key=item["section_key"],
                section_title=item["section_title"],
                heading=item["heading"],
                chain_step=item["chain_step"],
                text=item["text"],
                finding_ids_json=json.dumps(item["finding_ids"]),
                evidence_links_json=json.dumps(item["evidence_links"]),
                authority_link_ids_json=json.dumps(item["authority_link_ids"]),
                blocked=item["blocked"],
            )
        )
    draft.current_revision_number = number
    draft.status = "preliminary_skeleton"
    draft.updated_at = now
    _audit(
        db,
        user,
        draft.matter_id,
        "drafting.revision_created",
        "draft_revision",
        revision.id,
        {
            "draft": draft.id,
            "draft_type": draft.draft_type,
            "revision_number": number,
            "content_sha256": content_sha,
            "action": action,
            "source_revision_id": source_revision_id,
            "superseded_approvals": len(approved_rows),
        },
    )
    return revision


@router.post(
    "/drafts/{draft_id}/revisions/{revision_id}/paragraphs/{paragraph_id}/edit",
    status_code=status.HTTP_201_CREATED,
)
def edit_paragraph(
    matter_id: str,
    draft_id: str,
    revision_id: str,
    paragraph_id: str,
    payload: ParagraphEditRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    draft = _draft(db, matter_id, draft_id)
    source = _revision(db, draft, revision_id)
    paragraph = db.scalar(
        select(DraftParagraph).where(
            DraftParagraph.id == paragraph_id,
            DraftParagraph.revision_id == source.id,
        )
    )
    if paragraph is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paragraph not found in this revision")
    lock = _active_lock(db, draft.id, paragraph.section_key)
    if lock is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Section '{paragraph.section_key}' is locked and cannot be edited",
        )
    new_text = payload.text.strip()
    if not new_text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Paragraph text is empty")
    data = _source_paragraphs(db, source)
    for item in data:
        if item["position"] == paragraph.position and item["section_key"] == paragraph.section_key:
            item["text"] = new_text
    blockers = json.loads(source.blockers_json)
    warnings = json.loads(source.warnings_json)
    new_revision = _new_revision_from_paragraphs(
        db,
        user,
        draft,
        data,
        blockers,
        warnings,
        source_revision_id=source.id,
        action="paragraph_edit",
    )
    db.commit()
    return {
        **_draft_view(db, draft),
        "edited_revision_id": new_revision.id,
        "applied_note": (payload.note or "").strip() or None,
    }


@router.post(
    "/drafts/{draft_id}/sections/{section_key}/regenerate",
    status_code=status.HTTP_201_CREATED,
)
def regenerate_section(
    matter_id: str,
    draft_id: str,
    section_key: str,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if section_key not in SECTION_TITLES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown draft section")
    draft = _draft(db, matter_id, draft_id)
    if _active_lock(db, draft.id, section_key) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Section '{section_key}' is locked and cannot be regenerated",
        )
    source = _latest_revision(db, draft)
    fresh, fresh_blockers, fresh_warnings = _build_paragraphs(db, matter_id, draft.draft_type)
    fresh_section = [item for item in fresh if item["section_key"] == section_key]
    if not fresh_section:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Section '{section_key}' is not part of this draft type",
        )
    merged: list[dict[str, Any]] = []
    inserted = False
    for item in _source_paragraphs(db, source):
        if item["section_key"] == section_key:
            if not inserted:
                merged.extend(fresh_section)
                inserted = True
            continue
        merged.append(item)
    for index, item in enumerate(merged):
        item["position"] = index
    new_revision = _new_revision_from_paragraphs(
        db,
        user,
        draft,
        merged,
        fresh_blockers,
        fresh_warnings,
        source_revision_id=source.id,
        action=f"section_regenerate:{section_key}",
    )
    db.commit()
    return {
        **_draft_view(db, draft),
        "regenerated_revision_id": new_revision.id,
        "section_key": section_key,
    }


@router.post("/drafts/{draft_id}/sections/{section_key}/lock", status_code=status.HTTP_201_CREATED)
def lock_section(
    matter_id: str,
    draft_id: str,
    section_key: str,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if section_key not in SECTION_TITLES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown draft section")
    draft = _draft(db, matter_id, draft_id)
    existing = _active_lock(db, draft.id, section_key)
    if existing is not None:
        return {
            "id": existing.id,
            "section_key": existing.section_key,
            "locked_by_id": existing.locked_by_id,
            "locked_at": existing.locked_at,
            "already_locked": True,
        }
    row = DraftSectionLock(
        draft_id=draft.id,
        matter_id=matter_id,
        section_key=section_key,
        locked_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "drafting.section_locked",
        "draft_section_lock",
        row.id,
        {"draft": draft.id, "section_key": section_key},
    )
    db.commit()
    return {
        "id": row.id,
        "section_key": row.section_key,
        "locked_by_id": row.locked_by_id,
        "locked_at": row.locked_at,
        "already_locked": False,
    }


@router.post("/drafts/{draft_id}/sections/{section_key}/unlock")
def unlock_section(
    matter_id: str,
    draft_id: str,
    section_key: str,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    draft = _draft(db, matter_id, draft_id)
    row = _active_lock(db, draft.id, section_key)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Section is not locked")
    row.unlocked_by_id = user.id
    row.unlocked_at = datetime.now(UTC)
    _audit(
        db,
        user,
        matter_id,
        "drafting.section_unlocked",
        "draft_section_lock",
        row.id,
        {"draft": draft.id, "section_key": section_key},
    )
    db.commit()
    return {
        "id": row.id,
        "section_key": row.section_key,
        "unlocked_by_id": row.unlocked_by_id,
        "unlocked_at": row.unlocked_at,
        "locked": False,
    }


@router.get("/drafts/{draft_id}/compare")
def compare_revisions(
    matter_id: str,
    draft_id: str,
    from_revision: str,
    to_revision: str,
    db: DbDependency,
    user: CurrentUser,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    draft = _draft(db, matter_id, draft_id)
    left = _revision(db, draft, from_revision)
    right = _revision(db, draft, to_revision)
    left_data = _source_paragraphs(db, left)
    right_data = _source_paragraphs(db, right)

    def keyed(rows: list[dict[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
        seen: dict[str, int] = {}
        result: dict[tuple[str, int], dict[str, Any]] = {}
        for row in rows:
            index = seen.get(row["section_key"], 0)
            seen[row["section_key"]] = index + 1
            result[(row["section_key"], index)] = row
        return result

    left_map = keyed(left_data)
    right_map = keyed(right_data)
    changes: list[dict[str, Any]] = []
    for key in sorted(set(left_map) | set(right_map)):
        before = left_map.get(key)
        after = right_map.get(key)
        before_text = before["text"] if before else None
        after_text = after["text"] if after else None
        if before_text != after_text:
            changes.append(
                {
                    "section_key": key[0],
                    "occurrence": key[1] + 1,
                    "heading": (after or before or {}).get("heading"),
                    "from_text": before_text,
                    "to_text": after_text,
                    "change": (
                        "added" if before is None else "removed" if after is None else "changed"
                    ),
                }
            )
    return {
        "draft_id": draft.id,
        "from_revision_id": left.id,
        "to_revision_id": right.id,
        "from_revision_number": left.revision_number,
        "to_revision_number": right.revision_number,
        "changed_count": len(changes),
        "changes": changes,
    }


@router.post(
    "/drafts/{draft_id}/revisions/{revision_id}/paragraphs/{paragraph_id}/reviews",
    status_code=status.HTTP_201_CREATED,
)
def review_paragraph(
    matter_id: str,
    draft_id: str,
    revision_id: str,
    paragraph_id: str,
    payload: ParagraphReviewRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    """Record a point-wise professional review bound to exact paragraph state."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review a draft paragraph",
        )
    draft = _draft(db, matter_id, draft_id)
    revision = _revision(db, draft, revision_id)
    if revision.invalidated_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Draft revision approval was invalidated; prepare a new revision before review",
        )
    paragraph = db.scalar(
        select(DraftParagraph).where(
            DraftParagraph.id == paragraph_id,
            DraftParagraph.revision_id == revision.id,
        )
    )
    if paragraph is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paragraph not found in this revision")
    state_sha = _paragraph_state_sha256(paragraph)
    if state_sha != payload.expected_paragraph_state_sha256.casefold():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Paragraph state changed; reload the revision before recording a review",
        )
    row = DraftParagraphReview(
        matter_id=matter_id,
        draft_id=draft.id,
        revision_id=revision.id,
        paragraph_id=paragraph.id,
        paragraph_state_sha256=state_sha,
        revision_content_sha256=revision.content_sha256,
        decision=payload.decision,
        note=payload.note.strip(),
        reviewer_user_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "drafting.paragraph_reviewed",
        "draft_paragraph_review",
        row.id,
        {
            "draft": draft.id,
            "revision": revision.id,
            "paragraph": paragraph.id,
            "decision": row.decision,
            "paragraph_state_sha256": state_sha,
        },
    )
    db.commit()
    return {
        "id": row.id,
        "paragraph_id": row.paragraph_id,
        "revision_id": row.revision_id,
        "decision": row.decision,
        "note": row.note,
        "paragraph_state_sha256": row.paragraph_state_sha256,
        "revision_content_sha256": row.revision_content_sha256,
        "reviewer_user_id": row.reviewer_user_id,
        "created_at": row.created_at,
        "stale": False,
        "stale_reasons": [],
    }
