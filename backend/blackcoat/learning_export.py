"""Gated export of professionally reviewed learning examples.

The export prepares de-identified instruction, contrastive and learning-to-rank
datasets for future experiments. It never starts training, never includes
unauthorized or un-anonymized confidential records, and never treats feedback
as authoritative law.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from .auth import CurrentUser, DbDependency
from .matters import require_matter_access
from .models import LearningExample, Matter
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/learning", tags=["active-learning"])

EXPORT_VERSION = "learning_export_v1"


def _provenance_present(row: LearningExample) -> bool:
    note = (row.data_authorization_note or "").casefold()
    match = re.search(r"provenance=([^;]+)", note)
    if not match:
        return False
    value = match.group(1).strip()
    return bool(value) and value not in {"none", "missing", "unknown"}


def export_learning_records(
    examples: list[LearningExample],
    *,
    matter_classification: str,
    allow_anonymized_confidential: bool = False,
) -> dict[str, Any]:
    """Return gated SFT, contrastive and LTR views; never triggers training."""
    confidential = matter_classification in {"confidential_client", "restricted"}
    gates = {
        "training_triggered": False,
        "owner_approval_required": True,
        "requires_consent": True,
        "requires_anonymization": True,
        "requires_provenance": True,
        "requires_training_eligible_flag": True,
        "confidential_excluded_by_default": True,
        "confidential_override_used": bool(confidential and allow_anonymized_confidential),
    }
    eligible: list[LearningExample] = []
    excluded: list[dict[str, Any]] = []
    for row in examples:
        blockers: list[str] = []
        if not row.training_eligible:
            blockers.append("not_training_eligible")
        if not row.data_authorization:
            blockers.append("consent_missing")
        if not row.anonymized:
            blockers.append("anonymization_not_recorded")
        if not _provenance_present(row):
            blockers.append("provenance_missing")
        if confidential and not allow_anonymized_confidential:
            blockers.append("confidential_matter_excluded_by_default")
        if row.correctness_kind not in {
            "reviewed_verified",
            "corrected",
            "rejected",
            "additional_evidence_requested",
        }:
            blockers.append("unknown_review_decision")
        if blockers:
            excluded.append({"example_id": row.subject_reference, "reasons": blockers})
            continue
        eligible.append(row)

    sft: list[dict[str, Any]] = []
    contrastive: list[dict[str, Any]] = []
    ltr_rows: list[dict[str, Any]] = []
    for row in eligible:
        primary = (row.advocate_correction or row.correction_reason or row.staff_correction).strip()
        original = (row.original_ai_suggestion or row.original_factual_interpretation or "").strip()
        sft.append(
            {
                "example_id": row.subject_reference,
                "category": row.learning_category,
                "decision": row.correctness_kind,
                "instruction_context": original[:4000],
                "target_output": primary[:4000],
                "correction_reason": row.correction_reason[:2000],
                "missing_argument": row.missing_evidentiary_link[:2000],
                "provenance": row.data_authorization_note[:500],
                "authority_effect": "none",
            }
        )
        negative = row.staff_correction.strip()
        if not negative and row.correctness_kind == "rejected":
            negative = original
        contrastive.append(
            {
                "example_id": row.subject_reference,
                "anchor": row.original_factual_interpretation[:4000] or original[:4000],
                "positive": primary[:4000],
                "negative": negative[:4000] if negative and negative != primary else None,
                "category": row.learning_category,
                "decision": row.correctness_kind,
            }
        )
        ltr_rows.append(
            {
                "group": f"{row.regime}:{row.subject_reference}",
                "example_id": row.subject_reference,
                "category": row.learning_category,
                "relevance": 2 if row.correctness_kind == "reviewed_verified" else 1,
                "decision": row.correctness_kind,
                "provenance": row.data_authorization_note[:500],
            }
        )
    return {
        "export_version": EXPORT_VERSION,
        "gates": gates,
        "counts": {
            "considered": len(examples),
            "exported": len(eligible),
            "excluded": len(excluded),
        },
        "views": {
            "instruction_tuning": sft,
            "contrastive_retrieval": contrastive,
            "learning_to_rank": ltr_rows,
        },
        "excluded": excluded,
        "notice": (
            "Prepared learning data only. No training is enabled or triggered, no confidential "
            "record is exported by default and professional feedback is not authoritative law."
        ),
    }


@router.get("/export")
def get_learning_export(
    matter_id: str,
    db: DbDependency,
    user: CurrentUser,
    allow_anonymized_confidential: bool = False,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    if (
        matter.data_classification in {"confidential_client", "restricted"}
        and allow_anonymized_confidential
        and not matter.data_classification_approved_by_id
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Confidential export override requires an approved matter classification record.",
        )
    rows = db.scalars(
        select(LearningExample)
        .where(
            LearningExample.matter_id == matter_id,
            LearningExample.subject_type == "active_learning_review",
        )
        .order_by(LearningExample.created_at, LearningExample.id)
    ).all()
    result = export_learning_records(
        list(rows),
        matter_classification=matter.data_classification,
        allow_anonymized_confidential=allow_anonymized_confidential,
    )
    return {"matter_id": matter_id, **result}
