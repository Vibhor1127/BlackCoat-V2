"""Matter-scoped Income Tax, financial import and learning-example routes."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .config import get_settings
from .financial_import import ADAPTERS, batch_duplicate_keys, preview_import
from .income_tax import (
    IncomeTaxInvestigationInput,
    investigate_income_tax,
)
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    FinancialImportBatch,
    IncomeTaxNote,
    IncomeTaxRun,
    LearningExample,
)
from .permissions import MatterAction
from .storage import Storage, get_storage
from .workflow import invalidate_approvals

router = APIRouter(prefix="/matters/{matter_id}", tags=["financial-workspace"])
StorageDependency = Depends(get_storage)
SettingsDependency = Depends(get_settings)


class IncomeTaxRunCreate(IncomeTaxInvestigationInput):
    pass


class IncomeTaxRunView(BaseModel):
    id: str
    matter_id: str
    financial_year: str
    assessment_year: str
    status: str
    created_by_id: str
    created_at: datetime
    input: dict[str, Any]
    result: dict[str, Any]


class IncomeTaxNoteCreate(BaseModel):
    transaction_id: str | None = Field(default=None, max_length=80)
    kind: Literal["staff_observation", "advocate_correction", "advocate_review"] = (
        "staff_observation"
    )
    decision: str | None = Field(default=None, max_length=60)
    text: str = Field(min_length=5, max_length=8000)


class IncomeTaxNoteView(BaseModel):
    id: str
    run_id: str
    matter_id: str
    transaction_id: str | None
    kind: str
    decision: str | None
    text: str
    author_user_id: str
    created_at: datetime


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


def _income_run_view(row: IncomeTaxRun) -> IncomeTaxRunView:
    return IncomeTaxRunView(
        id=row.id,
        matter_id=row.matter_id,
        financial_year=row.financial_year,
        assessment_year=row.assessment_year,
        status=row.status,
        created_by_id=row.created_by_id,
        created_at=row.created_at,
        input=json.loads(row.input_json),
        result=json.loads(row.result_json),
    )


@router.post(
    "/income-tax/runs",
    response_model=IncomeTaxRunView,
    status_code=status.HTTP_201_CREATED,
)
def create_income_tax_run(
    matter_id: str,
    payload: IncomeTaxRunCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> IncomeTaxRunView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    try:
        result = investigate_income_tax(payload)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    stored_input = payload.model_dump(mode="json", exclude_none=True)
    row = IncomeTaxRun(
        matter_id=matter_id,
        financial_year=payload.financial_year,
        assessment_year=payload.assessment_year,
        status="completed",
        input_json=json.dumps(stored_input, sort_keys=True, separators=(",", ":")),
        result_json=json.dumps(result, sort_keys=True, separators=(",", ":")),
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "income_tax.run_created",
        "income_tax_run",
        row.id,
        {
            "financial_year": payload.financial_year,
            "transaction_count": len(payload.bank_transactions),
            "bank_credit_total": result["summary"]["bank_credit_total"],
            "unexplained_credit_total": result["summary"]["unexplained_credit_total"],
        },
    )
    invalidate_approvals(
        db,
        matter_id,
        "A new Income Tax financial run changed the financial record",
        user.id,
        broad=True,
    )
    db.commit()
    return _income_run_view(row)


def _income_run(db: DbDependency, matter_id: str, run_id: str) -> IncomeTaxRun:
    row = db.scalar(
        select(IncomeTaxRun).where(IncomeTaxRun.id == run_id, IncomeTaxRun.matter_id == matter_id)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Income Tax run not found")
    return row


@router.get("/income-tax/runs", response_model=list[IncomeTaxRunView])
def list_income_tax_runs(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[IncomeTaxRunView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(IncomeTaxRun)
        .where(IncomeTaxRun.matter_id == matter_id)
        .order_by(IncomeTaxRun.created_at)
    ).all()
    return [_income_run_view(row) for row in rows]


@router.get("/income-tax/runs/{run_id}", response_model=IncomeTaxRunView)
def get_income_tax_run(
    matter_id: str, run_id: str, db: DbDependency, user: CurrentUser
) -> IncomeTaxRunView:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return _income_run_view(_income_run(db, matter_id, run_id))


@router.get("/income-tax/runs/{run_id}/notes", response_model=list[IncomeTaxNoteView])
def list_income_tax_notes(
    matter_id: str, run_id: str, db: DbDependency, user: CurrentUser
) -> list[IncomeTaxNoteView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    _income_run(db, matter_id, run_id)
    rows = db.scalars(
        select(IncomeTaxNote)
        .where(IncomeTaxNote.run_id == run_id, IncomeTaxNote.matter_id == matter_id)
        .order_by(IncomeTaxNote.created_at)
    ).all()
    return [IncomeTaxNoteView.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/income-tax/runs/{run_id}/notes",
    response_model=IncomeTaxNoteView,
    status_code=status.HTTP_201_CREATED,
)
def add_income_tax_note(
    matter_id: str,
    run_id: str,
    payload: IncomeTaxNoteCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> IncomeTaxNoteView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    run = _income_run(db, matter_id, run_id)
    if payload.kind in {"advocate_review", "advocate_correction"}:
        require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
        if not has_professional_authority(db, user, matter_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Professional authority is required to record an advocate correction or review",
            )
    if payload.transaction_id:
        result = json.loads(run.result_json)
        known = {row["transaction_id"] for row in result.get("day_book", [])}
        if payload.transaction_id not in known:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "The transaction is not part of this investigation run",
            )
    row = IncomeTaxNote(
        run_id=run_id,
        matter_id=matter_id,
        transaction_id=payload.transaction_id,
        kind=payload.kind,
        decision=payload.decision,
        text=payload.text.strip(),
        author_user_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "income_tax.note_added",
        "income_tax_note",
        row.id,
        {"run_id": run_id, "kind": payload.kind, "transaction_id": payload.transaction_id},
    )
    db.commit()
    return IncomeTaxNoteView.model_validate(row, from_attributes=True)


@router.get("/income-tax/scenarios", response_model=list[dict])
def income_tax_scenarios(matter_id: str, db: DbDependency, user: CurrentUser) -> list[dict]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    path = Path(__file__).resolve().parents[2] / "data" / "evaluation" / "income_tax_scenarios.json"
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No synthetic scenarios are installed")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [{"notice": payload.get("notice", ""), **row} for row in payload.get("scenarios", [])]


@router.get("/financial-imports/adapters", response_model=list[dict])
def import_adapters(matter_id: str, db: DbDependency, user: CurrentUser) -> list[dict]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return [
        {
            "key": adapter.key,
            "label": adapter.label,
            "target": adapter.target,
            "required": list(adapter.required),
            "optional": list(adapter.optional),
            "supported": adapter.supported,
            "requires_review": adapter.requires_review,
            "note": adapter.note,
        }
        for adapter in ADAPTERS.values()
    ]


def _known_keys(
    db: DbDependency, matter_id: str, adapter: str, exclude_batch: str | None = None
) -> set[str]:
    keys: set[str] = set()
    rows = db.scalars(
        select(FinancialImportBatch).where(
            FinancialImportBatch.matter_id == matter_id,
            FinancialImportBatch.status == "confirmed",
            FinancialImportBatch.adapter == adapter,
        )
    ).all()
    for row in rows:
        if exclude_batch and row.id == exclude_batch:
            continue
        preview = json.loads(row.preview_json)
        keys |= batch_duplicate_keys(preview)
    return keys


@router.post("/financial-imports/preview")
async def preview_financial_import(
    matter_id: str,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
    file: UploadFile = File(...),  # noqa: B008
    adapter: str = Form(...),
    column_mapping: str = Form("{}"),
    date_format: str = Form("%Y-%m-%d"),
    tax_period: str = Form(""),
) -> dict:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if adapter not in ADAPTERS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown import adapter")
    try:
        mapping = json.loads(column_mapping or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "column_mapping must be JSON"
        ) from exc
    if not isinstance(mapping, dict):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "column_mapping must be a JSON object"
        )
    data = await file.read(10 * 1024 * 1024 + 1)
    filename = (file.filename or "upload").replace("\\", "/").split("/")[-1]
    known = _known_keys(db, matter_id, adapter)
    try:
        preview = preview_import(
            data,
            filename=filename,
            adapter_key=adapter,
            column_mapping={str(k): str(v) for k, v in mapping.items()},
            date_format=date_format,
            tax_period=tax_period.strip(),
            known_duplicates=known,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    preview["original_filename"] = filename
    preview["adapter"] = adapter
    preview["matter_id"] = matter_id
    _audit(
        db,
        user,
        matter_id,
        "financial_import.previewed",
        "financial_import",
        preview["sha256"][:36],
        {
            "adapter": adapter,
            "filename": filename,
            "sha256": preview["sha256"],
            "accepted_count": preview["accepted_count"],
            "rejected_count": preview["rejected_count"],
            "duplicate_count": preview["duplicate_count"],
        },
    )
    db.commit()
    return preview


class ImportConfirmRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    adapter: str = Field(min_length=1, max_length=60)
    sha256: str = Field(min_length=64, max_length=64)
    column_mapping: dict[str, str] = Field(min_length=1)
    date_format: str = Field(default="%Y-%m-%d", max_length=40)
    tax_period: str = Field(default="", max_length=20)
    confirmed: bool = False


@router.post(
    "/financial-imports/confirm",
    status_code=status.HTTP_201_CREATED,
)
async def confirm_financial_import(
    matter_id: str,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
    file: UploadFile = File(...),  # noqa: B008
    filename: str = Form(...),
    adapter: str = Form(...),
    sha256_expected: str = Form(..., alias="sha256"),
    column_mapping: str = Form("{}"),
    date_format: str = Form("%Y-%m-%d"),
    tax_period: str = Form(""),
    confirmed: bool = Form(False),
    storage: Storage = Depends(get_storage),  # noqa: B008
) -> dict:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    try:
        mapping = json.loads(column_mapping or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "column_mapping must be JSON"
        ) from exc
    if not isinstance(mapping, dict):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "column_mapping must be a JSON object"
        )
    if confirmed is not True:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Explicit confirmation is required before an import is saved",
        )
    if adapter not in ADAPTERS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown import adapter")
    data = await file.read(10 * 1024 * 1024 + 1)
    sha256 = hashlib.sha256(data).hexdigest()
    if sha256 != sha256_expected:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "The confirmed file does not match the previewed SHA-256",
        )
    existing = db.scalar(
        select(FinancialImportBatch).where(
            FinancialImportBatch.matter_id == matter_id,
            FinancialImportBatch.sha256 == sha256,
            FinancialImportBatch.adapter == adapter,
            FinancialImportBatch.status == "confirmed",
        )
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This file and adapter are already confirmed for this matter",
        )
    try:
        preview = preview_import(
            data,
            filename=filename,
            adapter_key=adapter,
            column_mapping={str(k): str(v) for k, v in mapping.items()},
            date_format=date_format,
            tax_period=tax_period.strip(),
            known_duplicates=_known_keys(db, matter_id, adapter),
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if not preview["ready_to_confirm"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No accepted row is available to confirm; review rejected rows first",
        )
    batch = FinancialImportBatch(
        matter_id=matter_id,
        adapter=adapter,
        original_filename=filename,
        media_type="application/octet-stream",
        sha256=sha256,
        status="confirmed",
        mapping_json=json.dumps(mapping, sort_keys=True),
        preview_json=json.dumps(preview, sort_keys=True, separators=(",", ":")),
        confirmed_by_id=user.id,
        created_by_id=user.id,
        confirmed_at=datetime.now(UTC),
    )
    db.add(batch)
    db.flush()
    key = f"matters/{matter_id}/imports/{batch.id}/original"
    try:
        storage.put(key, data)
        batch.storage_key = key
        _audit(
            db,
            user,
            matter_id,
            "financial_import.confirmed",
            "financial_import_batch",
            batch.id,
            {
                "adapter": adapter,
                "sha256": sha256,
                "accepted_count": preview["accepted_count"],
                "rejected_count": preview["rejected_count"],
                "duplicate_count": preview["duplicate_count"],
                "row_count": preview["row_count"],
            },
        )
        invalidate_approvals(
            db,
            matter_id,
            "A confirmed financial import changed the financial record",
            user.id,
            broad=True,
        )
        db.commit()
    except Exception:
        db.rollback()
        if storage.exists(key):
            storage.delete(key)
        raise
    return {
        "id": batch.id,
        "matter_id": matter_id,
        "adapter": adapter,
        "original_filename": filename,
        "sha256": sha256,
        "status": "confirmed",
        "storage_key": key,
        "accepted_rows": preview["accepted_rows"],
        "rejected_rows": preview["rejected_rows"],
        "duplicate_rows": preview["duplicate_rows"],
        "rejected_count": preview["rejected_count"],
        "duplicate_count": preview["duplicate_count"],
        "original_preserved": True,
        "requires_review": preview["requires_review"],
        "notice": (
            "Import confirmed. Original file and row lineage are preserved. Imported "
            "values are accounting data, not taxability findings."
        ),
    }


class ImportBatchView(BaseModel):
    id: str
    matter_id: str
    adapter: str
    original_filename: str
    media_type: str
    sha256: str
    storage_key: str
    status: str
    mapping: dict[str, Any]
    preview: dict[str, Any]
    confirmed_by_id: str | None
    created_by_id: str
    created_at: datetime
    confirmed_at: datetime | None


@router.get("/financial-imports", response_model=list[ImportBatchView])
def list_financial_imports(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[ImportBatchView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(FinancialImportBatch)
        .where(FinancialImportBatch.matter_id == matter_id)
        .order_by(FinancialImportBatch.created_at)
    ).all()
    return [
        ImportBatchView(
            id=row.id,
            matter_id=row.matter_id,
            adapter=row.adapter,
            original_filename=row.original_filename,
            media_type=row.media_type,
            sha256=row.sha256,
            storage_key=row.storage_key,
            status=row.status,
            mapping=json.loads(row.mapping_json),
            preview=json.loads(row.preview_json),
            confirmed_by_id=row.confirmed_by_id,
            created_by_id=row.created_by_id,
            created_at=row.created_at,
            confirmed_at=row.confirmed_at,
        )
        for row in rows
    ]


LEARNING_CATEGORIES = {
    "staff_preliminary_finding",
    "advocate_correction",
    "rejected_argument",
    "missing_evidentiary_link",
    "drafting_structure",
    "citation_error",
    "reasoning_improvement",
    "professional_preference",
    "counterargument",
}


class LearningExampleCreate(BaseModel):
    regime: Literal["gst", "income_tax", "general"] = "income_tax"
    subject_type: str = Field(default="transaction", max_length=40)
    subject_reference: str = Field(default="", max_length=120)
    original_financial_classification: str = Field(default="", max_length=120)
    original_factual_interpretation: str = Field(default="", max_length=4000)
    original_ai_suggestion: str = Field(default="", max_length=4000)
    staff_correction: str = Field(default="", max_length=4000)
    advocate_correction: str = Field(default="", max_length=4000)
    correction_reason: str = Field(min_length=5, max_length=4000)
    supporting_evidence: str = Field(default="", max_length=4000)
    applicable_law: str = Field(default="", max_length=4000)
    accepted_argument: bool | None = None
    rejected_argument: bool | None = None
    correctness_kind: Literal[
        "legal_correctness",
        "factual_correctness",
        "professional_preference",
        "drafting_style",
    ] = "factual_correctness"
    learning_category: Literal[
        "staff_preliminary_finding",
        "advocate_correction",
        "rejected_argument",
        "missing_evidentiary_link",
        "drafting_structure",
        "citation_error",
        "reasoning_improvement",
        "professional_preference",
        "counterargument",
    ] = "professional_preference"
    staff_preliminary_finding: str = Field(default="", max_length=4000)
    missing_evidentiary_link: str = Field(default="", max_length=4000)
    structure_improvement: str = Field(default="", max_length=4000)
    citation_error: str = Field(default="", max_length=4000)
    reasoning_improvement: str = Field(default="", max_length=4000)
    professional_preference: str = Field(default="", max_length=4000)
    counterargument_note: str = Field(default="", max_length=4000)
    anonymized: bool = False
    example_version: int = Field(default=1, ge=1, le=1000)
    training_eligible: bool = False
    data_authorization: bool = False
    data_authorization_note: str = Field(default="", max_length=500)


class LearningExampleView(LearningExampleCreate):
    id: str
    matter_id: str
    created_by_id: str
    created_at: datetime
    automatic_training_enabled: bool = False


@router.post(
    "/learning-examples",
    response_model=LearningExampleView,
    status_code=status.HTTP_201_CREATED,
)
def create_learning_example(
    matter_id: str,
    payload: LearningExampleCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> LearningExampleView:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    if payload.advocate_correction or payload.accepted_argument or payload.rejected_argument:
        require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
        if not has_professional_authority(db, user, matter_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Professional authority is required to record an advocate correction",
            )
    if payload.training_eligible and not payload.data_authorization:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Training eligibility requires explicit data authorization",
        )
    if payload.training_eligible and not payload.anonymized:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Training eligibility requires an anonymized example",
        )
    row = LearningExample(
        matter_id=matter_id,
        regime=payload.regime,
        subject_type=payload.subject_type,
        subject_reference=payload.subject_reference,
        original_financial_classification=payload.original_financial_classification,
        original_factual_interpretation=payload.original_factual_interpretation,
        original_ai_suggestion=payload.original_ai_suggestion,
        staff_correction=payload.staff_correction,
        advocate_correction=payload.advocate_correction,
        correction_reason=payload.correction_reason,
        supporting_evidence=payload.supporting_evidence,
        applicable_law=payload.applicable_law,
        accepted_argument=payload.accepted_argument,
        rejected_argument=payload.rejected_argument,
        correctness_kind=payload.correctness_kind,
        learning_category=payload.learning_category,
        staff_preliminary_finding=payload.staff_preliminary_finding,
        missing_evidentiary_link=payload.missing_evidentiary_link,
        structure_improvement=payload.structure_improvement,
        citation_error=payload.citation_error,
        reasoning_improvement=payload.reasoning_improvement,
        professional_preference=payload.professional_preference,
        counterargument_note=payload.counterargument_note,
        anonymized=payload.anonymized,
        example_version=payload.example_version,
        training_eligible=payload.training_eligible
        and payload.data_authorization
        and payload.anonymized,
        data_authorization=payload.data_authorization,
        data_authorization_note=payload.data_authorization_note,
        created_by_id=user.id,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "learning.example_created",
        "learning_example",
        row.id,
        {
            "regime": payload.regime,
            "correctness_kind": payload.correctness_kind,
            "learning_category": payload.learning_category,
            "training_eligible": row.training_eligible,
            "anonymized": payload.anonymized,
            "example_version": payload.example_version,
        },
    )
    db.commit()
    return LearningExampleView(
        **payload.model_dump(),
        id=row.id,
        matter_id=matter_id,
        created_by_id=row.created_by_id,
        created_at=row.created_at,
        automatic_training_enabled=False,
    )


@router.get("/learning-examples", response_model=list[LearningExampleView])
def list_learning_examples(
    matter_id: str, db: DbDependency, user: CurrentUser
) -> list[LearningExampleView]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(LearningExample)
        .where(LearningExample.matter_id == matter_id)
        .order_by(LearningExample.created_at)
    ).all()
    return [
        LearningExampleView(
            id=row.id,
            matter_id=row.matter_id,
            regime=row.regime,
            subject_type=row.subject_type,
            subject_reference=row.subject_reference,
            original_financial_classification=row.original_financial_classification,
            original_factual_interpretation=row.original_factual_interpretation,
            original_ai_suggestion=row.original_ai_suggestion,
            staff_correction=row.staff_correction,
            advocate_correction=row.advocate_correction,
            correction_reason=row.correction_reason,
            supporting_evidence=row.supporting_evidence,
            applicable_law=row.applicable_law,
            accepted_argument=row.accepted_argument,
            rejected_argument=row.rejected_argument,
            correctness_kind=row.correctness_kind,
            learning_category=row.learning_category,
            staff_preliminary_finding=row.staff_preliminary_finding,
            missing_evidentiary_link=row.missing_evidentiary_link,
            structure_improvement=row.structure_improvement,
            citation_error=row.citation_error,
            reasoning_improvement=row.reasoning_improvement,
            professional_preference=row.professional_preference,
            counterargument_note=row.counterargument_note,
            anonymized=row.anonymized,
            example_version=row.example_version,
            training_eligible=row.training_eligible,
            data_authorization=row.data_authorization,
            data_authorization_note=row.data_authorization_note,
            created_by_id=row.created_by_id,
            created_at=row.created_at,
            automatic_training_enabled=False,
        )
        for row in rows
    ]
