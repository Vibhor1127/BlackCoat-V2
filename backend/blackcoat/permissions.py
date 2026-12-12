"""Action-level matter permission matrix (server-side, deny by default)."""

from enum import StrEnum

from .models import MatterRole


class MatterAction(StrEnum):
    MATTER_READ = "matter.read"
    DOCUMENT_READ = "document.read"
    DOCUMENT_WRITE = "document.write"
    AUDIT_READ = "audit.read"


_ALL = frozenset(MatterAction)

ROLE_ACTIONS: dict[str, frozenset[MatterAction]] = {
    MatterRole.OWNER: _ALL,
    MatterRole.CONTRIBUTOR: _ALL,
    MatterRole.REVIEWER: frozenset(
        {MatterAction.MATTER_READ, MatterAction.DOCUMENT_READ, MatterAction.AUDIT_READ}
    ),
    MatterRole.VIEWER: frozenset({MatterAction.MATTER_READ, MatterAction.DOCUMENT_READ}),
}


def role_allows(matter_role: str, action: MatterAction) -> bool:
    """Unknown roles and unknown actions are denied."""
    return action in ROLE_ACTIONS.get(matter_role, frozenset())
