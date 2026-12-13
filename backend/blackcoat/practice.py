"""Read-only professional practice catalogue endpoints.

Practice knowledge is returned with an explicit authority label. It is never
merged into statutory search results, and the training gate stays visible so a
caller cannot mistake a closed gate for a ready model.
"""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from .auth import CurrentUser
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
