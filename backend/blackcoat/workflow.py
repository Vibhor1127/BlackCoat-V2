"""Controlled matter lifecycle: stages, checklists and bound approvals.

The stage order and the checklist come from Advocate Methodology Baseline v1.0.
The stage list is a lifecycle, not a railway: an authorised user can return a
matter to an earlier stage, and an owner can record a reasoned exception to move
ahead. A stage change is audited. Inspection is never blocked by a stage, and
nothing here files, sends or admits anything.

An approval is bound to the exact checklist state. If a checklist item changes,
the earlier approval becomes stale, so a later reader can see that the approved
facts are no longer the current facts.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import has_professional_authority, require_matter_access
from .methodology import load_methodology
from .models import (
    ApprovalDependency,
    AuditEvent,
    DraftRevision,
    InterviewStatement,
    InvestigationFinding,
    LegalAuthorityLink,
    LegalCondition,
    Matter,
    MatterChecklistItem,
    MatterMembership,
    MatterStageTransition,
    MatterWorkflowApproval,
    UserRole,
    ValidityCheck,
)
from .permissions import MatterAction, role_allows

router = APIRouter(prefix="/matters/{matter_id}/workflow", tags=["matter-workflow"])
logger = logging.getLogger(__name__)

CHECKLIST_STATUS = {"open", "in_progress", "done", "not_applicable"}

# Checklist steps that must be done before a stage can be entered.
STAGE_PREREQUISITES: dict[str, tuple[str, ...]] = {
    "staff_assigned": (),
    "document_collection": ("identify_proceedings",),
    "client_interview": ("verify_authenticity", "departmental_allegations"),
    "preliminary_facts_and_grounds": ("document_collection", "client_interview"),
    "ai_investigation": ("reconstruct_facts",),
    "legal_and_financial_analysis": ("disputed_and_undisputed",),
    "advocate_discussion": (
        "financial_reconciliation",
        "statutory_research",
        "precedent_research",
    ),
    "strategy_approval": ("preliminary_facts_and_grounds", "available_remedies"),
    "professional_drafting": (),
    "independent_review": ("professional_drafting",),
    "advocate_corrections": ("independent_review",),
    "final_approval": ("advocate_corrections",),
    "authorized_filing_or_export": (),
    "hearing_tracking": ("authorized_filing_or_export",),
    "case_law_monitoring": (),
    "order_analysis": (),
    "further_remedy_assessment": ("order_analysis",),
    "case_closure_and_approved_learning": ("further_remedy_assessment",),
}

# A contributing staff member may move a matter through preparation only.
CONTRIBUTOR_MAX_STAGE = "preliminary_facts_and_grounds"

# These stages also need a current, non-stale approval to enter.
APPROVAL_GATED_STAGES = {"professional_drafting", "authorized_filing_or_export"}


class TransitionRequest(BaseModel):
    to_stage: str = Field(min_length=3, max_length=40)
    reason: str | None = Field(default=None, max_length=2000)


class ChecklistUpdateRequest(BaseModel):
    status: Literal["open", "in_progress", "done", "not_applicable"] | None = None
    evidence: str | None = Field(default=None, max_length=8000)
    reviewer_comment: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=0)


class ApprovalRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=2000)


class ChecklistItemView(BaseModel):
    item_id: str
    step: int
    title: str
    stage: str
    status: str
    evidence: str
    reviewer_comment: str | None
    updated_by_id: str | None
    version: int
    updated_at: datetime | None


class TransitionOptionView(BaseModel):
    stage: str
    title: str
    kind: str
    allowed: bool
    missing: list[str]


class WorkflowApprovalView(BaseModel):
    id: str
    stage: str
    decision: str
    checklist_sha256: str
    methodology_version: str
    note: str | None
    approver_user_id: str
    created_at: datetime
    invalidated_at: datetime | None
    invalidated_reason: str | None
    stale: bool


class StageEventView(BaseModel):
    id: str
    from_stage: str
    to_stage: str
    kind: str
    reason: str | None
    actor_user_id: str
    created_at: datetime


class WorkflowView(BaseModel):
    matter_id: str
    stage: str
    stage_title: str
    stage_index: int
    methodology_version: str
    checklist: list[ChecklistItemView]
    transitions: list[TransitionOptionView]
    approvals: list[WorkflowApprovalView]
    history: list[StageEventView]


def _methodology():  # noqa: ANN202 - dataclass type from methodology module
    return load_methodology()


def _stage_order() -> tuple[str, ...]:
    return _methodology().matter_stages


def _items_by_id(db: DbDependency, matter_id: str) -> dict[str, MatterChecklistItem]:
    rows = db.scalars(
        select(MatterChecklistItem).where(MatterChecklistItem.matter_id == matter_id)
    ).all()
    return {row.item_id: row for row in rows}


def _merged_checklist(db: DbDependency, matter_id: str) -> list[ChecklistItemView]:
    stored = _items_by_id(db, matter_id)
    view: list[ChecklistItemView] = []
    for step in _methodology().investigation_sequence:
        row = stored.get(step.id)
        view.append(
            ChecklistItemView(
                item_id=step.id,
                step=step.step,
                title=step.title,
                stage=step.stage,
                status=row.status if row else "open",
                evidence=row.evidence if row else "",
                reviewer_comment=row.reviewer_comment if row else None,
                updated_by_id=row.updated_by_id if row else None,
                version=row.version if row else 0,
                updated_at=row.updated_at if row else None,
            )
        )
    return view


def _checklist_hash(items: list[ChecklistItemView]) -> str:
    """Hash only what an approval relies on: item identity, status and evidence."""
    payload = [[item.item_id, item.status, item.evidence] for item in items]
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _done(items: list[ChecklistItemView]) -> set[str]:
    return {item.item_id for item in items if item.status == "done"}


def _current_approval(
    db: DbDependency, matter_id: str, stage: str, checklist_hash: str
) -> MatterWorkflowApproval | None:
    approval = db.scalar(
        select(MatterWorkflowApproval)
        .where(
            MatterWorkflowApproval.matter_id == matter_id,
            MatterWorkflowApproval.stage == stage,
            MatterWorkflowApproval.decision == "approved",
            MatterWorkflowApproval.invalidated_at.is_(None),
        )
        .order_by(MatterWorkflowApproval.created_at.desc(), MatterWorkflowApproval.id.desc())
    )
    if approval is None or approval.checklist_sha256 != checklist_hash:
        return None
    if approval.methodology_version != _methodology().version:
        return None
    return approval


def _missing_for(
    db: DbDependency,
    matter_id: str,
    target: str,
    items: list[ChecklistItemView],
    checklist_hash: str,
) -> list[str]:
    missing = [item for item in STAGE_PREREQUISITES.get(target, ()) if item not in _done(items)]
    if target in APPROVAL_GATED_STAGES:
        current = _methodology().matter_stages
        gating_stage = current[max(0, current.index(target) - 1)]
        if _current_approval(db, matter_id, gating_stage, checklist_hash) is None:
            missing.append(f"approval:{gating_stage}")
    return missing


def _stage_kind(current: str, target: str) -> str:
    order = _stage_order()
    current_index = order.index(current)
    target_index = order.index(target)
    if target_index == current_index + 1:
        return "advance"
    if target_index < current_index:
        return "return"
    return "exception"


def _audit(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, str | int | None],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type=subject_type,
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
        )
    )


def _outstanding_for_approval(items: list[ChecklistItemView], stage: str) -> list[str]:
    """Steps up to the current stage that are neither done nor not applicable."""
    order = _stage_order()
    limit = order.index(stage)
    return [
        item.item_id
        for item in items
        if order.index(item.stage) <= limit and item.status not in ("done", "not_applicable")
    ]


def _approvals(db: DbDependency, matter_id: str, checklist_hash: str) -> list[WorkflowApprovalView]:
    rows = db.scalars(
        select(MatterWorkflowApproval)
        .where(MatterWorkflowApproval.matter_id == matter_id)
        .order_by(MatterWorkflowApproval.created_at, MatterWorkflowApproval.id)
    ).all()
    return [
        WorkflowApprovalView(
            id=row.id,
            stage=row.stage,
            decision=row.decision,
            checklist_sha256=row.checklist_sha256,
            methodology_version=row.methodology_version,
            note=row.note,
            approver_user_id=row.approver_user_id,
            created_at=row.created_at,
            invalidated_at=row.invalidated_at,
            invalidated_reason=row.invalidated_reason,
            stale=(
                row.invalidated_at is not None
                or row.checklist_sha256 != checklist_hash
                or row.methodology_version != _methodology().version
            ),
        )
        for row in rows
    ]


def _approval_dependencies(db: DbDependency, matter_id: str, approval_id: str) -> None:
    """Record exactly what the approval rested on, so a later change can be narrow."""
    subjects: set[tuple[str, str]] = set()
    findings = db.scalars(
        select(InvestigationFinding).where(InvestigationFinding.matter_id == matter_id)
    ).all()
    for finding in findings:
        if (
            finding.review_state == "accepted"
            or finding.kind == "reviewed_fact"
            or finding.reviewed_by_id is not None
        ):
            subjects.add(("finding", finding.id))
    statements = db.scalars(
        select(InterviewStatement).where(InterviewStatement.matter_id == matter_id)
    ).all()
    for statement in statements:
        if statement.review_status not in (None, "", "unreviewed"):
            subjects.add(("statement", statement.id))
    for link_id in db.scalars(
        select(LegalAuthorityLink.id).where(LegalAuthorityLink.matter_id == matter_id)
    ).all():
        subjects.add(("authority", link_id))
    for condition_id in db.scalars(
        select(LegalCondition.id).where(LegalCondition.matter_id == matter_id)
    ).all():
        subjects.add(("condition", condition_id))
    for check_id in db.scalars(
        select(ValidityCheck.id).where(ValidityCheck.matter_id == matter_id)
    ).all():
        subjects.add(("validity", check_id))
    for subject_type, subject_id in sorted(subjects):
        db.add(
            ApprovalDependency(
                approval_id=approval_id,
                matter_id=matter_id,
                subject_type=subject_type,
                subject_id=subject_id,
            )
        )


def invalidate_approvals(
    db: DbDependency,
    matter_id: str,
    reason: str,
    actor_user_id: str | None,
    *,
    subject_type: str | None = None,
    subject_id: str | None = None,
    broad: bool = False,
) -> int:
    """Withdraw live approvals a change actually affects. Nothing is deleted.

    ``subject_type``/``subject_id`` narrow the withdrawal to approvals that recorded
    a dependency on that subject. ``broad`` is for a change that can affect any
    conclusion, such as a new allegation or newly discovered contrary evidence that
    was never part of the original review. With neither, every live approval is
    withdrawn, which is the safe default for older records.
    """
    # Serialise every withdrawal against approval creation. The approval route
    # locks the same matter row, so an approval cannot slip in between this
    # scan and the later commit.
    db.scalar(select(Matter).where(Matter.id == matter_id).with_for_update())
    statement = select(MatterWorkflowApproval).where(
        MatterWorkflowApproval.matter_id == matter_id,
        MatterWorkflowApproval.invalidated_at.is_(None),
    )
    if not broad and subject_type and subject_id:
        statement = statement.where(
            MatterWorkflowApproval.id.in_(
                select(ApprovalDependency.approval_id).where(
                    ApprovalDependency.matter_id == matter_id,
                    ApprovalDependency.subject_type == subject_type,
                    ApprovalDependency.subject_id == subject_id,
                )
            )
        )
    rows = db.scalars(statement).all()
    now = datetime.now(UTC)
    for row in rows:
        row.invalidated_at = now
        row.invalidated_reason = reason
    # Approved drafts depend on the same material record. Withdraw them too so
    # an annexure or financial change cannot leave an approved draft looking current.
    draft_rows = db.scalars(
        select(DraftRevision).where(
            DraftRevision.matter_id == matter_id,
            DraftRevision.status == "advocate_approved",
            DraftRevision.invalidated_at.is_(None),
        )
    ).all()
    for draft in draft_rows:
        draft.invalidated_at = now
        draft.invalidated_reason = reason
    if not rows and not draft_rows:
        return 0
    db.add(
        AuditEvent(
            event_type="matter.approvals_invalidated",
            actor_user_id=actor_user_id,
            matter_id=matter_id,
            subject_type="matter",
            subject_id=matter_id,
            detail_json=json.dumps(
                {
                    "reason": reason,
                    "count": len(rows),
                    "draft_revisions_invalidated": len(draft_rows),
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
    )
    return len(rows)


def _matter(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    action: MatterAction,
    *,
    for_update: bool = False,
) -> Matter:
    matter = require_matter_access(db, user, matter_id, action)
    if matter.stage is None:
        matter.stage = "notice_received"
    if for_update:
        # PostgreSQL takes a row lock so two stage changes cannot interleave.
        # SQLite ignores the clause, and its single writer serialises the write.
        locked = db.scalar(select(Matter).where(Matter.id == matter_id).with_for_update())
        if locked is not None:
            matter = locked
    return matter


@router.get("", response_model=WorkflowView)
def get_workflow(matter_id: str, db: DbDependency, user: CurrentUser) -> WorkflowView:
    """Any member can inspect the workflow, whatever the current stage."""
    matter = _matter(db, user, matter_id, MatterAction.MATTER_READ)
    items = _merged_checklist(db, matter_id)
    checklist_hash = _checklist_hash(items)
    order = _stage_order()
    current_index = order.index(matter.stage)
    transitions: list[TransitionOptionView] = []
    for index, stage in enumerate(order):
        if index == current_index:
            continue
        kind = _stage_kind(matter.stage, stage)
        missing = _missing_for(db, matter_id, stage, items, checklist_hash)
        transitions.append(
            TransitionOptionView(
                stage=stage,
                title=_methodology().title_for(stage),
                kind=kind,
                allowed=not missing,
                missing=missing,
            )
        )
    history = db.scalars(
        select(MatterStageTransition)
        .where(MatterStageTransition.matter_id == matter_id)
        .order_by(MatterStageTransition.created_at, MatterStageTransition.id)
    ).all()
    return WorkflowView(
        matter_id=matter_id,
        stage=matter.stage,
        stage_title=_methodology().title_for(matter.stage),
        stage_index=current_index,
        methodology_version=_methodology().version,
        checklist=items,
        transitions=transitions,
        approvals=_approvals(db, matter_id, checklist_hash),
        history=[
            StageEventView(
                id=row.id,
                from_stage=row.from_stage,
                to_stage=row.to_stage,
                kind=row.kind,
                reason=row.reason,
                actor_user_id=row.actor_user_id,
                created_at=row.created_at,
            )
            for row in history
        ],
    )


@router.post("/transition", response_model=WorkflowView, status_code=status.HTTP_201_CREATED)
def change_stage(
    matter_id: str,
    payload: TransitionRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> WorkflowView:
    matter = _matter(db, user, matter_id, MatterAction.MATTER_STAGE_CHANGE, for_update=True)
    order = _stage_order()
    if payload.to_stage not in order:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown matter stage")
    if payload.to_stage == matter.stage:
        raise HTTPException(status.HTTP_409_CONFLICT, "Matter is already at this stage")
    kind = _stage_kind(matter.stage, payload.to_stage)
    if kind == "exception" and not payload.reason:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Skipping stages needs a recorded reason",
        )
    if kind == "return" and not payload.reason:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Returning to an earlier stage needs a recorded reason",
        )
    if payload.reason is not None and len(payload.reason.strip()) < 10:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "The reason is too short to review",
        )
    if (
        user.role != UserRole.ADMIN
        and kind != "return"
        and order.index(payload.to_stage) > order.index(CONTRIBUTOR_MAX_STAGE)
        and _matter_role(db, user, matter_id) == "contributor"
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Staff can move a matter through preparation only; submit it for advocate review",
        )
    items = _merged_checklist(db, matter_id)
    # A return is a correction when new evidence appears; entry prerequisites
    # cannot block it, otherwise a matter could never be reopened.
    missing = (
        []
        if kind == "return"
        else _missing_for(db, matter_id, payload.to_stage, items, _checklist_hash(items))
    )
    approval_missing = [item for item in missing if item.startswith("approval:")]
    if approval_missing:
        # Neither an advance nor a reasoned exception may bypass an approval gate.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"An advocate approval is required: {', '.join(approval_missing)}",
        )
    if missing and kind != "exception":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Prerequisites are not complete: {', '.join(missing)}",
        )
    db.add(
        MatterStageTransition(
            matter_id=matter_id,
            from_stage=matter.stage,
            to_stage=payload.to_stage,
            kind=kind,
            reason=payload.reason.strip() if payload.reason else None,
            actor_user_id=user.id,
        )
    )
    previous = matter.stage
    matter.stage = payload.to_stage
    matter.stage_changed_at = datetime.now(UTC)
    _audit(
        db,
        user,
        matter_id,
        "matter.stage_changed",
        "matter",
        matter_id,
        {
            "from": previous,
            "to": payload.to_stage,
            "kind": kind,
            "reason": payload.reason.strip() if payload.reason else None,
        },
    )
    db.commit()
    return get_workflow(matter_id, db, user)


def _matter_role(db: DbDependency, user: CurrentUser, matter_id: str) -> str:
    if user.role == UserRole.ADMIN:
        return "owner"
    membership = db.scalar(
        select(MatterMembership).where(
            MatterMembership.matter_id == matter_id,
            MatterMembership.user_id == user.id,
        )
    )
    return membership.matter_role if membership else ""


@router.put("/checklist/{item_id}", response_model=ChecklistItemView)
def update_checklist_item(
    matter_id: str,
    item_id: str,
    payload: ChecklistUpdateRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> ChecklistItemView:
    matter = _matter(db, user, matter_id, MatterAction.MATTER_READ, for_update=True)
    del matter
    step_ids = {step.id for step in _methodology().investigation_sequence}
    if item_id not in step_ids:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown checklist item")
    role = _matter_role(db, user, matter_id)
    changes_status = payload.status is not None or payload.evidence is not None
    changes_comment = payload.reviewer_comment is not None
    if changes_status and not role_allows(role, MatterAction.CHECKLIST_WRITE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Checklist write is not permitted")
    if changes_comment and not role_allows(role, MatterAction.CHECKLIST_REVIEW):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Checklist review is not permitted")
    if payload.status == "not_applicable" and not role_allows(role, MatterAction.CHECKLIST_REVIEW):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only a reviewer can mark an investigation step not applicable",
        )
    if not changes_status and not changes_comment:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to update")
    if payload.status is not None and payload.status not in CHECKLIST_STATUS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown checklist status")

    row = db.scalar(
        select(MatterChecklistItem).where(
            MatterChecklistItem.matter_id == matter_id,
            MatterChecklistItem.item_id == item_id,
        )
    )
    current_version = row.version if row else 0
    if payload.expected_version is not None and payload.expected_version != current_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This checklist item changed since you loaded it",
        )
    if row is None:
        row = MatterChecklistItem(
            matter_id=matter_id,
            item_id=item_id,
            stage=_methodology().stage_for(item_id),
            status="open",
            evidence="",
            updated_by_id=user.id,
            version=0,
        )
        db.add(row)
    if payload.status is not None:
        row.status = payload.status
    if payload.evidence is not None:
        row.evidence = payload.evidence
    if payload.reviewer_comment is not None:
        row.reviewer_comment = payload.reviewer_comment
    row.updated_by_id = user.id
    row.version = current_version + 1
    row.updated_at = datetime.now(UTC)
    try:
        db.flush()
    except IntegrityError as exc:
        # Only a concurrent create of the same item is a real conflict.
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This checklist item changed since you loaded it",
        ) from exc
    except SQLAlchemyError:
        db.rollback()
        logger.exception("checklist update failed for matter %s item %s", matter_id, item_id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "The checklist update failed and was not saved",
        ) from None
    invalidate_approvals(
        db,
        matter_id,
        "The investigation checklist changed after the approval",
        user.id,
        broad=True,
    )
    _audit(
        db,
        user,
        matter_id,
        "matter.checklist_updated",
        "matter_checklist_item",
        row.id,
        {"item": item_id, "status": row.status, "version": row.version},
    )
    db.commit()
    db.refresh(row)
    return next(item for item in _merged_checklist(db, matter_id) if item.item_id == item_id)


@router.post("/approvals", response_model=WorkflowApprovalView, status_code=status.HTTP_201_CREATED)
def record_workflow_approval(
    matter_id: str,
    payload: ApprovalRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> WorkflowApprovalView:
    matter = _matter(db, user, matter_id, MatterAction.WORKFLOW_APPROVE, for_update=True)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to approve legal findings. "
            "Matter ownership alone is not enough.",
        )
    # The checklist is read only after the matter row is locked, so a concurrent
    # checklist edit cannot slip between the prerequisite check and the approval.
    items = _merged_checklist(db, matter_id)
    checklist_hash = _checklist_hash(items)
    rows = db.scalars(
        select(MatterChecklistItem).where(MatterChecklistItem.matter_id == matter_id)
    ).all()
    if _matter_role(db, user, matter_id) == "reviewer" and any(
        row.updated_by_id == user.id for row in rows
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "A reviewer cannot approve a checklist they contributed to",
        )
    if payload.decision == "approved":
        outstanding = _outstanding_for_approval(items, matter.stage)
        if outstanding:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The investigation is incomplete: " + ", ".join(outstanding),
            )
    approval = MatterWorkflowApproval(
        matter_id=matter_id,
        stage=matter.stage,
        decision=payload.decision,
        checklist_sha256=checklist_hash,
        methodology_version=_methodology().version,
        note=payload.note,
        approver_user_id=user.id,
    )
    db.add(approval)
    db.flush()
    _approval_dependencies(db, matter_id, approval.id)
    _audit(
        db,
        user,
        matter_id,
        (
            "matter.workflow_approved"
            if payload.decision == "approved"
            else "matter.workflow_rejected"
        ),
        "matter_workflow_approval",
        approval.id,
        {"stage": matter.stage, "checklist_sha256": checklist_hash},
    )
    db.commit()
    return next(
        item for item in _approvals(db, matter_id, checklist_hash) if item.id == approval.id
    )
