"""Advocate methodology baseline, kept as reviewable professional knowledge.

The baseline records how a practising tax advocate investigates a matter. It is
experience, not law: nothing here is citable, nothing here enters statutory
retrieval, and every statutory pointer stays in the verification queue until a
governed source and a reviewer settle it.

The loader fails closed. A baseline that skips an investigation step, omits a
fact class, reorders the matter lifecycle or marks a claim verified without a
governed source is rejected, so a partial file cannot pretend to be the method.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ALLOWED_VERIFICATION_STATUS = {"unverified", "partially_verified", "verified", "contradicted"}
MIN_INVESTIGATION_STEPS = 20
REQUIRED_FACT_CLASSES = (
    "verified_fact",
    "client_reported_fact",
    "staff_observation",
    "departmental_allegation",
    "ai_hypothesis",
    "advocate_approved_conclusion",
    "unresolved_question",
)
REQUIRED_STAGES = (
    "notice_received",
    "client_interview",
    "advocate_discussion",
    "strategy_approval",
    "professional_drafting",
    "independent_review",
    "final_approval",
    "case_closure_and_approved_learning",
)
REQUIRED_REVIEW_DIMENSIONS = (
    "citation_authenticity",
    "temporal_applicability",
    "financial_calculations",
    "unaddressed_adverse_authority",
    "inappropriate_admissions",
)

DEFAULT_METHODOLOGY = (
    Path(__file__).resolve().parents[2] / "data" / "professional" / "advocate_methodology_v1.json"
)


class MethodologyError(ValueError):
    """The methodology baseline is incomplete, unsafe or claims authority."""


@dataclass(frozen=True)
class InvestigationStep:
    step: int
    id: str
    title: str
    stage: str
    produces: str
    requires: tuple[str, ...]

    @property
    def citable_as_law(self) -> bool:
        return False


@dataclass(frozen=True)
class VerificationItem:
    id: str
    claim: str
    pointer: str
    status: str

    @property
    def blocks_drafting(self) -> bool:
        """An unsettled claim may inform research, never a final citation."""
        return self.status != "verified"


@dataclass(frozen=True)
class AuthorizationBoundary:
    id: str
    label: str
    requires: str

    @property
    def ai_may_execute(self) -> bool:
        return False


@dataclass(frozen=True)
class Methodology:
    version: str
    baseline: str
    captured_on: str
    source: str
    authority: str
    status: str
    notice: str
    investigation_sequence: tuple[InvestigationStep, ...]
    fact_classes: tuple[str, ...]
    matter_stages: tuple[str, ...]
    stage_titles: tuple[tuple[str, str], ...]
    review_dimensions: tuple[str, ...]
    authorization_boundaries: tuple[AuthorizationBoundary, ...]
    verification_items: tuple[VerificationItem, ...]

    def step(self, step_id: str) -> InvestigationStep | None:
        return next((item for item in self.investigation_sequence if item.id == step_id), None)

    def stage_for(self, step_id: str) -> str:
        step = self.step(step_id)
        if step is None:
            raise MethodologyError(f"unknown investigation step {step_id!r}")
        return step.stage

    def title_for(self, stage: str) -> str:
        return dict(self.stage_titles).get(stage, stage)

    def stage_index(self, stage: str) -> int | None:
        try:
            return self.matter_stages.index(stage)
        except ValueError:
            return None

    def boundary(self, action: str) -> AuthorizationBoundary | None:
        return next((item for item in self.authorization_boundaries if item.id == action), None)

    @property
    def unverified(self) -> tuple[VerificationItem, ...]:
        return tuple(item for item in self.verification_items if item.status != "verified")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise MethodologyError(message)


def load_methodology(path: str | Path | None = None) -> Methodology:
    """Load and validate the baseline, cached in process until the file changes.

    The baseline is static configuration. Redis is not used for it. The cache key
    includes the file modification time and size, so an edited baseline is read
    again without a restart, and a bad edit still fails closed.
    """
    resolved = Path(path or DEFAULT_METHODOLOGY)
    stat = resolved.stat()
    return _load_cached(str(resolved), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=4)
def _load_cached(_path: str, _mtime_ns: int, _size: int) -> Methodology:
    payload = json.loads(Path(_path).read_text(encoding="utf-8"))
    _require(
        payload.get("authority") == "professional_experience",
        "methodology must declare professional_experience authority",
    )
    _require(bool(payload.get("version")), "methodology is missing a version")
    _require(bool(payload.get("baseline")), "methodology is missing a baseline name")

    raw_steps = payload.get("investigation_sequence") or []
    _require(bool(raw_steps), "methodology has no investigation sequence")
    _require(
        len(raw_steps) >= MIN_INVESTIGATION_STEPS,
        f"methodology has {len(raw_steps)} investigation steps; "
        f"at least {MIN_INVESTIGATION_STEPS} are required",
    )
    steps: list[InvestigationStep] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_steps, start=1):
        _require(raw.get("step") == index, f"investigation step {index} is out of order")
        step_id = raw.get("id")
        _require(bool(step_id), f"investigation step {index} has no id")
        _require(step_id not in seen, f"investigation step id {step_id!r} is duplicated")
        _require(bool(raw.get("title")), f"investigation step {step_id!r} has no title")
        seen.add(step_id)
        steps.append(
            InvestigationStep(
                step=index,
                id=step_id,
                title=raw["title"],
                stage=raw.get("stage", ""),
                produces=raw.get("produces", ""),
                requires=tuple(raw.get("requires", ())),
            )
        )
    for step in steps:
        for dependency in step.requires:
            _require(dependency in seen, f"step {step.id!r} requires unknown step {dependency!r}")

    fact_classes = tuple(payload.get("fact_classes") or [])
    fact_ids = tuple(item.get("id") if isinstance(item, dict) else item for item in fact_classes)
    for required in REQUIRED_FACT_CLASSES:
        _require(required in fact_ids, f"fact class {required!r} is missing")

    stages = tuple(payload.get("matter_stages") or [])
    _require(len(set(stages)) == len(stages), "matter stages contain a duplicate")
    for required in REQUIRED_STAGES:
        _require(required in stages, f"matter stage {required!r} is missing")
    for step in steps:
        _require(bool(step.stage), f"investigation step {step.id!r} has no stage")
        _require(
            step.stage in stages,
            f"investigation step {step.id!r} names unknown stage {step.stage!r}",
        )

    raw_titles = payload.get("stage_titles") or {}
    titles = tuple((str(stage), str(raw_titles.get(stage, ""))) for stage in stages)
    for stage, title in titles:
        _require(bool(title), f"matter stage {stage!r} has no title")

    dimensions = tuple(payload.get("review_dimensions") or [])
    for required in REQUIRED_REVIEW_DIMENSIONS:
        _require(required in dimensions, f"review dimension {required!r} is missing")

    boundaries: list[AuthorizationBoundary] = []
    for raw in payload.get("authorization_boundaries") or []:
        _require(bool(raw.get("id")), "authorization boundary has no id")
        _require(
            raw.get("requires") == "advocate_approval",
            f"boundary {raw.get('id')!r} must require advocate approval",
        )
        boundaries.append(
            AuthorizationBoundary(
                id=raw["id"], label=raw.get("label", ""), requires=raw["requires"]
            )
        )
    _require(bool(boundaries), "methodology has no authorization boundaries")

    items: list[VerificationItem] = []
    for raw in payload.get("verification_items") or []:
        status = raw.get("status", "unverified")
        _require(
            status in ALLOWED_VERIFICATION_STATUS,
            f"verification item {raw.get('id')!r} has an unknown status",
        )
        _require(bool(raw.get("pointer")), f"verification item {raw.get('id')!r} has no pointer")
        if status == "verified":
            _require(
                bool(raw.get("verified_against")),
                f"verification item {raw.get('id')!r} claims verified without a governed source",
            )
        items.append(
            VerificationItem(
                id=raw.get("id", ""),
                claim=raw.get("claim", ""),
                pointer=raw.get("pointer", ""),
                status=status,
            )
        )

    return Methodology(
        version=str(payload["version"]),
        baseline=str(payload["baseline"]),
        captured_on=str(payload.get("captured_on", "")),
        source=str(payload.get("source", "")),
        authority=str(payload["authority"]),
        status=str(payload.get("status", "draft")),
        notice=str(payload.get("notice", "")),
        investigation_sequence=tuple(steps),
        fact_classes=fact_ids,
        matter_stages=stages,
        stage_titles=titles,
        review_dimensions=dimensions,
        authorization_boundaries=tuple(boundaries),
        verification_items=tuple(items),
    )
