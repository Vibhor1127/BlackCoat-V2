"""Version period selection for current and historical law.

A source hash proves what document was acquired. It does not prove that the
document is in force. Applicability is computed from version status and
effective dates, and professional review is reported separately.
"""

from datetime import UTC, date, datetime, time
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import LegalSourceVersion

VERIFIED_STATES = ("source_authentic", "professionally_verified")
Applicability = Literal["current", "historical", "not_yet_effective", "superseded", "repealed"]


def at_date(value: date | datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return datetime.combine(value, time.min, tzinfo=UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def version_applicability(version: LegalSourceVersion, at: datetime) -> Applicability:
    start = _aware(version.effective_from)
    end = _aware(version.effective_to)
    if version.version_status == "repealed":
        return "repealed"
    if start is not None and start > at:
        return "not_yet_effective"
    if end is not None and end <= at:
        return "historical"
    if version.version_status != "current":
        return "historical"
    return "current"


def select_version(
    db: Session,
    source_id: str,
    *,
    as_of: date | datetime | None = None,
    include_historical: bool = False,
) -> tuple[LegalSourceVersion | None, Applicability | None]:
    """Return the best version for the requested date.

    With a date, the version in force on that date wins. Without a date, only
    a version marked current can win. Historical versions are returned only
    when explicitly requested and no current version exists.
    """
    moment = at_date(as_of)
    statement = select(LegalSourceVersion).where(
        LegalSourceVersion.source_id == source_id,
        LegalSourceVersion.verification_state.in_(VERIFIED_STATES),
        LegalSourceVersion.professional_review_state != "rejected",
    )
    if as_of is not None:
        statement = statement.where(
            or_(
                LegalSourceVersion.effective_from.is_(None),
                LegalSourceVersion.effective_from <= moment,
            ),
            or_(
                LegalSourceVersion.effective_to.is_(None),
                LegalSourceVersion.effective_to > moment,
            ),
        )
        statement = statement.order_by(
            LegalSourceVersion.effective_from.desc().nullslast(),
            LegalSourceVersion.retrieved_at.desc(),
        )
    else:
        statement = statement.where(LegalSourceVersion.version_status == "current")
        statement = statement.order_by(
            LegalSourceVersion.effective_from.desc().nullslast(),
            LegalSourceVersion.retrieved_at.desc(),
        )
    version = db.scalar(statement.limit(1))
    if version is not None:
        return version, version_applicability(version, moment)
    if not include_historical:
        return None, None
    fallback = db.scalar(
        select(LegalSourceVersion)
        .where(
            LegalSourceVersion.source_id == source_id,
            LegalSourceVersion.verification_state.in_(VERIFIED_STATES),
            LegalSourceVersion.professional_review_state != "rejected",
        )
        .order_by(LegalSourceVersion.effective_from.desc().nullslast())
        .limit(1)
    )
    if fallback is None:
        return None, None
    return fallback, version_applicability(fallback, moment)


def current_version(db: Session, source_id: str) -> LegalSourceVersion | None:
    version, _ = select_version(db, source_id)
    return version
