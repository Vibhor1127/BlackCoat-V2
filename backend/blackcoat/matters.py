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
    stage: str
    matter_role: str | None = None
    professional_authority: bool = False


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


def has_professional_authority(db: DbDependency, user: CurrentUser, matter_id: str) -> bool:
    """Professional authority is granted, never inferred from ownership.

    An owner administers the matter. Only a membership that was explicitly marked
    as professionally authorised may approve a legal finding or a strategy.
    """
    if user.role == UserRole.ADMIN:
        return True
    membership = db.scalar(
        select(MatterMembership).where(
            MatterMembership.matter_id == matter_id,
            MatterMembership.user_id == user.id,
        )
    )
    if membership is None or not membership.professional_authority:
        return False
    return role_allows(membership.matter_role, MatterAction.FINDING_REVIEW)


def _view(
    matter: Matter, matter_role: str | None, professional_authority: bool = False
) -> MatterView:
    return MatterView(
        id=matter.id,
        reference=matter.reference,
        title=matter.title,
        jurisdiction=matter.jurisdiction,
        active=matter.active,
        stage=matter.stage or "notice_received",
        matter_role=matter_role,
        professional_authority=professional_authority,
    )


@router.get("", response_model=list[MatterView])
def list_matters(db: DbDependency, user: CurrentUser) -> list[MatterView]:
    query = select(Matter).where(Matter.active.is_(True)).order_by(Matter.reference)
    is_admin = user.role == UserRole.ADMIN
    if not is_admin:
        query = query.join(MatterMembership).where(MatterMembership.user_id == user.id)
    matters = db.scalars(query).all()
    memberships: dict[str, MatterMembership] = {}
    if not is_admin:
        membership_rows = db.scalars(
            select(MatterMembership).where(MatterMembership.user_id == user.id)
        ).all()
        memberships = {row.matter_id: row for row in membership_rows}
    views: list[MatterView] = []
    for matter in matters:
        membership = memberships.get(matter.id)
        views.append(
            _view(
                matter,
                "admin" if is_admin else (membership.matter_role if membership else None),
                is_admin or bool(membership and membership.professional_authority),
            )
        )
    return views


@router.get("/{matter_id}", response_model=MatterView)
def get_matter(matter_id: str, db: DbDependency, user: CurrentUser) -> MatterView:
    matter = require_matter_access(db, user, matter_id)
    if user.role == UserRole.ADMIN:
        return _view(matter, "admin", True)
    membership = db.scalar(
        select(MatterMembership).where(
            MatterMembership.matter_id == matter_id,
            MatterMembership.user_id == user.id,
        )
    )
    return _view(
        matter,
        membership.matter_role if membership else None,
        bool(membership and membership.professional_authority),
    )
