"""Administrator model configuration, integrated matter report and drafting readiness."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .config import Settings, get_settings
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    AuthorityAssessment,
    FindingEvidence,
    GstReconciliationRun,
    IncomeTaxNote,
    IncomeTaxRun,
    InvestigationFinding,
    InvestigationReportReview,
    LegalAuthorityLink,
    LegalCondition,
    LegalPassage,
    MatterAllegation,
    ModelConfiguration,
    UserRole,
    ValidityCheck,
)
from .nim import NvidiaNimProvider
from .permissions import MatterAction

router = APIRouter(tags=["administration-and-report"])


def _require_admin(user: CurrentUser) -> None:
    if str(user.role) != UserRole.ADMIN:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Administrator role is required for model configuration"
        )


def _audit(
    db: DbDependency,
    user: CurrentUser,
    matter_id: str | None,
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


class NimConfigView(BaseModel):
    provider: str
    enabled: bool
    emergency_disabled: bool
    approved_model: str
    model_revision: str
    capabilities: list[str]
    embedding_dimensions: int | None
    max_prompt_tokens: int
    max_output_tokens: int
    max_monthly_tokens: int
    max_estimated_cost_usd: str
    rate_limit_per_minute: int
    api_key_configured: bool
    api_key_returned: bool = False
    health: dict[str, Any]
    notice: str


class NimConfigUpdate(BaseModel):
    enabled: bool | None = None
    emergency_disable: bool | None = None
    approved_model: str | None = Field(default=None, max_length=200)
    model_revision: str | None = Field(default=None, max_length=120)
    capabilities: list[str] | None = None
    embedding_dimensions: int | None = Field(default=None, ge=1, le=16384)
    max_prompt_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=100_000)
    max_monthly_tokens: int | None = Field(default=None, ge=1)
    max_estimated_cost_usd: Decimal | None = Field(default=None, ge=0)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=600)


def _config(db: DbDependency, user: CurrentUser) -> ModelConfiguration:
    row = db.scalar(select(ModelConfiguration).where(ModelConfiguration.provider == "nvidia_nim"))
    if row is None:
        row = ModelConfiguration(
            provider="nvidia_nim",
            enabled=False,
            emergency_disabled=True,
            approved_model="",
            model_revision="",
            capabilities_json="[]",
            max_estimated_cost_usd="0.00",
            updated_by_id=user.id,
        )
        db.add(row)
        db.flush()
    return row


def _config_view(row: ModelConfiguration, settings: Settings, user: CurrentUser) -> NimConfigView:
    del user
    health = NvidiaNimProvider(settings).health()
    key_present = settings.nim_api_key is not None
    return NimConfigView(
        provider=row.provider,
        enabled=bool(row.enabled) and not row.emergency_disabled and key_present,
        emergency_disabled=row.emergency_disabled,
        approved_model=row.approved_model,
        model_revision=row.model_revision,
        capabilities=json.loads(row.capabilities_json),
        embedding_dimensions=row.embedding_dimensions,
        max_prompt_tokens=row.max_prompt_tokens,
        max_output_tokens=row.max_output_tokens,
        max_monthly_tokens=row.max_monthly_tokens,
        max_estimated_cost_usd=row.max_estimated_cost_usd,
        rate_limit_per_minute=row.rate_limit_per_minute,
        api_key_configured=key_present,
        api_key_returned=False,
        health=health,
        notice=(
            "API keys are read only from server-side environment secrets. They are never "
            "stored, returned or logged here. Live inference also requires an approved "
            "model in the server registry and a completed evaluation."
        ),
    )


@router.get("/admin/ai/config", response_model=NimConfigView)
def get_nim_config(
    db: DbDependency,
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    _csrf: CsrfProtection | None = None,
) -> NimConfigView:
    del _csrf
    _require_admin(user)
    return _config_view(_config(db, user), settings, user)


@router.post("/admin/ai/config", response_model=NimConfigView)
def update_nim_config(
    payload: NimConfigUpdate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
    settings: Annotated[Settings, Depends(get_settings)],
) -> NimConfigView:
    _require_admin(user)
    row = _config(db, user)
    if payload.emergency_disable is True:
        row.emergency_disabled = True
        row.enabled = False
    elif payload.emergency_disable is False:
        row.emergency_disabled = False
    if payload.approved_model is not None:
        row.approved_model = payload.approved_model.strip()
    if payload.model_revision is not None:
        row.model_revision = payload.model_revision.strip()
    if payload.capabilities is not None:
        row.capabilities_json = json.dumps(sorted(set(payload.capabilities)))
    if payload.embedding_dimensions is not None:
        row.embedding_dimensions = payload.embedding_dimensions
    if payload.max_prompt_tokens is not None:
        row.max_prompt_tokens = payload.max_prompt_tokens
    if payload.max_output_tokens is not None:
        row.max_output_tokens = payload.max_output_tokens
    if payload.max_monthly_tokens is not None:
        row.max_monthly_tokens = payload.max_monthly_tokens
    if payload.max_estimated_cost_usd is not None:
        row.max_estimated_cost_usd = str(payload.max_estimated_cost_usd.quantize(Decimal("0.01")))
    if payload.rate_limit_per_minute is not None:
        row.rate_limit_per_minute = payload.rate_limit_per_minute
    if payload.enabled is not None:
        if payload.enabled:
            health = NvidiaNimProvider(settings).health()
            blockers: list[str] = []
            if row.emergency_disabled:
                blockers.append("emergency disablement is active")
            if not row.approved_model:
                blockers.append("no approved model is selected")
            if not row.model_revision:
                blockers.append("model revision is not recorded")
            if not health.get("api_key_present"):
                blockers.append("server-side API key is not configured")
            if not health.get("catalog_verified") or not health.get("model_approved"):
                blockers.append("the selected model is not approved in the server registry")
            if blockers:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Live inference cannot be enabled: " + "; ".join(blockers),
                )
            row.enabled = True
        else:
            row.enabled = False
    row.updated_by_id = user.id
    row.updated_at = datetime.now(UTC)
    db.flush()
    _audit(
        db,
        user,
        None,
        "ai.config_updated",
        "model_configuration",
        row.id,
        {
            "enabled": row.enabled,
            "emergency_disabled": row.emergency_disabled,
            "approved_model": row.approved_model,
            "model_revision": row.model_revision,
            "max_monthly_tokens": row.max_monthly_tokens,
            "max_estimated_cost_usd": row.max_estimated_cost_usd,
            "rate_limit_per_minute": row.rate_limit_per_minute,
        },
    )
    db.commit()
    return _config_view(row, settings, user)


def _latest_run(db: DbDependency, model: Any, matter_id: str) -> Any:
    return db.scalar(
        select(model).where(model.matter_id == matter_id).order_by(model.created_at.desc()).limit(1)
    )


@router.get("/matters/{matter_id}/investigation-report")
def integrated_investigation_report(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> dict[str, Any]:
    """Connect validity, evidence, reconciliation, authorities and remedies."""
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    allegations = db.scalars(
        select(MatterAllegation)
        .where(MatterAllegation.matter_id == matter_id)
        .order_by(MatterAllegation.created_at)
    ).all()
    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at)
    ).all()
    validity = db.scalars(
        select(ValidityCheck)
        .where(ValidityCheck.matter_id == matter_id)
        .order_by(ValidityCheck.check_code)
    ).all()
    conditions = db.scalars(
        select(LegalCondition)
        .where(LegalCondition.matter_id == matter_id)
        .order_by(LegalCondition.created_at)
    ).all()
    links = db.scalars(
        select(LegalAuthorityLink)
        .where(LegalAuthorityLink.matter_id == matter_id)
        .order_by(LegalAuthorityLink.created_at)
    ).all()
    assessments = db.scalars(
        select(AuthorityAssessment).where(AuthorityAssessment.matter_id == matter_id)
    ).all()
    gst_run = _latest_run(db, GstReconciliationRun, matter_id)
    income_run = _latest_run(db, IncomeTaxRun, matter_id)
    notes = db.scalars(select(IncomeTaxNote).where(IncomeTaxNote.matter_id == matter_id)).all()
    latest_run_id = income_run.id if income_run else None
    invalidated = [
        note.id
        for note in notes
        if note.kind.startswith("advocate") and note.run_id != latest_run_id
    ]
    evidence_rows = db.scalars(
        select(FindingEvidence).where(FindingEvidence.finding_id.in_([row.id for row in findings]))
    ).all()
    evidence_index: dict[str, list[dict[str, Any]]] = {}
    for link in evidence_rows:
        evidence_index.setdefault(link.finding_id, []).append(
            {
                "id": link.id,
                "document_id": link.document_id,
                "document_version_id": link.document_version_id,
                "page_number": link.page_number,
                "relevance": link.relevance,
                "note": link.note,
            }
        )
    passage_ids = [link.passage_id for link in links if link.passage_id]
    passages = {
        passage.id: passage
        for passage in db.scalars(
            select(LegalPassage).where(LegalPassage.id.in_(passage_ids))
        ).all()
    }
    authority_index = []
    for link in links:
        passage = passages.get(link.passage_id) if link.passage_id else None
        authority_index.append(
            {
                "link_id": link.id,
                "subject_type": link.subject_type,
                "subject_id": link.subject_id,
                "citation": link.citation,
                "authority_type": link.authority_type,
                "source_id": link.source_id,
                "source_version_id": link.source_version_id,
                "passage_id": link.passage_id,
                "anchor": link.anchor,
                "page_number": link.page_number,
                "paragraph_number": link.paragraph_number,
                "verification_state": link.verification_state,
                "professional_review_state": link.professional_review_state,
                "passage_verified": bool(
                    passage and passage.source_verified and passage.source_authenticated
                ),
                "assessments": [
                    {
                        "role": assessment.role,
                        "binding_state": assessment.binding_state,
                        "similar_facts": assessment.similar_facts,
                        "differing_facts": assessment.differing_facts,
                        "treatment_known": assessment.treatment_known,
                        "passage_supports": assessment.passage_supports,
                    }
                    for assessment in assessments
                    if assessment.authority_link_id == link.id
                ],
            }
        )
    document_index = []
    for row in validity:
        if row.document_id or row.document_version_id:
            document_index.append(
                {
                    "entity_type": "validity_check",
                    "entity_id": row.id,
                    "document_id": row.document_id,
                    "document_version_id": row.document_version_id,
                    "page_number": row.page_number,
                }
            )
    for row in allegations:
        if row.document_id or row.document_version_id:
            document_index.append(
                {
                    "entity_type": "allegation",
                    "entity_id": row.id,
                    "document_id": row.document_id,
                    "document_version_id": row.document_version_id,
                    "page_number": row.page_number,
                }
            )

    reviewed_facts = [row for row in findings if row.review_state == "reviewed"]
    unreviewed_facts = [row for row in findings if row.review_state != "reviewed"]
    supporting_links = [
        link
        for link in links
        if any(
            assessment.authority_link_id == link.id and assessment.role == "supporting"
            for assessment in assessments
        )
    ]
    adverse_links = [
        link
        for link in links
        if any(
            assessment.authority_link_id == link.id and assessment.role == "adverse"
            for assessment in assessments
        )
    ]
    missing_information: list[str] = []
    for check in validity:
        if check.status in {"not_examined", "missing", "not_established"}:
            missing_information.append(f"Validity check {check.check_code}: {check.status}")
    for condition in conditions:
        if condition.status in {"unknown", "open", "unverified"}:
            missing_information.append(f"Legal condition {condition.code}: {condition.status}")
    questions = [
        {"finding_id": row.id, "kind": row.kind, "text": row.text, "review_state": row.review_state}
        for row in findings
        if row.kind in {"legal_issue", "potential_ground", "remedy"}
    ]
    income_sections: dict[str, Any] = {"available": False}
    if income_run is not None:
        income_result = json.loads(income_run.result_json)
        income_sections = {
            "available": True,
            "run_id": income_run.id,
            "financial_year": income_run.financial_year,
            "summary": income_result.get("summary"),
            "unexplained_transaction_count": len(
                income_result.get("unexplained_transaction_report", [])
            ),
            "missing_evidence_count": len(income_result.get("missing_evidence_checklist", [])),
            "review_gate": income_result.get("review_gate"),
        }
    sections = {
        "1_notice_authenticity_and_validity": {
            "checks": [
                {
                    "code": row.check_code,
                    "status": row.status,
                    "finding": row.finding,
                    "version": row.version,
                }
                for row in validity
            ]
        },
        "2_jurisdiction_and_limitation": [
            {
                "code": row.check_code,
                "status": row.status,
                "finding": row.finding,
            }
            for row in validity
            if row.check_code in {"jurisdiction", "limitation", "condonation"}
        ],
        "3_departmental_allegations": [
            {
                "id": row.id,
                "reference": row.reference,
                "text": row.text,
                "provision": row.provision,
                "amount": row.amount,
                "tax_period": row.tax_period,
            }
            for row in allegations
        ],
        "4_client_explanations": [
            {
                "id": row.id,
                "kind": row.kind,
                "text": row.text,
                "review_state": row.review_state,
                "version": row.version,
            }
            for row in findings
            if row.kind in {"client_explanation", "fact"}
        ],
        "5_verified_and_unverified_facts": {
            "reviewed": [
                {"id": row.id, "kind": row.kind, "text": row.text, "version": row.version}
                for row in reviewed_facts
            ],
            "unreviewed": [
                {"id": row.id, "kind": row.kind, "text": row.text} for row in unreviewed_facts
            ],
        },
        "6_documentary_evidence": [
            {"id": row.id, "kind": row.kind, "text": row.text, "version": row.version}
            for row in findings
            if row.kind in {"documentary_evidence", "evidence"}
        ],
        "7_reconciliation": {
            "gst": {
                "available": gst_run is not None,
                "run_id": gst_run.id if gst_run else None,
                "summary": json.loads(gst_run.result_json).get("summary") if gst_run else None,
            },
            "income_tax": income_sections,
        },
        "8_financial_discrepancies": {
            "gst_discrepancy_count": (
                json.loads(gst_run.result_json).get("summary", {}).get("discrepancy_count")
                if gst_run
                else 0
            ),
            "gst_review_required": True if gst_run else False,
            "income_unexplained_count": (
                len(json.loads(income_run.result_json).get("unexplained_transaction_report", []))
                if income_run
                else 0
            ),
        },
        "9_applicable_statutory_provisions": sorted(
            {row.provision for row in allegations if row.provision}
        ),
        "10_supporting_judicial_authorities": [
            {
                "link_id": link.id,
                "source_version_id": link.source_version_id,
                "passage_id": link.passage_id,
                "citation": link.citation,
                "subject_type": link.subject_type,
                "subject_id": link.subject_id,
            }
            for link in supporting_links
        ],
        "11_adverse_judicial_authorities": [
            {
                "link_id": link.id,
                "source_version_id": link.source_version_id,
                "passage_id": link.passage_id,
                "citation": link.citation,
                "subject_type": link.subject_type,
                "subject_id": link.subject_id,
            }
            for link in adverse_links
        ],
        "12_potential_grounds": [
            {
                "id": row.id,
                "text": row.text,
                "review_state": row.review_state,
                "version": row.version,
            }
            for row in findings
            if row.kind in {"potential_ground", "ground"}
        ],
        "13_available_remedies": [
            {"id": row.id, "text": row.text, "review_state": row.review_state}
            for row in findings
            if row.kind == "remedy"
        ],
        "14_missing_information": missing_information,
        "15_questions_for_advocate_discussion": questions,
    }
    blockers: list[str] = []
    if not allegations:
        blockers.append("No departmental allegation is recorded")
    if unreviewed_facts:
        blockers.append(f"{len(unreviewed_facts)} finding(s) are not reviewed")
    if gst_run is None and income_run is None:
        blockers.append("No financial reconciliation run is recorded")
    if adverse_links and not any(
        assessment.role == "adverse" and assessment.treatment_known for assessment in assessments
    ):
        blockers.append("Adverse authorities are not yet addressed")
    bound_runs = {
        "gst_run_id": gst_run.id if gst_run else None,
        "gst_result_sha256": (
            hashlib.sha256(gst_run.result_json.encode("utf-8")).hexdigest() if gst_run else None
        ),
        "gst_bound_at": gst_run.created_at.isoformat() if gst_run else None,
        "income_tax_run_id": income_run.id if income_run else None,
        "income_tax_result_sha256": (
            hashlib.sha256(income_run.result_json.encode("utf-8")).hexdigest()
            if income_run
            else None
        ),
        "income_tax_bound_at": income_run.created_at.isoformat() if income_run else None,
    }
    report_sha256 = hashlib.sha256(
        json.dumps(
            {
                "sections": sections,
                "bound_financial_runs": bound_runs,
                "blockers": blockers,
                # Evidence and authority links are report content. Binding them to the
                # hash makes a point review stale when those records change.
                "traceability": {
                    "evidence_by_finding": {
                        finding_id: sorted(rows, key=lambda row: str(row["id"]))
                        for finding_id, rows in evidence_index.items()
                    },
                    "authority_links": authority_index,
                    "document_anchors": document_index,
                },
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    review_rows = db.scalars(
        select(InvestigationReportReview)
        .where(InvestigationReportReview.matter_id == matter_id)
        .order_by(InvestigationReportReview.created_at)
    ).all()
    reviews = [
        {
            "id": row.id,
            "report_sha256": row.report_sha256,
            "kind": row.kind,
            "section_key": row.section_key,
            "finding_id": row.finding_id,
            "decision": row.decision,
            "note": row.note,
            "author_user_id": row.author_user_id,
            "created_at": row.created_at,
            "stale": row.report_sha256 != report_sha256,
        }
        for row in review_rows
    ]
    return {
        "matter_id": matter_id,
        "report_type": "integrated_professional_investigation_report",
        "generated_at": datetime.now(UTC).isoformat(),
        "report_sha256": report_sha256,
        "bound_financial_runs": bound_runs,
        "invalidated_reviews": invalidated,
        "invalidation_notice": (
            "Advocate notes bound to an older Income Tax run are invalidated when a newer "
            "financial run materially changes the record."
        ),
        "sections": sections,
        "traceability": {
            "evidence_by_finding": evidence_index,
            "authority_links": authority_index,
            "document_anchors": document_index,
        },
        "reviews": reviews,
        "review_state": {
            "stale_reviews": sum(1 for row in reviews if row["stale"]),
            "advocate_reviewed_points": len(
                [
                    row
                    for row in reviews
                    if row["kind"] == "advocate_point_review"
                    and row["decision"] == "approved_point"
                    and not row["stale"]
                ]
            ),
        },
        "blockers": blockers,
        "liability_admitted": False,
        "professional_review_required": True,
        "notice": (
            "Integrated investigation report. It reconstructs the financial story and binds "
            "conclusions to the exact recorded evidence and run versions. It is not a reply, "
            "appeal or filing and admits no liability."
        ),
    }


REPORT_SECTION_KEYS = {
    "1_notice_authenticity_and_validity",
    "2_jurisdiction_and_limitation",
    "3_departmental_allegations",
    "4_client_explanations",
    "5_verified_and_unverified_facts",
    "6_documentary_evidence",
    "7_reconciliation",
    "8_financial_discrepancies",
    "9_statutory_provisions",
    "10_supporting_judicial_authorities",
    "11_adverse_judicial_authorities",
    "12_potential_grounds",
    "13_available_remedies",
    "14_missing_information",
    "15_questions_for_advocate_discussion",
}


class ReportReviewCreate(BaseModel):
    expected_report_sha256: str = Field(min_length=64, max_length=64)
    kind: Literal["staff_preliminary", "advocate_point_review"] = "staff_preliminary"
    section_key: str = Field(min_length=1, max_length=80)
    finding_id: str | None = Field(default=None, max_length=36)
    decision: Literal["prepared", "approved_point", "clarification_needed", "changes_required"] = (
        "prepared"
    )
    note: str = Field(min_length=5, max_length=8000)


@router.post(
    "/matters/{matter_id}/investigation-report/reviews",
    status_code=status.HTTP_201_CREATED,
)
def create_report_review(
    matter_id: str,
    payload: ReportReviewCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if payload.kind == "advocate_point_review" or payload.decision != "prepared":
        require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
        if not has_professional_authority(db, user, matter_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Professional authority is required for an advocate report review",
            )
    if payload.section_key not in REPORT_SECTION_KEYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown report section")
    if payload.finding_id:
        finding = db.scalar(
            select(InvestigationFinding).where(
                InvestigationFinding.id == payload.finding_id,
                InvestigationFinding.matter_id == matter_id,
            )
        )
        if finding is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "Finding does not belong to this matter"
            )
    current = integrated_investigation_report(matter_id, db, user)
    if current["report_sha256"] != payload.expected_report_sha256.casefold():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The investigation report changed after it was read; reload before reviewing",
        )
    review = InvestigationReportReview(
        matter_id=matter_id,
        report_sha256=current["report_sha256"],
        kind=payload.kind,
        section_key=payload.section_key,
        finding_id=payload.finding_id,
        decision=payload.decision,
        note=payload.note.strip(),
        author_user_id=user.id,
    )
    db.add(review)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "report.review_recorded",
        "investigation_report_review",
        review.id,
        {
            "kind": review.kind,
            "section_key": review.section_key,
            "finding_id": review.finding_id,
            "decision": review.decision,
            "report_sha256": review.report_sha256,
        },
    )
    db.commit()
    return {
        "id": review.id,
        "matter_id": review.matter_id,
        "report_sha256": review.report_sha256,
        "kind": review.kind,
        "section_key": review.section_key,
        "finding_id": review.finding_id,
        "decision": review.decision,
        "note": review.note,
        "author_user_id": review.author_user_id,
        "created_at": review.created_at,
        "stale": False,
    }


@router.get("/matters/{matter_id}/drafting-readiness")
def drafting_readiness(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    """Deterministic drafting skeletons from reviewed facts and governed authorities."""
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at)
    ).all()
    reviewed = [row for row in findings if row.review_state == "reviewed"]
    grounds = [row for row in reviewed if row.kind in {"potential_ground", "ground"}]
    facts = [row for row in reviewed if row.kind not in {"legal_issue"}]
    links = db.scalars(
        select(LegalAuthorityLink).where(LegalAuthorityLink.matter_id == matter_id)
    ).all()
    assessments = db.scalars(
        select(AuthorityAssessment).where(AuthorityAssessment.matter_id == matter_id)
    ).all()
    adverse = [
        link
        for link in links
        if any(
            assessment.authority_link_id == link.id and assessment.role == "adverse"
            for assessment in assessments
        )
    ]
    adverse_addressed = (
        all(
            any(
                assessment.authority_link_id == link.id
                and assessment.role == "adverse"
                and assessment.treatment_known
                for assessment in assessments
            )
            for link in adverse
        )
        if adverse
        else False
    )
    blockers: list[str] = []
    if not facts:
        blockers.append("No professionally reviewed facts are recorded")
    if not grounds:
        blockers.append("No professionally reviewed grounds are recorded")
    if not links:
        blockers.append("No governed legal authority is linked")
    if adverse and not adverse_addressed:
        blockers.append("Adverse authorities are not analysed")
    unreviewed = [row for row in findings if row.review_state != "reviewed"]
    if unreviewed:
        blockers.append(f"{len(unreviewed)} finding(s) remain unreviewed and are excluded")
    chain = [
        {
            "step": "FACT",
            "source_finding_ids": [row.id for row in facts],
            "text": [row.text for row in facts],
        },
        {
            "step": "EVIDENCE",
            "note": "Each fact is bound to its evidence links, document version and page.",
            "source_finding_ids": [row.id for row in facts],
        },
        {
            "step": "LEGAL_ISSUE",
            "items": [
                {"finding_id": row.id, "text": row.text}
                for row in reviewed
                if row.kind == "legal_issue"
            ],
        },
        {
            "step": "STATUTORY_PROVISION",
            "note": "Provision text and version are taken from the governed source link.",
            "authority_links": [
                {
                    "link_id": link.id,
                    "citation": link.citation,
                    "verification_state": link.verification_state,
                    "professional_review_state": link.professional_review_state,
                }
                for link in links
                if link.subject_type == "finding"
            ],
        },
        {
            "step": "VERIFIED_AUTHORITY",
            "authority_links": [
                {
                    "link_id": link.id,
                    "citation": link.citation,
                    "source_version_id": link.source_version_id,
                    "passage_id": link.passage_id,
                    "verification_state": link.verification_state,
                    "professional_review_state": link.professional_review_state,
                }
                for link in links
                if link.passage_id
                and link.verification_state in {"source_authentic", "professionally_verified"}
                and link.professional_review_state in {"approved", "professionally_verified"}
            ],
        },
        {
            "step": "APPLICATION_TO_FACTS",
            "grounds": [{"finding_id": row.id, "text": row.text} for row in grounds],
        },
        {
            "step": "COUNTERARGUMENT",
            "adverse_authority_links": [
                {"link_id": link.id, "citation": link.citation} for link in adverse
            ],
            "addressed": adverse_addressed,
        },
        {
            "step": "REMEDY",
            "items": [
                {"finding_id": row.id, "text": row.text} for row in findings if row.kind == "remedy"
            ],
        },
    ]
    return {
        "matter_id": matter_id,
        "status": "draft_skeleton_ready" if not blockers else "draft_blocked",
        "filing_ready": False,
        "filing_permitted": False,
        "notice": (
            "Deterministic drafting skeleton only. It is not ready for filing while any "
            "required fact, authority or professional review is unresolved. BlackCoat never "
            "files or sends a draft."
        ),
        "required_chain": [
            "FACT",
            "EVIDENCE",
            "LEGAL_ISSUE",
            "STATUTORY_PROVISION",
            "VERIFIED_AUTHORITY",
            "APPLICATION_TO_FACTS",
            "COUNTERARGUMENT",
            "REMEDY",
        ],
        "skeletons": {
            "statement_of_facts": [row.text for row in facts],
            "chronology": [
                {
                    "finding_id": row.id,
                    "text": row.text,
                    "created_at": row.created_at.isoformat(),
                }
                for row in facts
            ],
            "preliminary_objections": [
                row.text for row in reviewed if row.kind in {"preliminary_objection", "legal_issue"}
            ],
            "grounds_of_appeal": [row.text for row in grounds],
            "prayer": [row.text for row in findings if row.kind == "remedy"],
        },
        "chain": chain,
        "unresolved_finding_ids": [row.id for row in unreviewed],
        "blockers": blockers,
    }
