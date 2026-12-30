"""Complete matter-record understanding and progressive case brief.

Every document version and every page is represented in the page manifest. A
page that could not be extracted is listed with an unresolved problem instead of
being silently dropped. The analysis is local and deterministic; it never sends
document text to an external model and never states a legal conclusion.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from .auth import CurrentUser, DbDependency
from .matters import require_matter_access
from .models import (
    AuthorityAssessment,
    Document,
    DocumentPage,
    DocumentVersion,
    EvidenceBundle,
    EvidenceBundleItem,
    FindingEvidence,
    GstReconciliationRun,
    IncomeTaxRun,
    InterviewStatement,
    InvestigationFinding,
    LegalAuthorityLink,
    Matter,
    MatterAllegation,
    MatterChecklistItem,
    ValidityCheck,
)
from .notice_intelligence import analyze_notice, classify_notice
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}", tags=["matter-understanding"])

GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
NAME_RE = re.compile(
    r"(?im)^\s*(?:name\s+of\s+(?:the\s+)?(?:taxpayer|registered\s+person|assessee)|"
    r"legal\s+name|trade\s+name)\s*[:\-]\s*(.{2,120})"
)
REPLY_HINT_RE = re.compile(r"(?i)\b(reply|response|submission|objection|written\s+submission)\b")

PROVENANCE_CLASSES = [
    "departmental_allegation",
    "client_reported_fact",
    "documentary_evidence",
    "verified_fact",
    "staff_observation",
    "ai_hypothesis",
    "advocate_approved_conclusion",
]


def _matter(db: DbDependency, user: CurrentUser, matter_id: str) -> Matter:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    return matter


def build_page_manifest(db: DbDependency, matter_id: str) -> dict[str, Any]:
    documents = db.scalars(
        select(Document).where(Document.matter_id == matter_id).order_by(Document.created_at)
    ).all()
    versions = db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id.in_([row.id for row in documents] if documents else []))
        .order_by(DocumentVersion.version_number)
    ).all()
    version_ids = [row.id for row in versions]
    pages_by_version: dict[str, list[DocumentPage]] = {}
    if version_ids:
        for page in db.scalars(
            select(DocumentPage)
            .where(DocumentPage.version_id.in_(version_ids))
            .order_by(DocumentPage.page_number)
        ).all():
            pages_by_version.setdefault(page.version_id, []).append(page)

    # Evidence references that point at an exact version and page.
    refs: dict[tuple[str, int | None], list[dict[str, str]]] = {}
    if version_ids:
        for link in db.scalars(
            select(FindingEvidence).where(FindingEvidence.document_version_id.in_(version_ids))
        ).all():
            refs.setdefault((link.document_version_id, link.page_number), []).append(
                {"type": "finding_evidence", "id": link.finding_id, "relevance": link.relevance}
            )
        for item in db.scalars(
            select(EvidenceBundleItem).where(
                EvidenceBundleItem.document_version_id.in_(version_ids)
            )
        ).all():
            refs.setdefault((item.document_version_id, item.page_number), []).append(
                {"type": "bundle_item", "id": item.id, "relevance": item.authority_level}
            )
        for allegation in db.scalars(
            select(MatterAllegation).where(MatterAllegation.document_version_id.in_(version_ids))
        ).all():
            if allegation.document_version_id:
                refs.setdefault(
                    (allegation.document_version_id, allegation.page_number), []
                ).append({"type": "allegation", "id": allegation.id, "relevance": "alleged"})

    manifest: list[dict[str, Any]] = []
    for document in documents:
        for version in [row for row in versions if row.document_id == document.id]:
            pages = pages_by_version.get(version.id, [])
            available = str(version.processing_state) == "available"
            if not pages:
                problem = (
                    "version_available_without_pages" if available else "processing_not_complete"
                )
                manifest.append(
                    {
                        "document_id": document.id,
                        "document_version_id": version.id,
                        "version_number": version.version_number,
                        "original_filename": version.original_filename,
                        "page_number": None,
                        "extraction_method": None,
                        "extractor": None,
                        "extraction_confidence": None,
                        "processing_status": (
                            "available_no_pages" if available else str(version.processing_state)
                        ),
                        "evidence_references": [],
                        "unresolved_problems": [problem],
                    }
                )
                continue
            for page in pages:
                problems: list[str] = []
                if not available:
                    problems.append("version_not_available")
                if page.uncertain:
                    problems.append("ocr_uncertain")
                if page.char_count == 0:
                    problems.append("empty_text")
                if page.extraction_method == "ocr" and not page.verified:
                    problems.append("ocr_not_verified")
                if page.char_count == 0:
                    status_label = "unreadable"
                elif page.uncertain or not available:
                    status_label = "needs_review"
                elif page.extraction_method == "ocr" and not page.verified:
                    status_label = "ocr_unverified"
                else:
                    status_label = "extracted"
                manifest.append(
                    {
                        "document_id": document.id,
                        "document_version_id": version.id,
                        "version_number": version.version_number,
                        "original_filename": version.original_filename,
                        "page_number": page.page_number,
                        "extraction_method": page.extraction_method,
                        "extractor": page.extractor,
                        "extraction_confidence": page.ocr_confidence,
                        "processing_status": status_label,
                        "evidence_references": refs.get((version.id, page.page_number), []),
                        "unresolved_problems": problems,
                    }
                )

    summary: dict[str, int] = {}
    for row in manifest:
        summary[row["processing_status"]] = summary.get(row["processing_status"], 0) + 1
    return {
        "matter_id": matter_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "documents": manifest,
        "summary": {
            "document_count": len(documents),
            "version_count": len(versions),
            "page_rows": sum(1 for row in manifest if row["page_number"] is not None),
            "pages_needing_review": sum(1 for row in manifest if row["unresolved_problems"]),
            "by_status": summary,
        },
        "never_silently_ignore_page": True,
    }


def _document_texts(db: DbDependency, matter_id: str) -> list[dict[str, Any]]:
    documents = db.scalars(
        select(Document).where(Document.matter_id == matter_id).order_by(Document.created_at)
    ).all()
    versions = db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id.in_([row.id for row in documents] if documents else []))
        .order_by(DocumentVersion.version_number)
    ).all()
    result: list[dict[str, Any]] = []
    for version in versions:
        pages = db.scalars(
            select(DocumentPage)
            .where(DocumentPage.version_id == version.id)
            .order_by(DocumentPage.page_number)
        ).all()
        text = "\n".join(page.text for page in pages if page.text.strip())
        result.append(
            {
                "version_id": version.id,
                "document_id": version.document_id,
                "filename": version.original_filename,
                "text": text,
                "pages": [page.page_number for page in pages],
            }
        )
    return result


def build_matter_understanding(db: DbDependency, matter_id: str) -> dict[str, Any]:
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    manifest = build_page_manifest(db, matter_id)
    versions_text = _document_texts(db, matter_id)

    gstins: set[str] = set()
    pans: set[str] = set()
    names: set[str] = set()
    notice_rows: list[dict[str, Any]] = []
    previous_replies: list[dict[str, Any]] = []
    authorities: set[str] = set()
    periods: set[str] = set()
    chronology: list[dict[str, Any]] = []
    missing: list[str] = []
    notice_demands: list[dict[str, Any]] = []
    for row in versions_text:
        text = row["text"]
        gstins.update(GSTIN_RE.findall(text))
        pans.update(PAN_RE.findall(text))
        names.update(match.strip() for match in NAME_RE.findall(text))
        if REPLY_HINT_RE.search(row["filename"]) or REPLY_HINT_RE.search(text[:2000]):
            previous_replies.append(
                {
                    "document_id": row["document_id"],
                    "version_id": row["version_id"],
                    "filename": row["filename"],
                    "detection_basis": "title_or_first_text_keyword_unverified",
                    "provenance": "documentary_evidence",
                }
            )
        if len(text.strip()) >= 30:
            analysis = analyze_notice(text)
            classification = classify_notice(text)
            notice_rows.append(
                {
                    "document_id": row["document_id"],
                    "version_id": row["version_id"],
                    "regime": classification["regime"],
                    "notice_type": classification["notice_type"],
                    "label": classification["label"],
                    "statutory_sections": list(analysis.statutory_sections),
                    "issuing_authority": analysis.issuing_authority,
                    "jurisdiction_hint": analysis.jurisdiction_hint,
                    "issue_date": analysis.issue_date,
                    "service_date": analysis.service_date,
                    "tax_periods": list(analysis.tax_periods),
                    "demands": list(analysis.demands),
                    "allegations": list(analysis.allegations),
                    "missing_information": list(analysis.missing_information),
                    "validity_concluded": False,
                    "binding_deadline_calculated": False,
                    "provenance": "documentary_evidence",
                }
            )
            if analysis.issuing_authority:
                authorities.add(analysis.issuing_authority)
            periods.update(analysis.tax_periods)
            notice_demands.extend(analysis.demands)
            missing.extend(analysis.missing_information)
            for kind, value in (
                ("notice_issue", analysis.issue_date),
                ("notice_service", analysis.service_date),
            ):
                if value:
                    chronology.append(
                        {
                            "date": value,
                            "kind": kind,
                            "summary": (
                                f"{classification['label']} ({classification['notice_type']})"
                            ),
                            "source": f"document_version:{row['version_id']}",
                            "provenance": "documentary_evidence",
                        }
                    )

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
    statements = db.scalars(
        select(InterviewStatement)
        .where(InterviewStatement.matter_id == matter_id)
        .order_by(InterviewStatement.created_at)
    ).all()
    latest_statement: dict[str, InterviewStatement] = {}
    for statement in statements:
        current = latest_statement.get(statement.thread_id)
        if current is None or statement.version > current.version:
            latest_statement[statement.thread_id] = statement
    live_statements = list(latest_statement.values())

    evidence_rows = db.scalars(
        select(FindingEvidence).where(
            FindingEvidence.finding_id.in_([row.id for row in findings] if findings else [])
        )
    ).all()
    bundles = db.scalars(select(EvidenceBundle).where(EvidenceBundle.matter_id == matter_id)).all()
    bundle_ids = [row.id for row in bundles]
    bundle_items = (
        db.scalars(
            select(EvidenceBundleItem).where(EvidenceBundleItem.bundle_id.in_(bundle_ids))
        ).all()
        if bundle_ids
        else []
    )
    validity = db.scalars(select(ValidityCheck).where(ValidityCheck.matter_id == matter_id)).all()
    links = db.scalars(
        select(LegalAuthorityLink).where(LegalAuthorityLink.matter_id == matter_id)
    ).all()
    assessments = db.scalars(
        select(AuthorityAssessment).where(AuthorityAssessment.matter_id == matter_id)
    ).all()
    supporting_ids = {row.authority_link_id for row in assessments if row.role == "supporting"}
    adverse_ids = {
        row.authority_link_id for row in assessments if row.role in {"adverse", "distinguishable"}
    }
    gst_run = db.scalar(
        select(GstReconciliationRun)
        .where(GstReconciliationRun.matter_id == matter_id)
        .order_by(GstReconciliationRun.created_at.desc())
        .limit(1)
    )
    income_run = db.scalar(
        select(IncomeTaxRun)
        .where(IncomeTaxRun.matter_id == matter_id)
        .order_by(IncomeTaxRun.created_at.desc())
        .limit(1)
    )
    checklist = db.scalars(
        select(MatterChecklistItem).where(MatterChecklistItem.matter_id == matter_id)
    ).all()

    for allegation in allegations:
        if allegation.tax_period:
            periods.add(allegation.tax_period)
        if allegation.amount is not None:
            chronology.append(
                {
                    "date": allegation.created_at.date().isoformat(),
                    "kind": "allegation_recorded",
                    "summary": f"Allegation {allegation.reference} recorded",
                    "source": f"matter_allegation:{allegation.id}",
                    "provenance": "departmental_allegation",
                }
            )
    for item in bundle_items:
        chronology.append(
            {
                "date": item.occurred_on.date().isoformat(),
                "kind": "document_occurrence",
                "summary": f"{item.item_type} ({item.authority_level})",
                "source": f"evidence_bundle_item:{item.id}",
                "provenance": "documentary_evidence",
            }
        )
    chronology.sort(key=lambda row: row["date"])

    for row in live_statements:
        if row.kind == "missing_document":
            missing.append(row.text)
    for row in manifest["documents"]:
        if row["unresolved_problems"]:
            missing.append(
                f"{row['original_filename']} page {row['page_number'] or 'n/a'}: "
                + ", ".join(row["unresolved_problems"])
            )

    procedural_issues = [
        {"check_code": row.check_code, "status": row.status, "finding": row.finding}
        for row in validity
        if row.status in {"confirmed_defect", "potential_objection"}
    ]
    substantive_issues = [
        {
            "finding_id": row.id,
            "text": row.text,
            "review_state": row.review_state,
            "provenance": (
                "advocate_approved_conclusion"
                if row.review_state in {"reviewed", "accepted"}
                else "staff_observation"
            ),
        }
        for row in findings
        if row.kind == "legal_issue"
    ]

    return {
        "matter_id": matter_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "provenance_classes": PROVENANCE_CLASSES,
        "identities": {
            "taxpayer": {
                "names": sorted(names),
                "gstins": sorted(gstins),
                "pans": sorted(pans),
                "extraction_state": "unverified_extraction",
            },
            "department": {
                "authorities": sorted(authorities),
                "jurisdiction": matter.jurisdiction,
                "matter_stage": matter.stage,
            },
        },
        "periods": {"recorded_periods": sorted(periods)},
        "proceedings": notice_rows,
        "chronology": chronology,
        "departmental_allegations": [
            {
                "id": row.id,
                "reference": row.reference,
                "text": row.text,
                "provision": row.provision,
                "amount": row.amount,
                "tax_period": row.tax_period,
                "document_version_id": row.document_version_id,
                "page_number": row.page_number,
                "provenance": "departmental_allegation",
            }
            for row in allegations
        ],
        "demand_breakup": {
            "allegation_lines": [
                {"reference": row.reference, "amount": row.amount, "provision": row.provision}
                for row in allegations
            ],
            "notice_extracted_demands": notice_demands,
            "total_recorded_allegation_amount": sum(row.amount or 0.0 for row in allegations),
            "liability_admitted": False,
            "correctness_determined": False,
        },
        "previous_submissions": previous_replies,
        "documentary_evidence": {
            "finding_evidence": [
                {
                    "finding_id": row.finding_id,
                    "document_id": row.document_id,
                    "document_version_id": row.document_version_id,
                    "page_number": row.page_number,
                    "relevance": row.relevance,
                    "provenance": "documentary_evidence",
                }
                for row in evidence_rows
            ],
            "bundle_item_count": len(bundle_items),
        },
        "contradictions": [
            {
                "statement_id": row.id,
                "text": row.text,
                "contradicts_thread_id": row.contradicts_thread_id,
                "provenance": "client_reported_fact",
            }
            for row in live_statements
            if row.contradicts_thread_id
        ],
        "missing_information": sorted(dict.fromkeys(missing)),
        "potential_issues": {
            "procedural": procedural_issues,
            "substantive": substantive_issues,
            "validity_concluded": False,
        },
        "authorities": {
            "statutory_and_other": [
                {
                    "link_id": row.id,
                    "citation": row.citation,
                    "authority_type": row.authority_type,
                    "verification_state": row.verification_state,
                    "professional_review_state": row.professional_review_state,
                    "adverse": row.id in adverse_ids,
                    "supporting": row.id in supporting_ids,
                }
                for row in links
            ]
        },
        "financial_reconciliation": {
            "latest_gst_run_id": gst_run.id if gst_run else None,
            "latest_gst_tax_period": gst_run.tax_period if gst_run else None,
            "latest_income_tax_run_id": income_run.id if income_run else None,
            "latest_income_tax_financial_year": income_run.financial_year if income_run else None,
            "liability_admitted": False,
        },
        "page_manifest_summary": manifest["summary"],
        "unresolved_extraction_problems": [
            {
                "document_version_id": row["document_version_id"],
                "page_number": row["page_number"],
                "problems": row["unresolved_problems"],
            }
            for row in manifest["documents"]
            if row["unresolved_problems"]
        ],
        "checklist_open_items": [
            {"item_id": row.item_id, "status": row.status}
            for row in checklist
            if row.status not in {"done", "not_applicable"}
        ],
        "local_processing_only": True,
        "external_model_used": False,
        "human_review_required": True,
        "legal_conclusions_made": False,
    }


def build_case_brief(db: DbDependency, matter_id: str) -> dict[str, Any]:
    understanding = build_matter_understanding(db, matter_id)
    analyses = understanding["proceedings"]
    labels = [row["label"] for row in analyses]
    allegations = understanding["departmental_allegations"]
    statements = db.scalars(
        select(InterviewStatement).where(
            InterviewStatement.matter_id == matter_id,
            InterviewStatement.kind == "client_explanation",
        )
    ).all()
    disputes = [
        {"statement_id": row.id, "text": row.text, "provenance": "client_reported_fact"}
        for row in statements
    ]
    evidence = understanding["documentary_evidence"]
    revised = understanding["potential_issues"]
    links = understanding["authorities"]["statutory_and_other"]
    open_items = understanding["checklist_open_items"]
    pending_reviews = []
    if understanding["potential_issues"]["substantive"]:
        pending_reviews.append("Reviewed findings and legal propositions need advocate approval.")
    pending_reviews.append("Every proposed draft revision needs advocate approval before export.")

    overview = {
        "1_what_the_case_is_about": {
            "summary": (
                f"Notices identified: {', '.join(labels)}."
                if labels
                else "No notice classification is available from the extracted text."
            ),
            "provenance": "documentary_evidence",
        },
        "2_why_proceedings_started": {
            "summary": "Allegations recorded from the department's notice or proceedings.",
            "allegation_count": len(allegations),
            "provenance": "departmental_allegation",
        },
        "3_what_taxpayer_disputes": {
            "summary": "Client-reported explanations only; not verified conclusions.",
            "explanation_count": len(disputes),
            "provenance": "client_reported_fact",
        },
        "4_amount_involved": {
            "summary": (
                "Recorded allegation amounts total "
                f"{understanding['demand_breakup']['total_recorded_allegation_amount']}. "
                "No liability is admitted."
            ),
            "liability_admitted": False,
            "provenance": "departmental_allegation",
        },
        "5_supporting_documents": {
            "summary": (
                f"{len(evidence['finding_evidence'])} finding evidence link(s) and "
                f"{evidence['bundle_item_count']} bundle item(s)."
            ),
            "provenance": "documentary_evidence",
        },
        "6_procedural_defects": {
            "summary": f"{len(revised['procedural'])} potential procedural concern(s).",
            "provenance": "staff_observation",
            "validity_concluded": False,
        },
        "7_financial_reconciliation": {
            "summary": (
                "Latest saved reconciliation runs are referenced; correctness is not determined."
            ),
            "latest_gst_run_id": understanding["financial_reconciliation"]["latest_gst_run_id"],
            "latest_income_tax_run_id": understanding["financial_reconciliation"][
                "latest_income_tax_run_id"
            ],
            "provenance": "documentary_evidence",
        },
        "8_potentially_applicable_provisions": {
            "summary": (
                f"{len(links)} recorded authority link(s); verification states shown in detail."
            ),
            "provenance": "staff_observation",
        },
        "9_authorities": {
            "summary": (
                f"{sum(1 for row in links if row['supporting'])} supporting and "
                f"{sum(1 for row in links if row['adverse'])} adverse recorded link(s)."
            ),
            "provenance": "staff_observation",
        },
        "10_missing_evidence": {
            "summary": (
                f"{len(understanding['missing_information'])} missing or unresolved item(s)."
            ),
            "provenance": "staff_observation",
        },
        "11_recommended_investigation_steps": {
            "summary": f"{len(open_items)} open investigation checklist item(s).",
            "provenance": "staff_observation",
        },
        "12_decisions_requiring_advocate_approval": {
            "summary": "Professional decisions are never made by the system.",
            "pending_decisions": pending_reviews,
            "provenance": "staff_observation",
        },
    }
    return {
        "matter_id": matter_id,
        "generated_at": understanding["generated_at"],
        "progressive_disclosure": True,
        "overview": overview,
        "details": {
            "proceedings": analyses,
            "allegations": allegations,
            "taxpayer_position": disputes,
            "documentary_evidence": evidence,
            "contradictions": understanding["contradictions"],
            "missing_information": understanding["missing_information"],
            "potential_procedural_issues": revised["procedural"],
            "potential_substantive_issues": revised["substantive"],
            "financial_reconciliation": understanding["financial_reconciliation"],
            "authorities": links,
            "open_investigation_items": open_items,
            "page_manifest_summary": understanding["page_manifest_summary"],
            "unresolved_extraction_problems": understanding["unresolved_extraction_problems"],
        },
        "provenance_classes": PROVENANCE_CLASSES,
        "notice": (
            "Preliminary, locally processed case understanding. It separates departmental "
            "allegations, client statements, documentary evidence, staff observations and "
            "advocate-approved conclusions. It states no legal conclusion and admits no "
            "liability. Page references remain available in the manifest."
        ),
        "human_review_required": True,
        "legal_conclusions_made": False,
    }


@router.get("/processing-manifest")
def processing_manifest(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    _matter(db, user, matter_id)
    return build_page_manifest(db, matter_id)


@router.get("/understanding")
def matter_understanding(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    _matter(db, user, matter_id)
    return build_matter_understanding(db, matter_id)


@router.get("/case-brief")
def case_brief(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    _matter(db, user, matter_id)
    return build_case_brief(db, matter_id)
