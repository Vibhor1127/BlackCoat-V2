"""Matter-scoped GST reconciliation runs."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .gst_reconciliation import DemandInput, GstRecord, reconcile_gst
from .matters import require_matter_access
from .models import AuditEvent, GstReconciliationRun
from .permissions import MatterAction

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
    db.commit()
    return _view(row)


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
    row = db.scalar(
        select(GstReconciliationRun).where(
            GstReconciliationRun.id == run_id, GstReconciliationRun.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reconciliation run not found")
    return _view(row)
