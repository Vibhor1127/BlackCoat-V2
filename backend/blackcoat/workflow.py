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
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import require_matter_access
from .methodology import load_methodology
from .models import (
    AuditEvent,
    Matter,
    MatterChecklistItem,
    MatterMembership,
    MatterStageTransition,
    MatterWorkflowApproval,
    UserRole,
)
from .permissions import MatterAction, role_allows

router = APIRouter(prefix="/matters/{matter_id}/workflow", tags=["matter-workflow"])

CHECKLIST_STATUS = {"open", "in_progress", "done", "not_applicable"}
STAGE_TITLES = {
    "notice_received": "Notice received",
    "staff_assigned": "Staff assigned",
    "document_collection": "Document collection",
    "client_interview": "Client interview",
    "preliminary_facts_and_grounds": "Preliminary facts and grounds",
    "ai_investigation": "AI investigation",
    "legal_and_financial_analysis": "Legal and financial analysis",
    "advocate_discussion": "Advocate discussion",
    "strategy_approval": "Strategy approval",
    "professional_drafting": "Professional drafting",
    "independent_review": "Independent review",
    "advocate_corrections": "Advocate corrections",
    "final_approval": "Final approval",
    "authorized_filing_or_export": "Authorised filing or export",
    "hearing_tracking": "Hearing tracking",
    "case_law_monitoring": "Case-law monitoring",
    "order_analysis": "Order analysis",
    "further_remedy_assessment": "Further remedy assessment",
    "case_closure_and_approved_learning": "Case closure and approved learning",
}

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
    note: str | None
    approver_user_id: str
    created_at: datetime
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
    checklist: list[ChecklistItemView]
    transitions: list[TransitionOptionView]
    approvals: list[WorkflowApprovalView]
    history: list[StageEventView]


def _methodology():  # noqa: ANN202 - dataclass type from methodology module
    return load_methodology()


def _stage_order() -> tuple[str, ...]:
    return _methodology().matter_stages


def _step_stage_map() -> dict[str, str]:
    """Place each investigation step in the lifecycle stage it belongs to."""
    return {
        "identify_proceedings": "notice_received",
        "verify_authenticity": "notice_received",
        "legal_validity": "legal_and_financial_analysis",
        "jurisdiction_and_authority": "legal_and_financial_analysis",
        "limitation": "legal_and_financial_analysis",
        "departmental_allegations": "document_collection",
        "client_interview": "client_interview",
        "document_collection": "document_collection",
        "reconstruct_facts": "preliminary_facts_and_grounds",
        "financial_reconciliation": "legal_and_financial_analysis",
        "disputed_and_undisputed": "preliminary_facts_and_grounds",
        "statutory_research": "legal_and_financial_analysis",
        "precedent_research": "legal_and_financial_analysis",
        "departmental_counterarguments": "legal_and_financial_analysis",
        "available_remedies": "advocate_discussion",
        "preliminary_facts_and_grounds": "preliminary_facts_and_grounds",
        "advocate_discussion": "advocate_discussion",
        "professional_drafting": "professional_drafting",
        "independent_review": "independent_review",
        "advocate_final_approval": "final_approval",
    }


def _items_by_id(db: DbDependency, matter_id: str) -> dict[str, MatterChecklistItem]:
    rows = db.scalars(
        select(MatterChecklistItem).where(MatterChecklistItem.matter_id == matter_id)
    ).all()
    return {row.item_id: row for row in rows}


def _merged_checklist(db: DbDependency, matter_id: str) -> list[ChecklistItemView]:
    stored = _items_by_id(db, matter_id)
    stages = _step_stage_map()
    view: list[ChecklistItemView] = []
    for step in _methodology().investigation_sequence:
        row = stored.get(step.id)
        view.append(
            ChecklistItemView(
                item_id=step.id,
                step=step.step,
                title=step.title,
                stage=stages.get(step.id, "notice_received"),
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
        )
        .order_by(MatterWorkflowApproval.created_at.desc(), MatterWorkflowApproval.id.desc())
    )
    if approval is None or approval.checklist_sha256 != checklist_hash:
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
            note=row.note,
            approver_user_id=row.approver_user_id,
            created_at=row.created_at,
            stale=row.checklist_sha256 != checklist_hash,
        )
        for row in rows
    ]


def _matter(db: DbDependency, user: CurrentUser, matter_id: str, action: MatterAction) -> Matter:
    matter = require_matter_access(db, user, matter_id, action)
    if matter.stage is None:
        matter.stage = "notice_received"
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
                title=STAGE_TITLES.get(stage, stage),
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
        stage_title=STAGE_TITLES.get(matter.stage, matter.stage),
        stage_index=current_index,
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
    matter = _matter(db, user, matter_id, MatterAction.MATTER_STAGE_CHANGE)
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
    if missing and kind != "exception":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Prerequisites are not complete: {', '.join(missing)}",
        )
    if missing and kind == "exception" and payload.reason is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "An exception needs a recorded reason",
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
    matter = _matter(db, user, matter_id, MatterAction.MATTER_READ)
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
            stage=_step_stage_map().get(item_id, "notice_received"),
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
    except Exception as exc:  # noqa: BLE001 - concurrent create of the same item
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This checklist item changed since you loaded it",
        ) from exc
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
    matter = _matter(db, user, matter_id, MatterAction.WORKFLOW_APPROVE)
    items = _merged_checklist(db, matter_id)
    checklist_hash = _checklist_hash(items)
    rows = db.scalars(
        select(MatterChecklistItem).where(MatterChecklistItem.matter_id == matter_id)
    ).all()
    if user.role != UserRole.ADMIN and any(row.updated_by_id == user.id for row in rows):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "A reviewer cannot approve a checklist they contributed to",
        )
    approval = MatterWorkflowApproval(
        matter_id=matter_id,
        stage=matter.stage,
        decision=payload.decision,
        checklist_sha256=checklist_hash,
        note=payload.note,
        approver_user_id=user.id,
    )
    db.add(approval)
    db.flush()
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
