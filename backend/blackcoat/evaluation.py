"""Independent professional evaluation workspace for synthetic scenarios.

An advocate scores each scenario criterion out of ten, records point-wise
corrections and explanation, and keeps three knowledge layers separate:

* professional experience;
* approved learning examples; and
* authoritative law.

The module never starts fine-tuning, reinforcement learning or transfer
learning, and never updates production weights. ``training_triggered`` is
always false.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import has_professional_authority, require_matter_access
from .models import Matter, ProfessionalEvaluation
from .permissions import MatterAction

router = APIRouter(tags=["professional-evaluation"])

SCENARIOS_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "evaluation"
    / "professional_evaluation_scenarios.json"
)

CRITERIA: tuple[str, ...] = (
    "notice_understanding",
    "factual_integrity",
    "financial_accuracy",
    "statutory_applicability",
    "citation_authenticity_and_support",
    "adverse_authority_coverage",
    "procedural_analysis",
    "drafting_coherence",
    "missing_grounds",
    "professional_usefulness",
)
CRITERIA_WEIGHTS: dict[str, float] = {name: 10.0 for name in CRITERIA}
CRITICAL_CRITERIA = {
    "factual_integrity",
    "statutory_applicability",
    "citation_authenticity_and_support",
}


class PointCorrection(BaseModel):
    criterion: str = Field(min_length=3, max_length=80)
    point: str = Field(min_length=5, max_length=2000)
    correction: str = Field(min_length=2, max_length=4000)
    explanation: str = Field(default="", max_length=4000)


class EvaluationCreate(BaseModel):
    scenario_id: str = Field(min_length=3, max_length=120)
    scores: dict[str, int]
    point_corrections: list[PointCorrection] = Field(default_factory=list, max_length=100)
    explanation: str = Field(default="", max_length=8000)
    experience_notes: str = Field(default="", max_length=8000)
    learning_example_notes: str = Field(default="", max_length=8000)
    authoritative_law_notes: str = Field(default="", max_length=8000)
    reviewer_role: str = Field(default="advocate", max_length=60)


def _load_scenarios() -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    return payload


def _scenario_index() -> dict[str, dict[str, Any]]:
    payload = _load_scenarios()
    scenarios = payload.get("scenarios", payload if isinstance(payload, list) else [])
    return {str(item.get("id")): item for item in scenarios if item.get("id")}


def _view(row: ProfessionalEvaluation) -> dict[str, Any]:
    return {
        "id": row.id,
        "matter_id": row.matter_id,
        "scenario_id": row.scenario_id,
        "scenario_version": row.scenario_version,
        "reviewer_user_id": row.reviewer_user_id,
        "reviewer_role": row.reviewer_role,
        "scores": json.loads(row.scores_json),
        "total_score": row.total_score,
        "critical_failures": json.loads(row.critical_failures_json),
        "point_corrections": json.loads(row.point_corrections_json),
        "explanation": row.explanation,
        "experience_notes": row.experience_notes,
        "learning_example_notes": row.learning_example_notes,
        "authoritative_law_notes": row.authoritative_law_notes,
        "training_triggered": row.training_triggered,
        "created_at": row.created_at,
        "knowledge_separation_notice": (
            "Professional experience, approved learning examples and authoritative law "
            "remain separate layers. This evaluation never starts training or updates "
            "production weights."
        ),
    }


@router.get("/professional-evaluations/scenarios")
def list_evaluation_scenarios(_user: CurrentUser) -> dict[str, Any]:
    payload = _load_scenarios()
    scenarios = payload.get("scenarios", payload if isinstance(payload, list) else [])
    return {
        "version": payload.get("version", "unversioned"),
        "notice": payload.get("notice", ""),
        "criteria": [
            {"key": key, "label": key.replace("_", " ").title(), "max_score": 10}
            for key in CRITERIA
        ],
        "critical_criteria": sorted(CRITICAL_CRITERIA),
        "scenarios": scenarios,
        "training_enabled": False,
    }


@router.get("/matters/{matter_id}/professional-evaluations")
def list_evaluations(matter_id: str, db: DbDependency, user: CurrentUser) -> list[dict[str, Any]]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(ProfessionalEvaluation)
        .where(ProfessionalEvaluation.matter_id == matter_id)
        .order_by(ProfessionalEvaluation.created_at, ProfessionalEvaluation.id)
    ).all()
    return [_view(row) for row in rows]


@router.post(
    "/matters/{matter_id}/professional-evaluations",
    status_code=status.HTTP_201_CREATED,
)
def create_evaluation(
    matter_id: str,
    payload: EvaluationCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to record an advocate evaluation",
        )
    if db.get(Matter, matter_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    scenarios = _scenario_index()
    scenario = scenarios.get(payload.scenario_id)
    if scenario is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown evaluation scenario")
    unknown = set(payload.scores) - set(CRITERIA)
    missing = set(CRITERIA) - set(payload.scores)
    if unknown or missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"All criteria are required. unknown={sorted(unknown)} missing={sorted(missing)}",
        )
    for key, value in payload.scores.items():
        if not isinstance(value, int) or value < 0 or value > 10:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"Score for {key} must be an integer from 0 to 10",
            )
    total = int(round(sum(payload.scores[key] * CRITERIA_WEIGHTS[key] for key in CRITERIA)))
    critical: list[str] = []
    for key in CRITICAL_CRITERIA:
        if payload.scores[key] < 7:
            critical.append(f"{key}:score_below_7")
    for item in payload.point_corrections:
        if item.criterion not in CRITERIA:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"Point correction uses unknown criterion {item.criterion}",
            )
    row = ProfessionalEvaluation(
        matter_id=matter_id,
        scenario_id=payload.scenario_id,
        scenario_version=str(scenario.get("version") or _load_scenarios().get("version", "")),
        reviewer_user_id=user.id,
        reviewer_role=payload.reviewer_role.strip() or "advocate",
        scores_json=json.dumps(payload.scores, sort_keys=True, separators=(",", ":")),
        total_score=total,
        critical_failures_json=json.dumps(critical, separators=(",", ":")),
        point_corrections_json=json.dumps(
            [item.model_dump() for item in payload.point_corrections],
            sort_keys=True,
            separators=(",", ":"),
        ),
        explanation=payload.explanation.strip(),
        experience_notes=payload.experience_notes.strip(),
        learning_example_notes=payload.learning_example_notes.strip(),
        authoritative_law_notes=payload.authoritative_law_notes.strip(),
        training_triggered=False,
        created_at=datetime.now(UTC),
    )
    db.add(row)
    db.flush()
    db.add(
        _audit_event(
            user.id,
            matter_id,
            "professional_evaluation.recorded",
            "professional_evaluation",
            row.id,
            {
                "scenario_id": row.scenario_id,
                "total_score": row.total_score,
                "critical_failures": critical,
                "training_triggered": False,
            },
        )
    )
    db.commit()
    return _view(row)


def _audit_event(
    actor_id: str,
    matter_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, object],
):
    from .models import AuditEvent

    return AuditEvent(
        event_type=event_type,
        actor_user_id=actor_id,
        matter_id=matter_id,
        subject_type=subject_type,
        subject_id=subject_id,
        detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":")),
    )
