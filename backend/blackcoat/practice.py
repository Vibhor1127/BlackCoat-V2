"""Read-only professional practice catalogue endpoints.

Practice knowledge is returned with an explicit authority label. It is never
merged into statutory search results, and the training gate stays visible so a
caller cannot mistake a closed gate for a ready model.
"""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from .auth import CurrentUser
from .methodology import load_methodology
from .professional import PracticeItem, fine_tuning_gate, load_catalog

router = APIRouter(prefix="/practice", tags=["professional-practice"])


class PracticeItemView(BaseModel):
    kind: str
    id: str
    title: str
    summary: str
    points: list[str]
    statute_refs: list[str]
    jurisdiction: str
    review_status: str
    author: str


class PracticeCatalogView(BaseModel):
    version: str
    authority: str
    notice: str
    coverage: dict[str, int]
    items: list[PracticeItemView]


class TrainingGateView(BaseModel):
    ready: bool
    reasons: list[str]
    reviewed_examples: int
    feedback_entries: int
    benchmark_recall_at_10: float


class InvestigationStepView(BaseModel):
    step: int
    id: str
    title: str
    produces: str
    requires: list[str]


class AuthorizationBoundaryView(BaseModel):
    id: str
    label: str
    requires: str
    ai_may_execute: bool


class VerificationItemView(BaseModel):
    id: str
    claim: str
    pointer: str
    status: str
    blocks_drafting: bool


class MethodologyView(BaseModel):
    version: str
    baseline: str
    captured_on: str
    source: str
    authority: str
    status: str
    notice: str
    investigation_sequence: list[InvestigationStepView]
    fact_classes: list[str]
    matter_stages: list[str]
    review_dimensions: list[str]
    authorization_boundaries: list[AuthorizationBoundaryView]
    verification_items: list[VerificationItemView]


def _item_view(item: PracticeItem) -> PracticeItemView:
    return PracticeItemView(
        kind=item.kind,
        id=item.id,
        title=item.title,
        summary=item.summary,
        points=list(item.points),
        statute_refs=list(item.statute_refs),
        jurisdiction=item.jurisdiction,
        review_status=item.review_status,
        author=item.author,
    )


@router.get("/catalog", response_model=PracticeCatalogView)
def practice_catalog(_user: CurrentUser) -> PracticeCatalogView:
    catalog = load_catalog()
    return PracticeCatalogView(
        version=catalog.version,
        authority=catalog.authority,
        notice=catalog.notice,
        coverage=catalog.coverage(),
        items=[_item_view(item) for item in catalog.items],
    )


@router.get("/methodology", response_model=MethodologyView)
def advocate_methodology(_user: CurrentUser) -> MethodologyView:
    """The advocate method, with its authority label and its open verification queue."""
    method = load_methodology()
    return MethodologyView(
        version=method.version,
        baseline=method.baseline,
        captured_on=method.captured_on,
        source=method.source,
        authority=method.authority,
        status=method.status,
        notice=method.notice,
        investigation_sequence=[
            InvestigationStepView(
                step=step.step,
                id=step.id,
                title=step.title,
                produces=step.produces,
                requires=list(step.requires),
            )
            for step in method.investigation_sequence
        ],
        fact_classes=list(method.fact_classes),
        matter_stages=list(method.matter_stages),
        review_dimensions=list(method.review_dimensions),
        authorization_boundaries=[
            AuthorizationBoundaryView(
                id=item.id,
                label=item.label,
                requires=item.requires,
                ai_may_execute=item.ai_may_execute,
            )
            for item in method.authorization_boundaries
        ],
        verification_items=[
            VerificationItemView(
                id=item.id,
                claim=item.claim,
                pointer=item.pointer,
                status=item.status,
                blocks_drafting=item.blocks_drafting,
            )
            for item in method.verification_items
        ],
    )


@router.get("/methodology/verification-queue", response_model=list[VerificationItemView])
def verification_queue(_user: CurrentUser) -> list[VerificationItemView]:
    """Practitioner claims that a governed source and a reviewer must settle."""
    return [
        VerificationItemView(
            id=item.id,
            claim=item.claim,
            pointer=item.pointer,
            status=item.status,
            blocks_drafting=item.blocks_drafting,
        )
        for item in load_methodology().unverified
    ]


@router.get("/training-gate", response_model=TrainingGateView)
def training_gate(
    _user: CurrentUser,
    feedback_entries: Annotated[int, Query(ge=0)] = 0,
    benchmark_recall_at_10: Annotated[float, Query(ge=0.0, le=1.0)] = 0.0,
) -> TrainingGateView:
    gate = fine_tuning_gate(
        load_catalog(),
        feedback_entries=feedback_entries,
        benchmark_recall_at_10=benchmark_recall_at_10,
    )
    return TrainingGateView(
        ready=gate.ready,
        reasons=list(gate.reasons),
        reviewed_examples=gate.reviewed_examples,
        feedback_entries=gate.feedback_entries,
        benchmark_recall_at_10=gate.benchmark_recall_at_10,
    )
