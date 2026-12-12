"""Matter endpoints with server-side resource authorization."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from .auth import CurrentUser, DbDependency
from .models import Matter, MatterMembership, UserRole
from .permissions import MatterAction, role_allows

router = APIRouter(prefix="/matters", tags=["matters"])


class MatterView(BaseModel):
    id: str
    reference: str
    title: str
    jurisdiction: str
    active: bool


def require_matter_access(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    action: MatterAction = MatterAction.MATTER_READ,
) -> Matter:
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    if user.role != UserRole.ADMIN:
        membership = db.scalar(
            select(MatterMembership).where(
                MatterMembership.matter_id == matter_id,
                MatterMembership.user_id == user.id,
            )
        )
        if membership is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
        if not role_allows(membership.matter_role, action):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Action not permitted for matter role")
    return matter


@router.get("", response_model=list[MatterView])
def list_matters(db: DbDependency, user: CurrentUser) -> list[MatterView]:
    query = select(Matter).where(Matter.active.is_(True)).order_by(Matter.reference)
    if user.role != UserRole.ADMIN:
        query = query.join(MatterMembership).where(MatterMembership.user_id == user.id)
    matters = db.scalars(query).all()
    return [MatterView.model_validate(matter, from_attributes=True) for matter in matters]


@router.get("/{matter_id}", response_model=MatterView)
def get_matter(matter_id: str, db: DbDependency, user: CurrentUser) -> MatterView:
    matter = require_matter_access(db, user, matter_id)
    return MatterView.model_validate(matter, from_attributes=True)
