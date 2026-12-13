"""Professional practice knowledge, kept separate from statutory law.

This module holds the project owner's practice knowledge: workflows, issue
categories, drafting guidelines, reference examples and controlled feedback.
It is an experience layer, not an authority layer. Nothing here can be cited as
law, and nothing here is returned by statutory retrieval, which reads only the
governed passage tables.

A fine-tuning gate stays closed until there are enough reviewed examples,
enough controlled feedback and a measured retrieval baseline. No model is
trained by this module.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PracticeKind = Literal[
    "workflows",
    "issue_categories",
    "drafting_guidelines",
    "reference_examples",
    "feedback_channels",
]
ReviewStatus = Literal["draft", "reviewed", "approved", "rejected"]
ALLOWED_STATUS = {"draft", "reviewed", "approved", "rejected"}
ALLOWED_KINDS: tuple[PracticeKind, ...] = (
    "workflows",
    "issue_categories",
    "drafting_guidelines",
    "reference_examples",
    "feedback_channels",
)
REVIEWER_ROLES = {"advocate", "chartered_accountant", "tax_practitioner"}

DEFAULT_CATALOG = (
    Path(__file__).resolve().parents[2] / "data" / "professional" / "practice_catalog.json"
)


class PracticeError(ValueError):
    """The practice catalogue breaks the separation between practice and law."""


@dataclass(frozen=True)
class PracticeItem:
    kind: PracticeKind
    id: str
    title: str
    summary: str
    points: tuple[str, ...]
    statute_refs: tuple[str, ...]
    jurisdiction: str
    review_status: str
    author: str

    @property
    def citable_as_law(self) -> bool:
        return False


@dataclass(frozen=True)
class PracticeCatalog:
    version: str
    authority: str
    notice: str
    items: tuple[PracticeItem, ...]

    def of_kind(self, kind: PracticeKind) -> tuple[PracticeItem, ...]:
        return tuple(item for item in self.items if item.kind == kind)

    def get(self, kind: PracticeKind, item_id: str) -> PracticeItem | None:
        return next((item for item in self.items if item.kind == kind and item.id == item_id), None)

    @property
    def approved(self) -> tuple[PracticeItem, ...]:
        return tuple(item for item in self.items if item.review_status == "approved")

    def coverage(self) -> dict[str, int]:
        return {kind: len(self.of_kind(kind)) for kind in ALLOWED_KINDS}


def load_catalog(path: str | Path | None = None) -> PracticeCatalog:
    payload = json.loads(Path(path or DEFAULT_CATALOG).read_text(encoding="utf-8"))
    authority = payload.get("authority")
    if authority != "professional_experience":
        raise PracticeError("practice catalogue must declare professional_experience authority")
    items: list[PracticeItem] = []
    for kind in ALLOWED_KINDS:
        for raw in payload.get(kind, ()):
            status = raw.get("review_status", "draft")
            if status not in ALLOWED_STATUS:
                raise PracticeError(f"{kind} {raw.get('id')} has an invalid review status")
            if not raw.get("id") or not raw.get("title"):
                raise PracticeError(f"{kind} entry is missing an id or title")
            items.append(
                PracticeItem(
                    kind=kind,
                    id=raw["id"],
                    title=raw["title"],
                    summary=raw.get("summary", ""),
                    points=tuple(raw.get("points", ())),
                    statute_refs=tuple(raw.get("statute_refs", ())),
                    jurisdiction=raw.get("jurisdiction", "India"),
                    review_status=status,
                    author=raw.get("author", "project_owner_brief"),
                )
            )
    if not items:
        raise PracticeError("practice catalogue is empty")
    return PracticeCatalog(
        version=str(payload.get("version", "unversioned")),
        authority=authority,
        notice=payload.get("notice", ""),
        items=tuple(items),
    )


def assert_practice_not_law(item: PracticeItem) -> None:
    if item.citable_as_law:
        raise PracticeError("practice items are never legal authority")


def classify_issue(catalog: PracticeCatalog, question: str) -> PracticeItem | None:
    """Match a question to one practice issue category by its keywords.

    The match only chooses a workflow for a human. It never adds legal support
    to an answer, and a miss returns None instead of guessing.
    """
    normalised = " ".join(question.casefold().split())
    best: tuple[int, PracticeItem] | None = None
    for item in catalog.of_kind("issue_categories"):
        hits = sum(1 for keyword in item.points if keyword.casefold() in normalised)
        if hits and (best is None or hits > best[0]):
            best = (hits, item)
    return best[1] if best else None


@dataclass(frozen=True)
class ProfessionalFeedback:
    issue_category: str
    reviewer_role: str
    summary: str
    consent_to_store: bool
    contains_client_data: bool
    suggested_guideline: str | None = None


def validate_feedback(feedback: ProfessionalFeedback) -> ProfessionalFeedback:
    """Accept only consented, de-identified practice feedback."""
    if feedback.reviewer_role not in REVIEWER_ROLES:
        raise PracticeError(f"reviewer role {feedback.reviewer_role!r} is not accepted")
    if not feedback.consent_to_store:
        raise PracticeError("feedback requires explicit consent to store")
    if feedback.contains_client_data:
        raise PracticeError("feedback must not contain client data")
    if len(feedback.summary.strip()) < 20:
        raise PracticeError("feedback summary is too short to review")
    return feedback


@dataclass(frozen=True)
class TrainingGate:
    ready: bool
    reasons: tuple[str, ...]
    reviewed_examples: int
    feedback_entries: int
    benchmark_recall_at_10: float


MIN_REVIEWED_EXAMPLES = 200
MIN_FEEDBACK_ENTRIES = 50
MIN_BENCHMARK_RECALL = 0.9


def fine_tuning_gate(
    catalog: PracticeCatalog,
    *,
    feedback_entries: int,
    benchmark_recall_at_10: float,
) -> TrainingGate:
    """The gate stays closed until reviewed data and a baseline both exist."""
    reviewed = len(catalog.approved)
    reasons: list[str] = []
    if reviewed < MIN_REVIEWED_EXAMPLES:
        reasons.append(
            f"only {reviewed} approved practice items; "
            f"at least {MIN_REVIEWED_EXAMPLES} are required"
        )
    if feedback_entries < MIN_FEEDBACK_ENTRIES:
        reasons.append(
            f"only {feedback_entries} controlled feedback entries; "
            f"at least {MIN_FEEDBACK_ENTRIES} are required"
        )
    if benchmark_recall_at_10 < MIN_BENCHMARK_RECALL:
        reasons.append(
            f"retrieval baseline recall@10 {benchmark_recall_at_10:.3f} is below "
            f"{MIN_BENCHMARK_RECALL:.3f}"
        )
    covered = {item.id for item in catalog.of_kind("issue_categories")}
    reviewed_categories = {item.id for item in catalog.approved if item.kind == "issue_categories"}
    if covered - reviewed_categories:
        reasons.append("some issue categories have no reviewed workflow")
    return TrainingGate(
        ready=not reasons,
        reasons=tuple(reasons),
        reviewed_examples=reviewed,
        feedback_entries=feedback_entries,
        benchmark_recall_at_10=benchmark_recall_at_10,
    )
