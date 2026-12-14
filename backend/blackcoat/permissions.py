"""Action-level matter permission matrix (server-side, deny by default)."""

from enum import StrEnum

from .models import MatterRole


class MatterAction(StrEnum):
    MATTER_READ = "matter.read"
    DOCUMENT_READ = "document.read"
    DOCUMENT_WRITE = "document.write"
    DOCUMENT_APPROVE = "document.approve"
    AUDIT_READ = "audit.read"
    MATTER_STAGE_CHANGE = "matter.stage_change"
    CHECKLIST_WRITE = "checklist.write"
    CHECKLIST_REVIEW = "checklist.review"
    WORKFLOW_APPROVE = "workflow.approve"
    INTERVIEW_WRITE = "interview.write"
    INTERVIEW_REVIEW = "interview.review"
    FINDING_WRITE = "finding.write"
    FINDING_REVIEW = "finding.review"


_ALL = frozenset(MatterAction)

# Contribution and approval stay separate: contributors never approve work.
_CONTRIBUTOR = frozenset(
    {
        MatterAction.MATTER_READ,
        MatterAction.DOCUMENT_READ,
        MatterAction.DOCUMENT_WRITE,
        MatterAction.AUDIT_READ,
        MatterAction.MATTER_STAGE_CHANGE,
        MatterAction.CHECKLIST_WRITE,
        MatterAction.INTERVIEW_WRITE,
        MatterAction.FINDING_WRITE,
    }
)

ROLE_ACTIONS: dict[str, frozenset[MatterAction]] = {
    MatterRole.OWNER: _ALL,
    MatterRole.CONTRIBUTOR: _CONTRIBUTOR,
    MatterRole.REVIEWER: frozenset(
        {
            MatterAction.MATTER_READ,
            MatterAction.DOCUMENT_READ,
            MatterAction.AUDIT_READ,
            MatterAction.DOCUMENT_APPROVE,
            MatterAction.MATTER_STAGE_CHANGE,
            MatterAction.CHECKLIST_WRITE,
            MatterAction.CHECKLIST_REVIEW,
            MatterAction.WORKFLOW_APPROVE,
            MatterAction.INTERVIEW_WRITE,
            MatterAction.INTERVIEW_REVIEW,
            MatterAction.FINDING_WRITE,
            MatterAction.FINDING_REVIEW,
        }
    ),
    MatterRole.VIEWER: frozenset({MatterAction.MATTER_READ, MatterAction.DOCUMENT_READ}),
}


def role_allows(matter_role: str, action: MatterAction) -> bool:
    """Unknown roles and unknown actions are denied."""
    return action in ROLE_ACTIONS.get(matter_role, frozenset())
