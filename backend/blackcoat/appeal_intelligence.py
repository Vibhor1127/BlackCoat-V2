"""GST and Income Tax appeal lifecycle records.

Procedural branches are possible options, not a mandatory sequence. This module
never selects a remedy, never concludes that a proceeding is void, never
computes a binding limitation deadline and never hard-codes a pre-deposit rate
as law. Exact Decimal arithmetic is used for money. Where the applicable
statutory rate or condition is not verified in the governed corpus, the
calculation returns ``blocked`` with the missing authority named.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    DelayCondonationRecord,
    Matter,
    PreDepositRecord,
    RemedyAssessment,
)
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}/appeal-intelligence", tags=["appeal-intelligence"])

MONEY = Decimal("0.01")
Regime = Literal["gst", "income_tax_1961", "income_tax_2025"]
TaxHead = Literal["cgst", "sgst", "utgst", "igst", "cess", "tax", "interest", "penalty"]
RemedyOption = Literal[
    "rectification",
    "first_appeal",
    "gstat_appeal",
    "further_judicial_remedy",
    "delay_condonation",
    "stay_application",
    "early_hearing",
    "additional_evidence",
    "pre_deposit_refund_followup",
    "other",
]

PROCEDURAL_BRANCHES: dict[str, list[dict[str, str]]] = {
    "gst": [
        {"key": "scrutiny", "label": "Scrutiny of returns", "stage": "scrutiny"},
        {"key": "asmt10_reply", "label": "ASMT-10 reply", "stage": "scrutiny"},
        {"key": "asmt10_closure", "label": "ASMT-10 closure record", "stage": "scrutiny"},
        {"key": "show_cause", "label": "Show-cause proceedings", "stage": "show_cause"},
        {"key": "drc01_reply", "label": "DRC-01 reply", "stage": "show_cause"},
        {"key": "drc06", "label": "DRC-06 communication", "stage": "adjudication"},
        {"key": "adjudication_drc07", "label": "Adjudication and DRC-07", "stage": "adjudication"},
        {"key": "ex_parte_order", "label": "Ex parte order", "stage": "adjudication"},
        {"key": "rectification", "label": "Rectification", "stage": "post_order"},
        {"key": "first_appeal", "label": "First appeal", "stage": "appeal"},
        {"key": "delay_condonation", "label": "Delay condonation", "stage": "appeal"},
        {"key": "pre_deposit", "label": "Pre-deposit investigation", "stage": "appeal"},
        {"key": "gstat", "label": "GSTAT proceedings", "stage": "tribunal"},
        {"key": "further_judicial_remedy", "label": "Further judicial remedies", "stage": "court"},
        {
            "key": "favourable_order_refund_followup",
            "label": "Favourable order and pre-deposit refund follow-up",
            "stage": "post_order",
        },
    ],
    "income_tax_1961": [
        {"key": "defective_return", "label": "Defective-return proceedings", "stage": "return"},
        {"key": "scrutiny", "label": "Scrutiny assessment", "stage": "assessment"},
        {"key": "reassessment", "label": "Reassessment", "stage": "reassessment"},
        {"key": "best_judgment", "label": "Best judgment assessment", "stage": "assessment"},
        {"key": "ex_parte_order", "label": "Ex parte order", "stage": "assessment"},
        {"key": "rectification", "label": "Rectification", "stage": "post_order"},
        {"key": "first_appeal", "label": "First appeal", "stage": "appeal"},
        {"key": "delay_condonation", "label": "Delay condonation", "stage": "appeal"},
        {"key": "demand_recovery", "label": "Demand recovery", "stage": "recovery"},
        {"key": "stay_application", "label": "Stay application", "stage": "recovery"},
        {"key": "early_hearing", "label": "Early hearing request", "stage": "appeal"},
        {"key": "additional_evidence", "label": "Additional evidence", "stage": "appeal"},
        {"key": "itat", "label": "ITAT proceedings", "stage": "tribunal"},
        {"key": "penalty_dispute", "label": "Penalty dispute", "stage": "penalty"},
    ],
}
PROCEDURAL_BRANCHES["income_tax_2025"] = PROCEDURAL_BRANCHES["income_tax_1961"]


def _branch_regime(regime: str) -> str:
    if regime == "income_tax":
        return "income_tax"
    if regime not in {"gst", "income_tax_1961", "income_tax_2025"}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown regime")
    return regime


def _money(value: object) -> Decimal:
    try:
        amount = Decimal(str(value)).quantize(MONEY, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Amount must be a decimal number") from exc
    if amount < 0:
        raise ValueError("Amount cannot be negative")
    return amount


def _fmt(amount: Decimal) -> str:
    return str(amount.quantize(MONEY, rounding=ROUND_HALF_UP))


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Dates must use ISO form YYYY-MM-DD") from exc


def _audit(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    detail: dict[str, Any],
) -> None:
    db.add(
        AuditEvent(
            event_type=event_type,
            actor_user_id=user.id,
            matter_id=matter_id,
            subject_type=subject_type,
            subject_id=subject_id,
            detail_json=json.dumps(detail, sort_keys=True, separators=(",", ":"), default=str),
        )
    )


def _require_matter(
    db: DbDependency, user: CurrentUser, matter_id: str, action: MatterAction
) -> Matter:
    require_matter_access(db, user, matter_id, action)
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    return matter


def _missing_authority(regime: str) -> list[str]:
    if regime == "gst":
        return [
            "CGST Act, 2017, s. 107(6) pre-deposit rate, limit and conditions are not "
            "professionally verified in the governed corpus"
        ]
    if regime == "income_tax_1961":
        return [
            "Income-tax Act, 1961 appeal, stay and recovery deposit conditions are not "
            "professionally verified in the governed corpus"
        ]
    return [
        "Income-tax Act, 2025 appeal, stay and recovery deposit conditions are not "
        "professionally verified in the governed corpus"
    ]


# --- Procedural branches ---------------------------------------------------


@router.get("/branches")
def list_branches(
    matter_id: str, db: DbDependency, user: CurrentUser, regime: str = "gst"
) -> dict[str, Any]:
    _require_matter(db, user, matter_id, MatterAction.MATTER_READ)
    selected = _branch_regime(regime)
    if selected == "income_tax":
        branches = {
            "income_tax_1961": PROCEDURAL_BRANCHES["income_tax_1961"],
            "income_tax_2025": PROCEDURAL_BRANCHES["income_tax_2025"],
        }
    else:
        branches = {selected: PROCEDURAL_BRANCHES[selected]}
    return {
        "regime": selected,
        "branches": branches,
        "sequence_is_mandatory": False,
        "notice": (
            "Possible procedural branches only. Not every branch applies to every matter, "
            "and no branch is selected automatically."
        ),
    }


# --- Remedy assessments ----------------------------------------------------


class RemedyCreate(BaseModel):
    regime: Regime = "gst"
    proceeding_stage: str = Field(default="", max_length=80)
    remedy_option: RemedyOption
    reasons: list[str] = Field(default_factory=list, max_length=50)
    supporting_evidence: list[str] = Field(default_factory=list, max_length=50)
    unresolved_requirements: list[str] = Field(default_factory=list, max_length=50)


class RemedyDecision(BaseModel):
    decision: Literal["supported_by_advocate", "not_preferred", "deferred"]
    note: str = Field(min_length=3, max_length=4000)
    expected_version: int = Field(ge=1)


def _remedy_view(row: RemedyAssessment) -> dict[str, Any]:
    return {
        "id": row.id,
        "matter_id": row.matter_id,
        "regime": row.regime,
        "proceeding_stage": row.proceeding_stage,
        "remedy_option": row.remedy_option,
        "suitability": row.suitability,
        "reasons": json.loads(row.reasons_json),
        "supporting_evidence": json.loads(row.supporting_evidence_json),
        "unresolved_requirements": json.loads(row.unresolved_requirements_json),
        "professional_decision": row.professional_decision,
        "decision_note": row.decision_note,
        "decided_by_id": row.decided_by_id,
        "decided_at": row.decided_at,
        "version": row.version,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at,
        "remedy_selected_automatically": False,
    }


@router.get("/remedy-assessments")
def list_remedy_assessments(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[dict[str, Any]]:
    _require_matter(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(RemedyAssessment)
        .where(RemedyAssessment.matter_id == matter_id)
        .order_by(RemedyAssessment.created_at)
    ).all()
    return [_remedy_view(row) for row in rows]


@router.post("/remedy-assessments", status_code=status.HTTP_201_CREATED)
def create_remedy_assessment(
    matter_id: str,
    payload: RemedyCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    _require_matter(db, user, matter_id, MatterAction.FINDING_WRITE)
    row = RemedyAssessment(
        matter_id=matter_id,
        regime=payload.regime,
        proceeding_stage=payload.proceeding_stage.strip(),
        remedy_option=payload.remedy_option,
        suitability="not_concluded",
        reasons_json=json.dumps([item.strip() for item in payload.reasons if item.strip()]),
        supporting_evidence_json=json.dumps(
            [item.strip() for item in payload.supporting_evidence if item.strip()]
        ),
        unresolved_requirements_json=json.dumps(
            [item.strip() for item in payload.unresolved_requirements if item.strip()]
        ),
        professional_decision="pending",
        version=1,
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "appeal.remedy_assessment_created",
        "remedy_assessment",
        row.id,
        {"regime": row.regime, "remedy_option": row.remedy_option},
    )
    db.commit()
    return _remedy_view(row)


@router.post("/remedy-assessments/{assessment_id}/decision")
def decide_remedy_assessment(
    matter_id: str,
    assessment_id: str,
    payload: RemedyDecision,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    _require_matter(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to record a remedy decision",
        )
    row = db.scalar(
        select(RemedyAssessment).where(
            RemedyAssessment.id == assessment_id,
            RemedyAssessment.matter_id == matter_id,
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Remedy assessment not found")
    if row.version != payload.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "The remedy assessment changed")
    row.professional_decision = payload.decision
    row.decision_note = payload.note.strip()
    row.decided_by_id = user.id
    row.decided_at = datetime.now(UTC)
    row.version += 1
    _audit(
        db,
        user,
        matter_id,
        "appeal.remedy_assessment_decided",
        "remedy_assessment",
        row.id,
        {"decision": payload.decision, "version": row.version},
    )
    db.commit()
    return _remedy_view(row)


# --- Delay condonation -----------------------------------------------------


class DelayCondonationCreate(BaseModel):
    remedy_assessment_id: str | None = Field(default=None, max_length=36)
    order_date: str = Field(default="", max_length=20)
    communication_date: str = Field(default="", max_length=20)
    statutory_version: str = Field(default="", max_length=200)
    actual_filing_date: str = Field(default="", max_length=20)
    proposed_filing_date: str = Field(default="", max_length=20)
    reasons: list[str] = Field(default_factory=list, max_length=50)
    supporting_evidence: list[str] = Field(default_factory=list, max_length=50)
    affidavit_facts_recorded: bool = False

    @field_validator(
        "order_date", "communication_date", "actual_filing_date", "proposed_filing_date"
    )
    @classmethod
    def _valid_date(cls, value: str) -> str:
        _parse_date(value.strip())
        return value.strip()


def _delay_view(row: DelayCondonationRecord) -> dict[str, Any]:
    return {
        "id": row.id,
        "matter_id": row.matter_id,
        "remedy_assessment_id": row.remedy_assessment_id,
        "order_date": row.order_date,
        "communication_date": row.communication_date,
        "statutory_version": row.statutory_version,
        "actual_filing_date": row.actual_filing_date,
        "proposed_filing_date": row.proposed_filing_date,
        "delay_days": row.delay_days,
        "delay_basis": row.delay_basis,
        "reasons": json.loads(row.reasons_json),
        "supporting_evidence": json.loads(row.evidence_json),
        "affidavit_required": row.affidavit_required,
        "affidavit_facts_recorded": row.affidavit_facts_recorded,
        "advocate_review_state": row.advocate_review_state,
        "missing_information": json.loads(row.missing_information_json),
        "limitation_conclusion": "not_concluded",
        "rectification_does_not_extend_limitation_presumed": False,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at,
    }


@router.get("/delay-condonation")
def list_delay_condonation(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[dict[str, Any]]:
    _require_matter(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(DelayCondonationRecord)
        .where(DelayCondonationRecord.matter_id == matter_id)
        .order_by(DelayCondonationRecord.created_at)
    ).all()
    return [_delay_view(row) for row in rows]


@router.post("/delay-condonation", status_code=status.HTTP_201_CREATED)
def create_delay_condonation(
    matter_id: str,
    payload: DelayCondonationCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    _require_matter(db, user, matter_id, MatterAction.FINDING_WRITE)
    if payload.remedy_assessment_id:
        linked = db.scalar(
            select(RemedyAssessment).where(
                RemedyAssessment.id == payload.remedy_assessment_id,
                RemedyAssessment.matter_id == matter_id,
            )
        )
        if linked is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Remedy assessment not found")
    order_date = _parse_date(payload.order_date)
    communication_date = _parse_date(payload.communication_date)
    filing_date = _parse_date(payload.actual_filing_date or payload.proposed_filing_date)
    delay_days: int | None = None
    delay_basis = "not_calculated"
    if communication_date is not None and filing_date is not None:
        delay_days = max(0, (filing_date - communication_date).days)
        delay_basis = (
            "communication_date_to_actual_filing_date"
            if payload.actual_filing_date
            else "communication_date_to_proposed_filing_date"
        )
    elif order_date is not None and filing_date is not None:
        delay_basis = "order_date_to_filing_date_communication_unverified"
    missing: list[str] = []
    if communication_date is None:
        missing.append("Authenticated communication or service date is not recorded.")
    if filing_date is None:
        missing.append("Actual or proposed appeal filing date is not recorded.")
    if order_date is None:
        missing.append("Order date is not recorded.")
    if not payload.statutory_version.strip():
        missing.append(
            "The relevant statutory version for limitation and condonation is not recorded."
        )
    reasons = [item.strip() for item in payload.reasons if item.strip()]
    evidence = [item.strip() for item in payload.supporting_evidence if item.strip()]
    if not reasons:
        missing.append("No cause of delay is recorded. Do not invent one.")
    if not evidence:
        missing.append("No supporting evidence for the delay is recorded.")
    if not payload.affidavit_facts_recorded:
        missing.append("Affidavit facts are not recorded or verified.")
    if order_date and communication_date and communication_date < order_date:
        missing.append("Recorded communication date is before the order date; verify both dates.")
    affidavit_required = delay_days is not None and delay_days > 0
    missing.append(
        "Binding limitation, exclusion and condonation conditions need governed legal verification."
    )
    row = DelayCondonationRecord(
        matter_id=matter_id,
        remedy_assessment_id=payload.remedy_assessment_id,
        order_date=payload.order_date,
        communication_date=payload.communication_date,
        statutory_version=payload.statutory_version.strip(),
        actual_filing_date=payload.actual_filing_date,
        proposed_filing_date=payload.proposed_filing_date,
        delay_days=delay_days,
        delay_basis=delay_basis,
        reasons_json=json.dumps(reasons),
        evidence_json=json.dumps(evidence),
        affidavit_required=affidavit_required,
        affidavit_facts_recorded=payload.affidavit_facts_recorded,
        advocate_review_state="pending",
        missing_information_json=json.dumps(missing),
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "appeal.delay_condonation_recorded",
        "delay_condonation_record",
        row.id,
        {"delay_days": delay_days, "delay_basis": delay_basis},
    )
    db.commit()
    return _delay_view(row)


# --- Pre-deposit -----------------------------------------------------------


class PreDepositLine(BaseModel):
    tax_head: TaxHead
    component: Literal["tax", "interest", "penalty", "fee", "other"] = "tax"
    admitted_amount: Decimal = Decimal("0")
    disputed_amount: Decimal = Decimal("0")
    previous_deposit_amount: Decimal = Decimal("0")

    _admitted = field_validator("admitted_amount", mode="before")(_money)
    _disputed = field_validator("disputed_amount", mode="before")(_money)
    _previous = field_validator("previous_deposit_amount", mode="before")(_money)


class PreDepositCreate(BaseModel):
    regime: Regime = "gst"
    proceeding_stage: str = Field(default="", max_length=80)
    tax_period: str = Field(default="", max_length=40)
    lines: list[PreDepositLine] = Field(min_length=1, max_length=100)


def _predeposit_view(row: PreDepositRecord) -> dict[str, Any]:
    return {
        "id": row.id,
        "matter_id": row.matter_id,
        "regime": row.regime,
        "proceeding_stage": row.proceeding_stage,
        "tax_period": row.tax_period,
        "tax_head": row.tax_head,
        "component": row.component,
        "admitted_amount": row.admitted_amount,
        "disputed_amount": row.disputed_amount,
        "previous_deposit_amount": row.previous_deposit_amount,
        "demand_total": row.demand_total,
        "calculated_deposit": row.calculated_deposit,
        "calculation_status": row.calculation_status,
        "missing_authority": json.loads(row.missing_authority_json),
        "created_at": row.created_at,
    }


@router.get("/pre-deposit")
def list_pre_deposit(matter_id: str, db: DbDependency, user: CurrentUser) -> list[dict[str, Any]]:
    _require_matter(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(PreDepositRecord)
        .where(PreDepositRecord.matter_id == matter_id)
        .order_by(PreDepositRecord.created_at)
    ).all()
    return [_predeposit_view(row) for row in rows]


@router.post("/pre-deposit/calculate", status_code=status.HTTP_201_CREATED)
def calculate_pre_deposit(
    matter_id: str,
    payload: PreDepositCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    """Record exact component figures; the statutory rate stays blocked."""
    _require_matter(db, user, matter_id, MatterAction.FINDING_WRITE)
    missing = _missing_authority(payload.regime)
    rows: list[PreDepositRecord] = []
    by_head: dict[str, Decimal] = {}
    by_component: dict[str, Decimal] = {}
    total_admitted = Decimal("0")
    total_disputed = Decimal("0")
    total_previous = Decimal("0")
    for line in payload.lines:
        demand_total = line.admitted_amount + line.disputed_amount
        row = PreDepositRecord(
            matter_id=matter_id,
            regime=payload.regime,
            proceeding_stage=payload.proceeding_stage.strip(),
            tax_period=payload.tax_period.strip(),
            tax_head=line.tax_head,
            component=line.component,
            admitted_amount=_fmt(line.admitted_amount),
            disputed_amount=_fmt(line.disputed_amount),
            previous_deposit_amount=_fmt(line.previous_deposit_amount),
            demand_total=_fmt(demand_total),
            calculated_deposit=None,
            calculation_status="blocked",
            missing_authority_json=json.dumps(missing),
            created_by_id=user.id,
        )
        db.add(row)
        rows.append(row)
        by_head[line.tax_head] = by_head.get(line.tax_head, Decimal("0")) + demand_total
        by_component[line.component] = by_component.get(line.component, Decimal("0")) + demand_total
        total_admitted += line.admitted_amount
        total_disputed += line.disputed_amount
        total_previous += line.previous_deposit_amount
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "appeal.pre_deposit_recorded",
        "pre_deposit_record",
        rows[0].id,
        {
            "regime": payload.regime,
            "line_count": len(rows),
            "calculation_status": "blocked",
            "demand_total": _fmt(total_admitted + total_disputed),
        },
    )
    db.commit()
    return {
        "regime": payload.regime,
        "proceeding_stage": payload.proceeding_stage.strip(),
        "tax_period": payload.tax_period.strip(),
        "calculation_status": "blocked",
        "calculated_deposit": None,
        "missing_authority": missing,
        "totals": {
            "admitted_amount": _fmt(total_admitted),
            "disputed_amount": _fmt(total_disputed),
            "previous_deposit_amount": _fmt(total_previous),
            "demand_total": _fmt(total_admitted + total_disputed),
            "by_tax_head": {key: _fmt(value) for key, value in sorted(by_head.items())},
            "by_component": {key: _fmt(value) for key, value in sorted(by_component.items())},
        },
        "records": [_predeposit_view(row) for row in rows],
        "notice": (
            "Exact component totals are recorded. The pre-deposit rate, limit and exceptions "
            "are not verified in the governed corpus, so no deposit amount is calculated. "
            "No practitioner statement is hard-coded as law and no liability is admitted."
        ),
    }
