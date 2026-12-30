"""Matter-scoped GST reconciliation runs."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .gst_reconciliation import DemandInput, GstRecord, reconcile_gst
from .matters import has_professional_authority, require_matter_access
from .models import AuditEvent, GstReconciliationNote, GstReconciliationRun
from .permissions import MatterAction
from .workflow import invalidate_approvals

router = APIRouter(prefix="/matters/{matter_id}/reconciliation", tags=["gst-reconciliation"])


class RunCreate(BaseModel):
    tax_period: str | None = Field(default=None, max_length=40)
    records: list[GstRecord] = Field(min_length=1, max_length=5000)
    demand: DemandInput | None = None


class RunView(BaseModel):
    id: str
    matter_id: str
    tax_period: str | None
    status: str
    created_by_id: str
    created_at: datetime
    input: dict
    result: dict


def _view(row: GstReconciliationRun) -> RunView:
    return RunView(
        id=row.id,
        matter_id=row.matter_id,
        tax_period=row.tax_period,
        status=row.status,
        created_by_id=row.created_by_id,
        created_at=row.created_at,
        input=json.loads(row.input_json),
        result=json.loads(row.result_json),
    )


@router.post("/runs", response_model=RunView, status_code=status.HTTP_201_CREATED)
def create_run(
    matter_id: str,
    payload: RunCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> RunView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    try:
        result = reconcile_gst(payload.records, payload.demand, payload.tax_period)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ValidationError as exc:  # pragma: no cover - FastAPI validates the payload first
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    stored_input = payload.model_dump(mode="json", exclude_none=True)
    row = GstReconciliationRun(
        matter_id=matter_id,
        tax_period=payload.tax_period,
        status="completed",
        input_json=json.dumps(stored_input, sort_keys=True, separators=(",", ":")),
        result_json=json.dumps(result, sort_keys=True, separators=(",", ":")),
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    db.add(
        AuditEvent(
            event_type="reconciliation.run_created",
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type="gst_reconciliation_run",
            subject_id=row.id,
            detail_json=json.dumps(
                {
                    "record_count": result["summary"]["record_count"],
                    "discrepancy_count": result["summary"]["discrepancy_count"],
                    "gross_potential_revenue_impact": result["summary"][
                        "gross_potential_revenue_impact"
                    ],
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
    )
    invalidate_approvals(
        db,
        matter_id,
        "A new GST financial reconciliation run changed the financial record",
        user.id,
        broad=True,
    )
    db.commit()
    return _view(row)


class NoteCreate(BaseModel):
    kind: Literal["staff_observation", "advocate_review"] = "staff_observation"
    text: str = Field(min_length=10, max_length=8000)
    decision: (
        Literal[
            "reviewed_with_observations",
            "clarification_needed",
            "further_evidence_required",
            "no_liability_admitted",
        ]
        | None
    ) = None


class NoteView(BaseModel):
    id: str
    run_id: str
    kind: str
    decision: str | None
    text: str
    author_user_id: str
    created_at: datetime


@router.get("/runs/{run_id}/notes", response_model=list[NoteView])
def list_notes(matter_id: str, run_id: str, db: DbDependency, user: CurrentUser) -> list[NoteView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    _run(db, matter_id, run_id)
    rows = db.scalars(
        select(GstReconciliationNote)
        .where(GstReconciliationNote.run_id == run_id, GstReconciliationNote.matter_id == matter_id)
        .order_by(GstReconciliationNote.created_at)
    ).all()
    return [NoteView.model_validate(row, from_attributes=True) for row in rows]


@router.post("/runs/{run_id}/notes", response_model=NoteView, status_code=status.HTTP_201_CREATED)
def add_note(
    matter_id: str,
    run_id: str,
    payload: NoteCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> NoteView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    _run(db, matter_id, run_id)
    if payload.kind == "advocate_review":
        require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
        if not has_professional_authority(db, user, matter_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Professional authority is required to record an advocate review",
            )
        if payload.decision is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "An advocate review needs a recorded decision",
            )
    elif payload.decision is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A staff observation cannot carry a professional decision",
        )
    row = GstReconciliationNote(
        run_id=run_id,
        matter_id=matter_id,
        kind=payload.kind,
        decision=payload.decision,
        text=payload.text.strip(),
        author_user_id=user.id,
    )
    db.add(row)
    db.flush()
    db.add(
        AuditEvent(
            event_type="reconciliation.note_added",
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type="gst_reconciliation_note",
            subject_id=row.id,
            detail_json=json.dumps(
                {"run_id": run_id, "kind": payload.kind, "decision": payload.decision},
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
    )
    db.commit()
    return NoteView.model_validate(row, from_attributes=True)


@router.get("/scenarios", response_model=list[dict])
def list_scenarios(matter_id: str, db: DbDependency, user: CurrentUser) -> list[dict]:
    """Return labelled synthetic regression fixtures for the workspace."""
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "evaluation"
        / "gst_reconciliation_scenarios.json"
    )
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No synthetic scenarios are installed")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [
        {"notice": payload.get("notice", ""), **scenario}
        for scenario in payload.get("scenarios", [])
    ]


def _run(db: DbDependency, matter_id: str, run_id: str) -> GstReconciliationRun:
    row = db.scalar(
        select(GstReconciliationRun).where(
            GstReconciliationRun.id == run_id, GstReconciliationRun.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reconciliation run not found")
    return row


@router.get("/runs", response_model=list[RunView])
def list_runs(matter_id: str, db: DbDependency, user: CurrentUser) -> list[RunView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(GstReconciliationRun)
        .where(GstReconciliationRun.matter_id == matter_id)
        .order_by(GstReconciliationRun.created_at)
    ).all()
    return [_view(row) for row in rows]


@router.get("/runs/{run_id}", response_model=RunView)
def get_run(matter_id: str, run_id: str, db: DbDependency, user: CurrentUser) -> RunView:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return _view(_run(db, matter_id, run_id))
