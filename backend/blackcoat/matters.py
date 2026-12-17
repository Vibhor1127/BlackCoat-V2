"""Matter endpoints with server-side resource authorization."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .models import AuditEvent, Matter, MatterMembership, UserRole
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
    data_classification: str = "confidential_client"
    data_classification_approved: bool = False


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
        data_classification=matter.data_classification,
        data_classification_approved=bool(
            matter.data_classification_approved_by_id
            and matter.data_classification_approved_at
            and matter.data_classification_basis
        ),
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


class PrivacyClassificationRequest(BaseModel):
    classification: str = Field(
        pattern="^(public_legal|synthetic_evaluation|authorized_anonymized)$"
    )
    basis: str = Field(min_length=20, max_length=500)
    attestation: str = Field(min_length=20, max_length=500)


@router.post("/{matter_id}/privacy-classification", response_model=MatterView)
def set_privacy_classification(
    matter_id: str,
    payload: PrivacyClassificationRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> MatterView:
    """Approve a non-confidential classification with an explicit audited basis.

    Only a matter owner with professional authority or an administrator may
    approve this change. A false declaration cannot be made through a normal
    matter or draft request.
    """
    matter = require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    is_admin = user.role == UserRole.ADMIN
    membership = db.scalar(
        select(MatterMembership).where(
            MatterMembership.matter_id == matter_id,
            MatterMembership.user_id == user.id,
        )
    )
    if not is_admin and not (
        membership is not None
        and membership.matter_role == "owner"
        and membership.professional_authority
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only a professionally authorised matter owner or administrator may approve "
            "a privacy classification.",
        )
    basis = f"{payload.basis.strip()} | attestation: {payload.attestation.strip()}"
    matter.data_classification = payload.classification
    matter.data_classification_basis = basis[:500]
    matter.data_classification_approved_by_id = user.id
    matter.data_classification_approved_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            matter_id=matter.id,
            actor_user_id=user.id,
            event_type="matter.privacy_classification_approved",
            subject_type="matter",
            subject_id=matter.id,
            detail_json=(
                '{"classification":"' + payload.classification + '","external_confidential":false}'
            ),
        )
    )
    db.commit()
    db.refresh(matter)
    return _view(
        matter,
        membership.matter_role if membership else "admin",
        bool(membership.professional_authority) if membership else True,
    )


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
