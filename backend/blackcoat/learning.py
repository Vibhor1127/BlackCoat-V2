"""Operational active-learning review queue connected to matter records.

The queue is built from actual governed records: uncertain findings, failed or
adverse authority links, contradictory evidence, classification corrections,
drafting corrections, missing arguments and professional evaluation feedback.
Papa can review, correct, reject or request more evidence. Every decision is
stored as a governed LearningExample with provenance, consent and anonymization
state. Professional feedback is never treated as authoritative law and never
starts training automatically.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .active_learning import ReviewCandidate, select_review_tasks, training_eligibility
from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    DraftComment,
    EvidenceBundle,
    GroundDetail,
    InvestigationFinding,
    LearningExample,
    LegalArgument,
    LegalAuthorityLink,
    Matter,
    ProfessionalEvaluation,
)
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/learning", tags=["active-learning"])

ReviewDecision = Literal[
    "reviewed_verified",
    "corrected",
    "rejected",
    "additional_evidence_requested",
]


class LearningReviewCreate(BaseModel):
    example_id: str = Field(min_length=3, max_length=120)
    category: str = Field(min_length=3, max_length=80)
    decision: ReviewDecision
    reviewer_note: str = Field(min_length=5, max_length=4000)
    correction: str = Field(default="", max_length=4000)
    missing_argument: str = Field(default="", max_length=4000)
    consent: bool = False
    anonymized: bool = False
    provenance: str = Field(min_length=3, max_length=500)
    mark_training_eligible: bool = False
    owner_approved: bool = False


def _audit(db, user, matter_id: str, event_type: str, subject_id: str, detail: dict) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type="learning_example",
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
        )
    )


def _recorded_example_ids(db, matter_id: str) -> set[str]:
    rows = db.scalars(
        select(LearningExample).where(
            LearningExample.matter_id == matter_id,
            LearningExample.subject_type == "active_learning_review",
        )
    ).all()
    return {row.subject_reference for row in rows if row.subject_reference}


def build_candidates(db, matter_id: str) -> list[ReviewCandidate]:
    candidates: list[ReviewCandidate] = []
    seen: set[str] = set()

    def add(
        example_id: str,
        category: str,
        *,
        provenance: str,
        confidence: float | None = None,
        conflicting: bool = False,
        classification: bool = False,
        unsupported: bool = False,
        drafting_quality: float | None = None,
        disagreement: bool = False,
        note: str = "",
    ) -> None:
        if example_id in seen:
            return
        seen.add(example_id)
        candidates.append(
            ReviewCandidate(
                example_id=example_id,
                category=category,
                confidence=confidence,
                conflicting_authorities=conflicting,
                classification_disagreement=classification,
                unsupported_conclusion=unsupported,
                drafting_quality=drafting_quality,
                reviewer_disagreement=disagreement,
                consent=False,
                anonymized=False,
                provenance=provenance,
                reviewer_note=note,
                training_eligible_flag=False,
            )
        )

    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at, InvestigationFinding.id)
        .limit(300)
    ).all()
    for row in findings:
        if row.kind == "contradiction":
            add(
                f"finding:{row.id}",
                "contradictory_evidence",
                provenance=f"investigation_finding:{row.id}",
                conflicting=True,
                note=row.text[:500],
            )
        elif row.kind in {"potential_ground", "ground", "remedy"} and row.review_state not in {
            "reviewed",
            "accepted",
            "advocate_approved",
        }:
            add(
                f"finding:{row.id}",
                "missing_legal_arguments",
                provenance=f"investigation_finding:{row.id}",
                unsupported=True,
                note=row.text[:500],
            )
        elif row.kind in {"legal_issue", "candidate_fact"} and row.review_state not in {
            "reviewed",
            "accepted",
        }:
            add(
                f"finding:{row.id}",
                "uncertain_legal_finding",
                provenance=f"investigation_finding:{row.id}",
                confidence=0.45,
                note=row.text[:500],
            )

    links = db.scalars(
        select(LegalAuthorityLink)
        .where(LegalAuthorityLink.matter_id == matter_id)
        .order_by(LegalAuthorityLink.created_at, LegalAuthorityLink.id)
        .limit(200)
    ).all()
    for link in links:
        failed = link.verification_state not in {"source_authentic", "professionally_verified"}
        adverse = link.link_role == "adverse"
        if failed or adverse:
            add(
                f"authority:{link.id}",
                "incorrectly_retrieved_authority" if failed else "contradictory_evidence",
                provenance=f"legal_authority_link:{link.id}:{link.source_version_id}",
                conflicting=adverse,
                note=link.citation or link.note or link.id,
            )

    bundles = db.scalars(
        select(EvidenceBundle).where(EvidenceBundle.matter_id == matter_id).limit(200)
    ).all()
    for bundle in bundles:
        contradictions = json.loads(bundle.contradictions_json or "[]")
        if contradictions:
            add(
                f"bundle:{bundle.id}",
                "contradictory_evidence",
                provenance=f"evidence_bundle:{bundle.id}",
                conflicting=True,
                note="; ".join(str(item) for item in contradictions)[:500],
            )

    comments = db.scalars(
        select(DraftComment)
        .where(DraftComment.matter_id == matter_id, DraftComment.kind == "advocate_correction")
        .order_by(DraftComment.created_at, DraftComment.id)
        .limit(200)
    ).all()
    for comment in comments:
        add(
            f"draft_comment:{comment.id}",
            "drafting_correction",
            provenance=f"draft_comment:{comment.revision_id}:{comment.id}",
            drafting_quality=4.0,
            note=comment.text[:500],
        )

    details = db.scalars(
        select(GroundDetail).where(GroundDetail.matter_id == matter_id).limit(200)
    ).all()
    for detail in details:
        if detail.missing_information.strip():
            add(
                f"ground_detail:{detail.finding_id}",
                "missing_legal_arguments",
                provenance=f"ground_detail:{detail.finding_id}:v{detail.version}",
                unsupported=True,
                note=detail.missing_information[:500],
            )

    arguments = db.scalars(
        select(LegalArgument)
        .where(LegalArgument.matter_id == matter_id)
        .order_by(LegalArgument.created_at, LegalArgument.id)
        .limit(200)
    ).all()
    for argument in arguments:
        if argument.status in {"potential", "needs_evidence", "rejected"}:
            add(
                f"argument:{argument.id}",
                "missing_legal_arguments"
                if argument.status == "potential"
                else "uncertain_legal_finding",
                provenance=f"legal_argument:{argument.id}:{argument.status}",
                unsupported=argument.status != "rejected",
                confidence=0.4 if argument.status == "potential" else None,
                note=argument.text[:500],
            )

    evaluations = db.scalars(
        select(ProfessionalEvaluation)
        .where(ProfessionalEvaluation.matter_id == matter_id)
        .order_by(ProfessionalEvaluation.created_at, ProfessionalEvaluation.id)
        .limit(100)
    ).all()
    for evaluation in evaluations:
        corrections = json.loads(evaluation.point_corrections_json or "[]")
        failures = json.loads(evaluation.critical_failures_json or "[]")
        for index, item in enumerate(corrections):
            criterion = str(item.get("criterion", ""))
            category = (
                "drafting_correction"
                if criterion in {"drafting_coherence", "professional_usefulness"}
                else "classification_error"
                if criterion == "financial_accuracy"
                else "unsupported_conclusion"
            )
            add(
                f"evaluation:{evaluation.id}:correction:{index}",
                category,
                provenance=(
                    f"professional_evaluation:{evaluation.id}:{evaluation.scenario_id}:"
                    f"correction:{index}"
                ),
                classification=category == "classification_error",
                unsupported=category == "unsupported_conclusion",
                drafting_quality=4.0 if category == "drafting_correction" else None,
                disagreement=bool(evaluation.explanation.strip()),
                note=str(item.get("correction", ""))[:500],
            )
        if failures:
            add(
                f"evaluation:{evaluation.id}:critical",
                "unsupported_conclusion",
                provenance=f"professional_evaluation:{evaluation.id}:{evaluation.scenario_id}",
                unsupported=True,
                disagreement=bool(evaluation.explanation.strip()),
                note="; ".join(str(item) for item in failures)[:500],
            )
    return candidates


def _candidate_view(task, recorded: bool) -> dict[str, Any]:
    return {
        "example_id": task.example_id,
        "priority": task.priority,
        "reasons": list(task.reasons),
        "training_eligible": task.training_eligible,
        "training_blockers": list(task.training_blockers),
        "already_reviewed": recorded,
    }


@router.get("/review-queue")
def learning_review_queue(
    matter_id: str, db: DbDependency, user: CurrentUser, limit: int = 20
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    candidates = build_candidates(db, matter_id)
    recorded = _recorded_example_ids(db, matter_id)
    tasks = select_review_tasks(candidates, limit=max(1, min(limit, 100)), owner_approved=False)
    by_id = {candidate.example_id: candidate for candidate in candidates}
    items = []
    for task in tasks:
        view = _candidate_view(task, task.example_id in recorded)
        candidate = by_id[task.example_id]
        view.update(
            {
                "category": candidate.category,
                "provenance": candidate.provenance,
                "reviewer_note": candidate.reviewer_note,
                "consent": candidate.consent,
                "anonymized": candidate.anonymized,
            }
        )
        items.append(view)
    return {
        "matter_id": matter_id,
        "candidate_count": len(candidates),
        "items": items,
        "training_enabled": False,
        "training_triggered": False,
        "notice": (
            "Review priorities are computed from governed matter records. Professional "
            "feedback is recorded separately and never becomes authoritative law or "
            "automatically starts training."
        ),
    }


@router.get("/reviews")
def list_learning_reviews(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[dict[str, Any]]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(LearningExample)
        .where(
            LearningExample.matter_id == matter_id,
            LearningExample.subject_type == "active_learning_review",
        )
        .order_by(LearningExample.created_at, LearningExample.id)
    ).all()
    return [_review_view(row) for row in rows]


def _review_view(row: LearningExample) -> dict[str, Any]:
    return {
        "id": row.id,
        "matter_id": row.matter_id,
        "example_id": row.subject_reference,
        "category": row.learning_category,
        "decision": row.correctness_kind,
        "reviewer_note": row.correction_reason,
        "correction": row.advocate_correction,
        "missing_argument": row.missing_evidentiary_link,
        "consent": row.data_authorization,
        "anonymized": row.anonymized,
        "provenance_note": row.data_authorization_note,
        "training_eligible": row.training_eligible,
        "training_triggered": False,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at,
        "authority_effect": "none_professional_feedback_is_not_authoritative_law",
    }


@router.post("/reviews", status_code=status.HTTP_201_CREATED)
def record_learning_review(
    matter_id: str,
    payload: LearningReviewCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review an active-learning example",
        )
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    candidates = build_candidates(db, matter_id)
    candidate = next((item for item in candidates if item.example_id == payload.example_id), None)
    if candidate is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Unknown active-learning example for this matter",
        )
    if payload.owner_approved and not has_professional_authority(db, user, matter_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Owner approval is not permitted")
    if payload.decision in {"corrected", "additional_evidence_requested"} and not (
        payload.correction.strip() or payload.missing_argument.strip()
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A correction or requested missing argument is required for this decision",
        )
    eligibility_candidate = ReviewCandidate(
        example_id=candidate.example_id,
        category=candidate.category,
        confidence=candidate.confidence,
        conflicting_authorities=candidate.conflicting_authorities,
        classification_disagreement=candidate.classification_disagreement,
        unsupported_conclusion=candidate.unsupported_conclusion,
        drafting_quality=candidate.drafting_quality,
        reviewer_disagreement=candidate.reviewer_disagreement,
        consent=payload.consent,
        anonymized=payload.anonymized,
        provenance=payload.provenance.strip(),
        reviewer_note=payload.reviewer_note.strip(),
        training_eligible_flag=payload.mark_training_eligible,
    )
    eligible, blockers = training_eligibility(
        eligibility_candidate, owner_approved=payload.owner_approved
    )
    if payload.decision != "reviewed_verified" and not payload.mark_training_eligible:
        eligible = False
    row = LearningExample(
        matter_id=matter_id,
        regime="matter_active_learning",
        subject_type="active_learning_review",
        subject_reference=payload.example_id,
        original_factual_interpretation=candidate.reviewer_note[:4000],
        staff_correction=payload.correction.strip(),
        advocate_correction=payload.correction.strip(),
        correction_reason=payload.reviewer_note.strip(),
        missing_evidentiary_link=payload.missing_argument.strip(),
        correctness_kind=payload.decision,
        learning_category=payload.category,
        anonymized=payload.anonymized,
        training_eligible=eligible,
        data_authorization=payload.consent,
        data_authorization_note=(
            f"provenance={payload.provenance.strip()}; eligible={eligible}; "
            f"blockers={';'.join(blockers) or 'none'}; training_not_triggered"
        ),
        created_by_id=user.id,
        created_at=datetime.now(UTC),
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "active_learning.review_recorded",
        row.id,
        {
            "example_id": payload.example_id,
            "category": payload.category,
            "decision": payload.decision,
            "consent": payload.consent,
            "anonymized": payload.anonymized,
            "provenance": payload.provenance.strip(),
            "training_eligible": eligible,
            "training_triggered": False,
            "authority_effect": "none",
        },
    )
    db.commit()
    view = _review_view(row)
    view.update(
        {
            "provenance": payload.provenance.strip(),
            "training_blockers": list(blockers),
            "training_enabled": False,
            "training_triggered": False,
        }
    )
    return view
