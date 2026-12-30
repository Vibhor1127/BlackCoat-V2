"""Read-only, matter-authorized audit ledger API."""

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from .auth import CurrentUser, DbDependency
from .matters import require_matter_access
from .models import AuditEvent
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/audit-events", tags=["audit"])


class AuditEventView(BaseModel):
    id: str
    event_type: str
    actor_user_id: str | None
    matter_id: str | None
    subject_type: str
    subject_id: str
    detail_json: str


@router.get("", response_model=list[AuditEventView])
def list_audit_events(
    matter_id: str,
    db: DbDependency,
    user: CurrentUser,
) -> list[AuditEventView]:
    require_matter_access(db, user, matter_id, MatterAction.AUDIT_READ)
    events = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.matter_id == matter_id)
        .order_by(AuditEvent.occurred_at, AuditEvent.id)
    ).all()
    return [AuditEventView.model_validate(event, from_attributes=True) for event in events]
