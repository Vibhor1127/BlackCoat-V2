"""Deterministic governed drafting workspace.

No language model writes a paragraph here. Drafts are rebuilt from reviewed
findings, exact document versions, governed authority passages and recorded
annexures. Missing facts, evidence, authorities or adverse-authority analysis
produce an explicit blocker instead of invented legal text. Every revision is
immutable, carries a content hash and a source snapshot hash, and needs exact
version professional approval from a professionally authorised user.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import CsrfProtection, CurrentUser, DbDependency
from .config import get_settings
from .drafting_ai import (
    DraftAssistBlockedError,
    DraftAssistRejectedError,
    assist_draft_revision,
)
from .guard import DataCategory
from .matters import has_professional_authority, require_matter_access
from .models import (
    AuditEvent,
    AuthorityAssessment,
    DraftComment,
    DraftDocument,
    DraftParagraph,
    DraftParagraphReview,
    DraftRevision,
    DraftSectionLock,
    EvidenceBundle,
    EvidenceBundleItem,
    FindingEvidence,
    GstReconciliationRun,
    IncomeTaxRun,
    InvestigationFinding,
    LegalAuthorityLink,
    LegalPassage,
    LegalSourceVersion,
    Matter,
    ValidityCheck,
)
from .nim import NvidiaNimProvider, derive_privacy_secret
from .permissions import MatterAction
from .privacy import DatabaseMappingStore, PrivacyGateway
from .verification_integration import verify_draft_revision

router = APIRouter(prefix="/matters/{matter_id}/drafting", tags=["drafting"])

REQUIRED_CHAIN = [
    "FACT",
    "EVIDENCE",
    "LEGAL_ISSUE",
    "STATUTORY_PROVISION",
    "VERIFIED_AUTHORITY",
    "APPLICATION_TO_FACTS",
    "COUNTERARGUMENT",
    "REMEDY",
]

COMMON_SECTIONS = [
    "preliminary_objections",
    "statement_of_facts",
    "grounds_of_appeal",
    "evidence_references",
    "written_submissions",
    "financial_reconciliation",
    "annexure_index",
    "prayer",
]

SECTION_TITLES = {
    "preliminary_objections": "Preliminary objections",
    "statement_of_facts": "Statement of facts",
    "grounds_of_appeal": "Grounds of appeal",
    "evidence_references": "Evidence references",
    "written_submissions": "Written submissions",
    "financial_reconciliation": "Financial reconciliation reference",
    "annexure_index": "Annexure index",
    "prayer": "Prayer and relief",
    "jurisdiction_template": "Jurisdiction-specific application",
}

TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "gst_notice_reply",
        "label": "GST notice reply",
        "family": "primary",
        "description": (
            "Structured reply with preliminary objections, facts, grounds, evidence and prayer."
        ),
        "sections": COMMON_SECTIONS,
        "blocked_by_default": False,
    },
    {
        "key": "gst_show_cause_reply",
        "label": "GST show-cause notice reply",
        "family": "primary",
        "description": (
            "Structured reply to a show-cause notice linking facts, evidence, issues, "
            "authorities, grounds and relief."
        ),
        "sections": COMMON_SECTIONS,
        "blocked_by_default": False,
    },
    {
        "key": "gst_first_appeal",
        "label": "GST first appeal",
        "family": "primary",
        "description": "First appeal skeleton before the appellate authority.",
        "sections": COMMON_SECTIONS,
        "blocked_by_default": False,
    },
    {
        "key": "income_tax_scrutiny_reply",
        "label": "Income Tax scrutiny reply",
        "family": "primary",
        "description": "Scrutiny reply skeleton built from reviewed facts and financial runs.",
        "sections": COMMON_SECTIONS,
        "blocked_by_default": False,
    },
    {
        "key": "income_tax_first_appeal",
        "label": "Income Tax first appeal",
        "family": "primary",
        "description": "First appeal skeleton with grounds, authorities and prayer.",
        "sections": COMMON_SECTIONS,
        "blocked_by_default": False,
    },
    {
        "key": "preliminary_objections",
        "label": "Preliminary objections",
        "family": "component",
        "description": "Jurisdictional, limitation and procedural objections from reviewed issues.",
        "sections": ["preliminary_objections"],
        "blocked_by_default": False,
    },
    {
        "key": "statement_of_facts",
        "label": "Statement of facts",
        "family": "component",
        "description": "Chronological facts, only from reviewed findings.",
        "sections": ["statement_of_facts"],
        "blocked_by_default": False,
    },
    {
        "key": "grounds_of_appeal",
        "label": "Grounds of appeal",
        "family": "component",
        "description": "Each ground follows FACT to REMEDY with evidence and authority links.",
        "sections": ["grounds_of_appeal"],
        "blocked_by_default": False,
    },
    {
        "key": "written_submissions",
        "label": "Written submissions",
        "family": "component",
        "description": "Connected submissions using facts, evidence and verified authorities.",
        "sections": ["written_submissions"],
        "blocked_by_default": False,
    },
    {
        "key": "annexure_index",
        "label": "Annexure index",
        "family": "component",
        "description": "Transaction-wise annexure index from recorded evidence bundles.",
        "sections": ["annexure_index"],
        "blocked_by_default": False,
    },
    {
        "key": "prayer",
        "label": "Draft prayer and requested relief",
        "family": "component",
        "description": "Relief only from professionally reviewed remedy findings.",
        "sections": ["prayer"],
        "blocked_by_default": False,
    },
    {
        "key": "rectification",
        "label": "Rectification application",
        "family": "additional",
        "description": (
            "Template only; jurisdiction-specific conclusions stay blocked until verified."
        ),
        "sections": ["jurisdiction_template", "statement_of_facts", "prayer"],
        "blocked_by_default": True,
    },
    {
        "key": "condonation",
        "label": "Condonation of delay application",
        "family": "additional",
        "description": "Template only; sufficient-cause and limitation conclusions stay blocked.",
        "sections": ["jurisdiction_template", "statement_of_facts", "prayer"],
        "blocked_by_default": True,
    },
    {
        "key": "stay_application",
        "label": "Stay application",
        "family": "additional",
        "description": "Template only; pre-deposit and hardship conclusions stay blocked.",
        "sections": ["jurisdiction_template", "statement_of_facts", "prayer"],
        "blocked_by_default": True,
    },
    {
        "key": "early_fixation",
        "label": "Early fixation application",
        "family": "additional",
        "description": "Template only; urgency and listing grounds need advocate verification.",
        "sections": ["jurisdiction_template", "prayer"],
        "blocked_by_default": True,
    },
    {
        "key": "additional_submissions",
        "label": "Additional submissions",
        "family": "additional",
        "description": "Template only; new points need verified authorities and review.",
        "sections": ["jurisdiction_template", "written_submissions", "annexure_index"],
        "blocked_by_default": True,
    },
]
TEMPLATE_BY_KEY = {row["key"]: row for row in TEMPLATES}


class DraftCreate(BaseModel):
    draft_type: str = Field(min_length=3, max_length=60)
    title: str | None = Field(default=None, max_length=240)


class DraftReviewRequest(BaseModel):
    decision: Literal["advocate_approved", "changes_requested", "rejected", "returned_to_staff"]
    note: str = Field(min_length=5, max_length=8000)
    expected_content_sha256: str = Field(min_length=64, max_length=64)


class DraftCommentCreate(BaseModel):
    kind: Literal["staff_comment", "advocate_correction"] = "staff_comment"
    paragraph_id: str | None = Field(default=None, max_length=36)
    text: str = Field(min_length=3, max_length=8000)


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


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _sha256(payload: Any) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _source_version_sha256(db: DbDependency, version_id: str | None) -> str | None:
    version = db.get(LegalSourceVersion, version_id) if version_id else None
    return version.sha256 if version is not None else None


def _passage_evidence_state(db: DbDependency, passage_id: str | None) -> list[object] | None:
    passage = db.get(LegalPassage, passage_id) if passage_id else None
    if passage is None:
        return None
    return [
        passage.text_sha256,
        hashlib.sha256(passage.text.encode("utf-8")).hexdigest(),
        passage.review_state,
        passage.professional_reviewed,
        passage.source_verified,
        passage.source_authenticated,
    ]


def current_snapshot(db: DbDependency, matter_id: str) -> dict[str, Any]:
    """Deterministic hash of every source a draft may rely on."""
    gst = db.scalar(
        select(GstReconciliationRun)
        .where(GstReconciliationRun.matter_id == matter_id)
        .order_by(GstReconciliationRun.created_at.desc())
        .limit(1)
    )
    income = db.scalar(
        select(IncomeTaxRun)
        .where(IncomeTaxRun.matter_id == matter_id)
        .order_by(IncomeTaxRun.created_at.desc())
        .limit(1)
    )
    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.id)
    ).all()
    evidence = db.scalars(
        select(FindingEvidence)
        .where(FindingEvidence.finding_id.in_([row.id for row in findings]) if findings else False)
        .order_by(FindingEvidence.id)
    ).all()
    bundles = db.scalars(
        select(EvidenceBundle)
        .where(EvidenceBundle.matter_id == matter_id)
        .order_by(EvidenceBundle.id)
    ).all()
    bundle_ids = [row.id for row in bundles]
    items = (
        db.scalars(
            select(EvidenceBundleItem)
            .where(EvidenceBundleItem.bundle_id.in_(bundle_ids))
            .order_by(EvidenceBundleItem.id)
        ).all()
        if bundle_ids
        else []
    )
    links = db.scalars(
        select(LegalAuthorityLink)
        .where(LegalAuthorityLink.matter_id == matter_id)
        .order_by(LegalAuthorityLink.id)
    ).all()
    assessments = db.scalars(
        select(AuthorityAssessment)
        .where(AuthorityAssessment.matter_id == matter_id)
        .order_by(AuthorityAssessment.id)
    ).all()
    payload = {
        "gst_run_id": gst.id if gst else None,
        "gst_result_sha256": _sha256(gst.result_json) if gst else None,
        "income_run_id": income.id if income else None,
        "income_result_sha256": _sha256(income.result_json) if income else None,
        "findings": [
            [row.id, row.version, row.kind, row.review_state, row.text] for row in findings
        ],
        "evidence": [
            [row.id, row.finding_id, row.document_version_id, row.page_number, row.relevance]
            for row in evidence
        ],
        "bundles": [
            [
                row.id,
                row.title,
                row.reviewer_decision,
                row.missing_documents_json,
                row.contradictions_json,
            ]
            for row in bundles
        ],
        "bundle_items": [
            [
                row.id,
                row.bundle_id,
                row.document_version_id,
                row.page_number,
                row.occurred_on.isoformat(),
                row.authority_level,
            ]
            for row in items
        ],
        "links": [
            [
                row.id,
                row.subject_type,
                row.subject_id,
                row.source_version_id,
                row.passage_id,
                row.citation,
                row.authority_type,
                row.verification_state,
                row.professional_review_state,
                row.link_role,
                _source_version_sha256(db, row.source_version_id),
                _passage_evidence_state(db, row.passage_id),
            ]
            for row in links
        ],
        "assessments": [
            [row.id, row.authority_link_id, row.role, row.treatment_known, row.passage_supports]
            for row in assessments
        ],
    }
    return {"sha256": _sha256(payload), "payload": payload}


def _bundle_reference(bundle: EvidenceBundle) -> str:
    digest = hashlib.sha256(bundle.id.encode("utf-8")).hexdigest()[:8].upper()
    return f"ANN-{bundle.regime[:3].upper()}-{digest}"


def _add_blocker(blockers: list[str], message: str) -> None:
    if message not in blockers:
        blockers.append(message)


def _build_paragraphs(
    db: DbDependency, matter_id: str, template_key: str
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    template = TEMPLATE_BY_KEY[template_key]
    wanted: list[str] = list(template["sections"])
    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at)
    ).all()
    reviewed = [
        row
        for row in findings
        if row.review_state in {"reviewed", "accepted"}
        or row.kind == "reviewed_fact"
        or row.reviewed_by_id is not None
    ]
    facts = [
        row
        for row in reviewed
        if row.kind not in {"legal_issue", "potential_ground", "ground", "remedy"}
    ]
    issues = [row for row in reviewed if row.kind == "legal_issue"]
    grounds = [row for row in reviewed if row.kind in {"potential_ground", "ground"}]
    remedies = [row for row in reviewed if row.kind == "remedy"]
    validity = db.scalars(select(ValidityCheck).where(ValidityCheck.matter_id == matter_id)).all()

    evidence_rows = db.scalars(
        select(FindingEvidence).where(
            FindingEvidence.finding_id.in_([row.id for row in findings]) if findings else False
        )
    ).all()
    evidence_by_finding: dict[str, list[dict[str, Any]]] = {}
    for link in evidence_rows:
        evidence_by_finding.setdefault(link.finding_id, []).append(
            {
                "document_id": link.document_id,
                "document_version_id": link.document_version_id,
                "page_number": link.page_number,
                "relevance": link.relevance,
                "note": link.note,
            }
        )
    links = db.scalars(
        select(LegalAuthorityLink)
        .where(LegalAuthorityLink.matter_id == matter_id)
        .order_by(LegalAuthorityLink.created_at)
    ).all()
    assessments = db.scalars(
        select(AuthorityAssessment).where(AuthorityAssessment.matter_id == matter_id)
    ).all()
    assessments_by_link: dict[str, list[AuthorityAssessment]] = {}
    for assessment in assessments:
        assessments_by_link.setdefault(assessment.authority_link_id, []).append(assessment)

    def verified_link(link: LegalAuthorityLink) -> bool:
        passage = db.get(LegalPassage, link.passage_id) if link.passage_id else None
        if passage is None or not (passage.source_verified and passage.source_authenticated):
            return False
        if link.verification_state not in {"source_authentic", "professionally_verified"}:
            return False
        if link.professional_review_state not in {"approved", "professionally_verified"}:
            return False
        if link.authority_type == "judgment":
            return any(
                row.role in {"supporting", "binding", "persuasive"} and row.passage_supports
                for row in assessments_by_link.get(link.id, [])
            )
        return True

    statute_links = [
        link
        for link in links
        if link.authority_type
        in {
            "statute",
            "rule",
            "notification",
            "circular",
            "amendment",
            "schedule",
            "proviso",
            "explanation",
        }
        and verified_link(link)
    ]
    judicial_links = [
        link for link in links if link.authority_type == "judgment" and verified_link(link)
    ]
    unverified = [link for link in links if not verified_link(link)]
    adverse_links = [
        link
        for link in links
        if any(
            row.role in {"adverse", "distinguishable"}
            for row in assessments_by_link.get(link.id, [])
        )
    ]
    adverse_unaddressed = [
        link
        for link in adverse_links
        if not any(
            row.role in {"adverse", "distinguishable"} and row.treatment_known
            for row in assessments_by_link.get(link.id, [])
        )
    ]

    paragraphs: list[dict[str, Any]] = []
    blockers: list[str] = []
    warnings: list[str] = []
    position = 0

    def add(
        section_key: str,
        heading: str,
        chain_step: str,
        text: str,
        *,
        finding_ids: list[str] | None = None,
        evidence: list[dict[str, Any]] | None = None,
        authority_ids: list[str] | None = None,
        blocked: bool = False,
    ) -> None:
        nonlocal position
        if blocked and "[UNRESOLVED" not in text:
            text = f"[UNRESOLVED] {text}"
        paragraphs.append(
            {
                "position": position,
                "section_key": section_key,
                "section_title": SECTION_TITLES[section_key],
                "heading": heading,
                "chain_step": chain_step,
                "text": text,
                "finding_ids": finding_ids or [],
                "evidence_links": evidence or [],
                "authority_link_ids": authority_ids or [],
                "blocked": blocked,
            }
        )
        position += 1

    for link in unverified:
        warnings.append(
            f"Authority link {link.citation or link.id} is not professionally verified and is "
            "excluded from draft text."
        )
    if adverse_links:
        for link in adverse_unaddressed:
            _add_blocker(blockers, f"Adverse authority is not analysed: {link.citation or link.id}")

    if template.get("blocked_by_default"):
        _add_blocker(
            blockers,
            "Jurisdiction-specific legal conclusion is blocked until the governing provision "
            "version, limitation/pre-deposit conditions and advocate approval are verified.",
        )

    if "preliminary_objections" in wanted:
        if issues:
            for index, issue in enumerate(issues, start=1):
                add(
                    "preliminary_objections",
                    f"Preliminary objection {index}",
                    "LEGAL_ISSUE",
                    issue.text,
                    finding_ids=[issue.id],
                    evidence=evidence_by_finding.get(issue.id, []),
                    blocked=False,
                )
        else:
            text = (
                "No reviewed legal issue is recorded. This section is blocked until the advocate "
                "records one."
            )
            _add_blocker(blockers, "No reviewed legal issue is recorded for preliminary objections")
            add(
                "preliminary_objections",
                "Preliminary objections",
                "LEGAL_ISSUE",
                text,
                blocked=True,
            )
        objection_checks = [
            row
            for row in validity
            if row.status in {"confirmed_defect", "potential_objection"} and row.finding.strip()
        ]
        for check in objection_checks:
            add(
                "preliminary_objections",
                f"Validity check: {check.check_code}",
                "LEGAL_ISSUE",
                check.finding,
                blocked=False,
            )

    if "statement_of_facts" in wanted:
        if facts:
            for index, fact in enumerate(facts, start=1):
                add(
                    "statement_of_facts",
                    f"Fact {index}",
                    "FACT",
                    fact.text,
                    finding_ids=[fact.id],
                    evidence=evidence_by_finding.get(fact.id, []),
                    blocked=False,
                )
        else:
            _add_blocker(blockers, "No professionally reviewed facts are recorded")
            add(
                "statement_of_facts",
                "Statement of facts",
                "FACT",
                "No professionally reviewed fact is recorded. This section is blocked.",
                blocked=True,
            )

    if "grounds_of_appeal" in wanted:
        if not grounds:
            _add_blocker(blockers, "No professionally reviewed ground is recorded")
            add(
                "grounds_of_appeal",
                "Grounds of appeal",
                "APPLICATION_TO_FACTS",
                "No professionally reviewed ground is recorded. This section is blocked.",
                blocked=True,
            )
        for index, ground in enumerate(grounds, start=1):
            ground_evidence = evidence_by_finding.get(ground.id, [])
            for fact in facts:
                ground_evidence.extend(evidence_by_finding.get(fact.id, []))
            if not ground_evidence:
                _add_blocker(blockers, f"Ground {index} has no linked documentary evidence")
            add(
                "grounds_of_appeal",
                f"Ground {index} — fact",
                "FACT",
                " ".join(row.text for row in facts)
                if facts
                else "No reviewed fact is available for this ground.",
                finding_ids=[row.id for row in facts] + [ground.id],
                evidence=ground_evidence,
                blocked=not facts or not ground_evidence,
            )
            add(
                "grounds_of_appeal",
                f"Ground {index} — evidence",
                "EVIDENCE",
                (
                    "Evidence: "
                    + "; ".join(
                        f"document version {row['document_version_id']} page "
                        f"{row['page_number'] or 'not stated'}"
                        for row in ground_evidence
                    )
                    if ground_evidence
                    else (
                        "No documentary evidence link is recorded. Add exact document version "
                        "and page."
                    )
                ),
                finding_ids=[ground.id],
                evidence=ground_evidence,
                blocked=not ground_evidence,
            )
            issue_text = " ".join(row.text for row in issues)
            if not issues:
                _add_blocker(blockers, f"Ground {index} has no reviewed legal issue")
            add(
                "grounds_of_appeal",
                f"Ground {index} — legal issue",
                "LEGAL_ISSUE",
                issue_text or "No reviewed legal issue is recorded for this ground.",
                finding_ids=[row.id for row in issues],
                blocked=not issues,
            )
            if not statute_links:
                _add_blocker(blockers, f"Ground {index} has no verified statutory provision")
            add(
                "grounds_of_appeal",
                f"Ground {index} — statutory provision",
                "STATUTORY_PROVISION",
                "Statutory provisions: "
                + (
                    "; ".join(link.citation for link in statute_links)
                    if statute_links
                    else "None verified."
                ),
                authority_ids=[link.id for link in statute_links],
                blocked=not statute_links,
            )
            if not judicial_links:
                _add_blocker(blockers, f"Ground {index} has no verified judicial authority")
            add(
                "grounds_of_appeal",
                f"Ground {index} — verified authority",
                "VERIFIED_AUTHORITY",
                "Verified authorities: "
                + (
                    "; ".join(
                        f"{link.citation} "
                        f"(paragraph {link.paragraph_number or link.anchor or 'anchor'})"
                        for link in judicial_links
                    )
                    if judicial_links
                    else "No verified judicial authority is linked."
                ),
                authority_ids=[link.id for link in judicial_links],
                blocked=not judicial_links,
            )
            add(
                "grounds_of_appeal",
                f"Ground {index} — application to facts",
                "APPLICATION_TO_FACTS",
                ground.text,
                finding_ids=[ground.id],
                evidence=ground_evidence,
                authority_ids=[link.id for link in statute_links + judicial_links],
                blocked=False,
            )
            if adverse_links and not adverse_unaddressed:
                counter_text = "Adverse authorities considered: " + "; ".join(
                    f"{link.citation} — "
                    + "; ".join(
                        row.differing_facts or row.note or "facts distinguished"
                        for row in assessments_by_link.get(link.id, [])
                        if row.role in {"adverse", "distinguishable"} and row.treatment_known
                    )
                    for link in adverse_links
                )
            elif adverse_links:
                counter_text = (
                    "Adverse authority is recorded but has not been analysed. "
                    "This ground is blocked."
                )
            else:
                counter_text = (
                    "No adverse authority is recorded. This does not prove that none exists; "
                    "the advocate must confirm the adverse-authority search."
                )
            add(
                "grounds_of_appeal",
                f"Ground {index} — counterargument",
                "COUNTERARGUMENT",
                counter_text,
                authority_ids=[link.id for link in adverse_links],
                blocked=bool(adverse_unaddressed),
            )
            if not remedies:
                _add_blocker(blockers, f"Ground {index} has no reviewed remedy")
            add(
                "grounds_of_appeal",
                f"Ground {index} — remedy",
                "REMEDY",
                " ".join(row.text for row in remedies)
                if remedies
                else "No professionally reviewed remedy is recorded.",
                finding_ids=[row.id for row in remedies],
                blocked=not remedies,
            )

    if "evidence_references" in wanted:
        all_evidence = [item for rows in evidence_by_finding.values() for item in rows]
        if not all_evidence:
            _add_blocker(blockers, "No documentary evidence link is recorded")
            add(
                "evidence_references",
                "Evidence references",
                "EVIDENCE",
                "No documentary evidence link is recorded.",
                blocked=True,
            )
        for evidence in all_evidence:
            add(
                "evidence_references",
                "Evidence reference",
                "EVIDENCE",
                f"Document {evidence['document_id']}, version {evidence['document_version_id']}, "
                f"page {evidence['page_number'] or 'not stated'} ({evidence['relevance']}).",
                evidence=[evidence],
                blocked=False,
            )

    if "written_submissions" in wanted:
        if not facts or not grounds:
            _add_blocker(
                blockers, "Written submissions need professionally reviewed facts and grounds"
            )
        for fact in facts:
            add(
                "written_submissions",
                "Reviewed fact",
                "FACT",
                fact.text,
                finding_ids=[fact.id],
                evidence=evidence_by_finding.get(fact.id, []),
                blocked=False,
            )
        for ground in grounds:
            add(
                "written_submissions",
                "Reviewed ground",
                "APPLICATION_TO_FACTS",
                ground.text,
                finding_ids=[ground.id],
                authority_ids=[link.id for link in statute_links + judicial_links],
                blocked=False,
            )
        if not statute_links:
            _add_blocker(blockers, "Written submissions have no verified statutory provision")
        add(
            "written_submissions",
            "Statutory provisions",
            "STATUTORY_PROVISION",
            "Provisions relied on: "
            + (
                "; ".join(link.citation for link in statute_links)
                if statute_links
                else "None verified."
            ),
            authority_ids=[link.id for link in statute_links],
            blocked=not statute_links,
        )
        if not judicial_links:
            _add_blocker(blockers, "Written submissions have no verified judicial authority")
        add(
            "written_submissions",
            "Verified authorities",
            "VERIFIED_AUTHORITY",
            "Authorities relied on: "
            + (
                "; ".join(link.citation for link in judicial_links)
                if judicial_links
                else "None verified."
            ),
            authority_ids=[link.id for link in judicial_links],
            blocked=not judicial_links,
        )
        add(
            "written_submissions",
            "Counterargument",
            "COUNTERARGUMENT",
            (
                "Adverse authority has been analysed in the recorded assessment."
                if adverse_links and not adverse_unaddressed
                else "Adverse authority analysis is incomplete or no adverse authority is recorded."
            ),
            authority_ids=[link.id for link in adverse_links],
            blocked=bool(adverse_unaddressed) or (not adverse_links and not grounds),
        )

    if "financial_reconciliation" in wanted:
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
        recorded_run = False
        for label, run in (("GST", gst_run), ("Income Tax", income_run)):
            if run is None:
                continue
            recorded_run = True
            try:
                parsed = json.loads(run.result_json or "{}")
            except json.JSONDecodeError:
                parsed = {}
            summary = parsed.get("summary") if isinstance(parsed, dict) else None
            if not isinstance(summary, dict):
                summary = (
                    {
                        key: value
                        for key, value in parsed.items()
                        if isinstance(value, (str, int, float)) and not isinstance(value, bool)
                    }
                    if isinstance(parsed, dict)
                    else {}
                )
            lines = [
                f"{key.replace('_', ' ')}: {value}"
                for key, value in list(summary.items())[:12]
                if isinstance(value, (str, int, float)) and not isinstance(value, bool)
            ]
            add(
                "financial_reconciliation",
                f"{label} reconciliation run {run.id}",
                "FACT",
                f"Saved {label} reconciliation record {run.id} is linked. Recorded figures "
                "are reproduced from the saved result; their correctness is not certified "
                "by this draft: " + ("; ".join(lines) if lines else "no scalar totals recorded."),
                blocked=not lines,
            )
        if not recorded_run:
            add(
                "financial_reconciliation",
                "Financial reconciliation reference",
                "FACT",
                "No saved reconciliation run is recorded. No financial figure is asserted from "
                "reconciliation in this draft.",
                blocked=True,
            )

    if "annexure_index" in wanted:
        bundles = db.scalars(
            select(EvidenceBundle)
            .where(EvidenceBundle.matter_id == matter_id)
            .order_by(EvidenceBundle.transaction_date, EvidenceBundle.created_at)
        ).all()
        if not bundles:
            _add_blocker(blockers, "No evidence bundle is recorded for the annexure index")
            add(
                "annexure_index",
                "Annexure index",
                "EVIDENCE",
                "No transaction-wise evidence bundle is recorded.",
                blocked=True,
            )
        for bundle in bundles:
            items = db.scalars(
                select(EvidenceBundleItem)
                .where(EvidenceBundleItem.bundle_id == bundle.id)
                .order_by(EvidenceBundleItem.occurred_on, EvidenceBundleItem.sequence)
            ).all()
            item_text = "; ".join(
                f"{item.item_type} on {item.occurred_on.date().isoformat()} "
                f"(version {item.document_version_id}, page {item.page_number or 'not stated'}, "
                f"authority {item.authority_level})"
                for item in items
            )
            add(
                "annexure_index",
                f"{_bundle_reference(bundle)} — {bundle.title}",
                "EVIDENCE",
                item_text or "No item is recorded in this bundle.",
                blocked=not items or bundle.reviewer_decision == "pending",
            )
            if bundle.reviewer_decision == "pending":
                _add_blocker(
                    blockers, f"Annexure {_bundle_reference(bundle)} has not been reviewed"
                )
            if bundle.missing_documents_json not in {"[]", ""}:
                warnings.append(
                    f"Annexure {_bundle_reference(bundle)} lists missing documents "
                    "requiring explanation."
                )

    if "prayer" in wanted:
        if remedies:
            for remedy in remedies:
                add(
                    "prayer",
                    "Requested relief",
                    "REMEDY",
                    remedy.text,
                    finding_ids=[remedy.id],
                    blocked=False,
                )
        else:
            _add_blocker(blockers, "No professionally reviewed remedy is recorded for the prayer")
            add(
                "prayer",
                "Prayer and relief",
                "REMEDY",
                "No professionally reviewed remedy is recorded. No relief is proposed.",
                blocked=True,
            )

    if "jurisdiction_template" in wanted:
        add(
            "jurisdiction_template",
            template["label"],
            "",
            f"Template prepared for {template['label']}. Jurisdiction-specific legal conclusions "
            "are blocked until the governing provision and conditions are verified and approved.",
            blocked=True,
        )

    if not paragraphs:
        _add_blocker(blockers, "Template has no generated paragraphs")
    return paragraphs, blockers, warnings


def _content_hash(template_key: str, paragraphs: list[dict[str, Any]]) -> str:
    return _sha256({"template": template_key, "paragraphs": paragraphs})


def _paragraph_state_sha256(paragraph: DraftParagraph) -> str:
    """Hash the exact paragraph text and its evidence/authority link state."""
    return _sha256(
        {
            "id": paragraph.id,
            "revision_id": paragraph.revision_id,
            "position": paragraph.position,
            "section_key": paragraph.section_key,
            "heading": paragraph.heading,
            "chain_step": paragraph.chain_step,
            "text": paragraph.text,
            "finding_ids": json.loads(paragraph.finding_ids_json),
            "evidence_links": json.loads(paragraph.evidence_links_json),
            "authority_link_ids": json.loads(paragraph.authority_link_ids_json),
            "blocked": paragraph.blocked,
        }
    )


def _revision_view(
    db: DbDependency,
    row: DraftRevision,
    snapshot_sha: str,
    comments: list[DraftComment],
    paragraphs: list[DraftParagraph],
    current_revision_number: int = 0,
) -> dict[str, Any]:
    source_current = (
        _sha256(json.loads(row.source_snapshot_json).get("payload", {})) == snapshot_sha
    )
    effective_status = row.status
    if row.invalidated_at is not None or (row.status == "advocate_approved" and not source_current):
        effective_status = "invalidated"
    state_by_paragraph = {item.id: _paragraph_state_sha256(item) for item in paragraphs}
    review_rows = db.scalars(
        select(DraftParagraphReview)
        .where(DraftParagraphReview.revision_id == row.id)
        .order_by(DraftParagraphReview.created_at)
    ).all()

    def review_view(review: DraftParagraphReview) -> dict[str, Any]:
        stale_reasons: list[str] = []
        if review.paragraph_state_sha256 != state_by_paragraph.get(review.paragraph_id):
            stale_reasons.append("paragraph_state_changed")
        if review.revision_content_sha256 != row.content_sha256:
            stale_reasons.append("revision_content_changed")
        if effective_status == "invalidated":
            stale_reasons.append("revision_invalidated")
        if current_revision_number and row.revision_number < current_revision_number:
            stale_reasons.append("newer_revision_exists")
        return {
            "id": review.id,
            "paragraph_id": review.paragraph_id,
            "decision": review.decision,
            "note": review.note,
            "paragraph_state_sha256": review.paragraph_state_sha256,
            "revision_content_sha256": review.revision_content_sha256,
            "reviewer_user_id": review.reviewer_user_id,
            "created_at": review.created_at,
            "stale": bool(stale_reasons),
            "stale_reasons": stale_reasons,
        }

    return {
        "id": row.id,
        "draft_id": row.draft_id,
        "revision_number": row.revision_number,
        "status": effective_status,
        "stored_status": row.status,
        "template_key": row.template_key,
        "content_sha256": row.content_sha256,
        "source_current": source_current,
        "blockers": json.loads(row.blockers_json),
        "warnings": json.loads(row.warnings_json),
        "reviewed_by_id": row.reviewed_by_id,
        "reviewed_at": row.reviewed_at,
        "review_note": row.review_note,
        "invalidated_at": row.invalidated_at,
        "invalidated_reason": row.invalidated_reason,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at,
        "paragraphs": [
            {
                "id": item.id,
                "position": item.position,
                "section_key": item.section_key,
                "section_title": item.section_title,
                "heading": item.heading,
                "chain_step": item.chain_step,
                "text": item.text,
                "finding_ids": json.loads(item.finding_ids_json),
                "evidence_links": json.loads(item.evidence_links_json),
                "authority_link_ids": json.loads(item.authority_link_ids_json),
                "blocked": item.blocked,
                "state_sha256": state_by_paragraph[item.id],
            }
            for item in paragraphs
        ],
        "paragraph_reviews": [review_view(review) for review in review_rows],
        "comments": [
            {
                "id": comment.id,
                "revision_id": comment.revision_id,
                "paragraph_id": comment.paragraph_id,
                "kind": comment.kind,
                "text": comment.text,
                "author_user_id": comment.author_user_id,
                "created_at": comment.created_at,
            }
            for comment in comments
        ],
    }


def _draft_view(db: DbDependency, draft: DraftDocument) -> dict[str, Any]:
    snapshot = current_snapshot(db, draft.matter_id)
    revisions = db.scalars(
        select(DraftRevision)
        .where(DraftRevision.draft_id == draft.id)
        .order_by(DraftRevision.revision_number)
    ).all()
    comments = db.scalars(
        select(DraftComment)
        .where(DraftComment.draft_id == draft.id)
        .order_by(DraftComment.created_at)
    ).all()
    result_revisions = []
    for revision in revisions:
        paragraphs = db.scalars(
            select(DraftParagraph)
            .where(DraftParagraph.revision_id == revision.id)
            .order_by(DraftParagraph.position)
        ).all()
        result_revisions.append(
            _revision_view(
                db,
                revision,
                snapshot["sha256"],
                [comment for comment in comments if comment.revision_id == revision.id],
                paragraphs,
                draft.current_revision_number,
            )
        )
    latest = result_revisions[-1] if result_revisions else None
    effective_status = latest["status"] if latest else "preliminary_skeleton"
    locks = db.scalars(
        select(DraftSectionLock).where(
            DraftSectionLock.draft_id == draft.id,
            DraftSectionLock.unlocked_at.is_(None),
        )
    ).all()
    return {
        "id": draft.id,
        "matter_id": draft.matter_id,
        "draft_type": draft.draft_type,
        "template_label": draft.template_label,
        "title": draft.title,
        "status": effective_status,
        "current_revision_number": draft.current_revision_number,
        "created_by_id": draft.created_by_id,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
        "source_snapshot_sha256": snapshot["sha256"],
        "section_locks": [
            {
                "id": lock.id,
                "section_key": lock.section_key,
                "locked_by_id": lock.locked_by_id,
                "locked_at": lock.locked_at,
            }
            for lock in locks
        ],
        "filing_ready": False,
        "filing_permitted": False,
        "notice": (
            "Preliminary deterministic skeleton. An advocate-approved revision is a professional "
            "draft, not a filed document. BlackCoat never files or sends."
        ),
        "revisions": result_revisions,
    }


def _draft(db: DbDependency, matter_id: str, draft_id: str) -> DraftDocument:
    row = db.scalar(
        select(DraftDocument).where(
            DraftDocument.id == draft_id, DraftDocument.matter_id == matter_id
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found")
    return row


def _create_revision(
    db: DbDependency, user: CurrentUser, draft: DraftDocument, revision_number: int
) -> tuple[DraftRevision, list[DraftParagraph]]:
    snapshot = current_snapshot(db, draft.matter_id)
    paragraphs_data, blockers, warnings = _build_paragraphs(db, draft.matter_id, draft.draft_type)
    content_sha = _content_hash(draft.draft_type, paragraphs_data)
    revision = DraftRevision(
        draft_id=draft.id,
        matter_id=draft.matter_id,
        revision_number=revision_number,
        status="preliminary_skeleton",
        template_key=draft.draft_type,
        content_sha256=content_sha,
        source_snapshot_json=_canonical(snapshot),
        blockers_json=json.dumps(blockers),
        warnings_json=json.dumps(warnings),
        created_by_id=user.id,
    )
    db.add(revision)
    db.flush()
    rows: list[DraftParagraph] = []
    for item in paragraphs_data:
        paragraph = DraftParagraph(
            revision_id=revision.id,
            matter_id=draft.matter_id,
            position=item["position"],
            section_key=item["section_key"],
            section_title=item["section_title"],
            heading=item["heading"],
            chain_step=item["chain_step"],
            text=item["text"],
            finding_ids_json=json.dumps(item["finding_ids"]),
            evidence_links_json=json.dumps(item["evidence_links"]),
            authority_link_ids_json=json.dumps(item["authority_link_ids"]),
            blocked=item["blocked"],
        )
        db.add(paragraph)
        rows.append(paragraph)
    draft.current_revision_number = revision_number
    draft.status = "preliminary_skeleton"
    draft.updated_at = datetime.now(UTC)
    _audit(
        db,
        user,
        draft.matter_id,
        "drafting.revision_created",
        "draft_revision",
        revision.id,
        {
            "draft": draft.id,
            "draft_type": draft.draft_type,
            "revision_number": revision_number,
            "content_sha256": content_sha,
            "blocker_count": len(blockers),
            "warning_count": len(warnings),
        },
    )
    return revision, rows


@router.get("/templates")
def list_draft_templates(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return {
        "required_chain": REQUIRED_CHAIN,
        "templates": TEMPLATES,
        "notice": (
            "Templates are structural skeletons. Unresolved facts, evidence, authorities or "
            "reviews produce explicit blockers; no text is fabricated and nothing is filed."
        ),
    }


@router.get("/drafts")
def list_drafts(matter_id: str, db: DbDependency, user: CurrentUser) -> list[dict[str, Any]]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    rows = db.scalars(
        select(DraftDocument)
        .where(DraftDocument.matter_id == matter_id)
        .order_by(DraftDocument.created_at)
    ).all()
    return [_draft_view(db, row) for row in rows]


@router.post("/drafts", status_code=status.HTTP_201_CREATED)
def create_draft(
    matter_id: str,
    payload: DraftCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    template = TEMPLATE_BY_KEY.get(payload.draft_type)
    if template is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown draft template")
    draft = DraftDocument(
        matter_id=matter_id,
        draft_type=payload.draft_type,
        template_label=template["label"],
        title=(payload.title or template["label"]).strip()[:240],
        status="preliminary_skeleton",
        current_revision_number=1,
        created_by_id=user.id,
    )
    db.add(draft)
    db.flush()
    _create_revision(db, user, draft, 1)
    _audit(
        db,
        user,
        matter_id,
        "drafting.draft_created",
        "draft_document",
        draft.id,
        {"draft_type": draft.draft_type, "template": draft.template_label},
    )
    db.commit()
    return _draft_view(db, draft)


@router.get("/drafts/{draft_id}")
def get_draft(matter_id: str, draft_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return _draft_view(db, _draft(db, matter_id, draft_id))


@router.post("/drafts/{draft_id}/revisions", status_code=status.HTTP_201_CREATED)
def create_revision(
    matter_id: str,
    draft_id: str,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    draft = _draft(db, matter_id, draft_id)
    number = draft.current_revision_number + 1
    _create_revision(db, user, draft, number)
    db.commit()
    return _draft_view(db, draft)


@router.post("/drafts/{draft_id}/revisions/{revision_id}/review")
def review_revision(
    matter_id: str,
    draft_id: str,
    revision_id: str,
    payload: DraftReviewRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
    if not has_professional_authority(db, user, matter_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Professional authority is required to review a draft revision",
        )
    draft = _draft(db, matter_id, draft_id)
    revision = db.scalar(
        select(DraftRevision).where(
            DraftRevision.id == revision_id,
            DraftRevision.draft_id == draft.id,
            DraftRevision.matter_id == matter_id,
        )
    )
    if revision is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft revision not found")
    if revision.content_sha256 != payload.expected_content_sha256.casefold():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The revision content hash does not match the reviewed text"
        )
    if revision.invalidated_at is not None or revision.status == "invalidated":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This revision is invalidated and cannot be approved"
        )
    if payload.decision == "advocate_approved":
        snapshot = current_snapshot(db, matter_id)
        stored = json.loads(revision.source_snapshot_json)
        if _sha256(stored.get("payload", {})) != snapshot["sha256"]:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The record changed after this revision was prepared; create a new revision",
            )
        blockers = json.loads(revision.blockers_json)
        if blockers:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The draft is blocked and cannot be approved: " + "; ".join(blockers),
            )
        matter = db.get(Matter, matter_id)
        if matter is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
        verification = verify_draft_revision(db, matter, revision)
        if verification["approval_blocked"]:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Independent verification blocks approval: "
                + "; ".join(str(item) for item in verification["approval_blockers"]),
            )
    else:
        matter = db.get(Matter, matter_id)
        verification = verify_draft_revision(db, matter, revision) if matter is not None else {}
    revision.status = payload.decision
    revision.reviewed_by_id = user.id
    revision.reviewed_at = datetime.now(UTC)
    revision.review_note = payload.note.strip()
    if payload.decision == "advocate_approved":
        revision.invalidated_at = None
        revision.invalidated_reason = None
    draft.status = payload.decision
    draft.updated_at = datetime.now(UTC)
    _audit(
        db,
        user,
        matter_id,
        "drafting.revision_reviewed",
        "draft_revision",
        revision.id,
        {
            "draft": draft.id,
            "decision": payload.decision,
            "revision_number": revision.revision_number,
            "content_sha256": revision.content_sha256,
            "independent_verification_binding_sha256": verification.get("binding_sha256"),
            "independent_verification_blocked": verification.get("approval_blocked"),
            "withheld_claim_ids": verification.get("withheld_claim_ids", []),
        },
    )
    db.commit()
    return {**_draft_view(db, draft), "independent_verification": verification}


@router.post(
    "/drafts/{draft_id}/revisions/{revision_id}/comments",
    status_code=status.HTTP_201_CREATED,
)
def add_draft_comment(
    matter_id: str,
    draft_id: str,
    revision_id: str,
    payload: DraftCommentCreate,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    if payload.kind == "advocate_correction":
        require_matter_access(db, user, matter_id, MatterAction.FINDING_REVIEW)
        if not has_professional_authority(db, user, matter_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Professional authority is required to record an advocate correction",
            )
    else:
        require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    draft = _draft(db, matter_id, draft_id)
    revision = db.scalar(
        select(DraftRevision).where(
            DraftRevision.id == revision_id,
            DraftRevision.draft_id == draft.id,
            DraftRevision.matter_id == matter_id,
        )
    )
    if revision is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft revision not found")
    if payload.paragraph_id:
        paragraph = db.scalar(
            select(DraftParagraph).where(
                DraftParagraph.id == payload.paragraph_id,
                DraftParagraph.revision_id == revision.id,
            )
        )
        if paragraph is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "Paragraph does not belong to this revision"
            )
    comment = DraftComment(
        draft_id=draft.id,
        revision_id=revision.id,
        matter_id=matter_id,
        paragraph_id=payload.paragraph_id,
        kind=payload.kind,
        text=payload.text.strip(),
        author_user_id=user.id,
    )
    db.add(comment)
    db.flush()
    _audit(
        db,
        user,
        matter_id,
        "drafting.comment_added",
        "draft_comment",
        comment.id,
        {"draft": draft.id, "revision": revision.id, "kind": comment.kind},
    )
    db.commit()
    return {
        "id": comment.id,
        "draft_id": comment.draft_id,
        "revision_id": comment.revision_id,
        "paragraph_id": comment.paragraph_id,
        "kind": comment.kind,
        "text": comment.text,
        "author_user_id": comment.author_user_id,
        "created_at": comment.created_at,
    }


class DraftAssistRequest(BaseModel):
    approved_anonymized_external: bool = False


@router.post("/drafts/{draft_id}/revisions/{revision_id}/ai-assist")
def draft_ai_assist(
    matter_id: str,
    draft_id: str,
    revision_id: str,
    payload: DraftAssistRequest,
    db: DbDependency,
    user: CurrentUser,
    _csrf: CsrfProtection,
) -> dict[str, Any]:
    """Return a validated wording suggestion only. Never modifies or approves a draft."""
    require_matter_access(db, user, matter_id, MatterAction.FINDING_WRITE)
    matter = db.get(Matter, matter_id)
    if matter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matter not found")
    category_map = {
        "synthetic": DataCategory.SYNTHETIC,
        "synthetic_evaluation": DataCategory.SYNTHETIC,
        "public_legal": DataCategory.PUBLIC_LEGAL,
        "authorized_anonymized": DataCategory.AUTHORIZED_ANONYMIZED,
    }
    data_category = category_map.get(matter.data_classification)
    approved_classification = bool(
        matter.data_classification_approved_by_id
        and matter.data_classification_approved_at
        and matter.data_classification_basis
    )
    if data_category is None or not approved_classification:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "AI wording assistance is denied: the matter is confidential, restricted or "
            "has no approved privacy classification. Only approved public or synthetic "
            "evaluation matters are permitted in the current trial.",
        )
    draft = _draft(db, matter_id, draft_id)
    revision = db.scalar(
        select(DraftRevision).where(
            DraftRevision.id == revision_id,
            DraftRevision.draft_id == draft.id,
            DraftRevision.matter_id == matter_id,
        )
    )
    if revision is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft revision not found")
    paragraphs = db.scalars(
        select(DraftParagraph)
        .where(DraftParagraph.revision_id == revision.id)
        .order_by(DraftParagraph.position)
    ).all()
    settings = get_settings()
    if not settings.ai_enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "AI wording assistance is unavailable because the guarded provider is disabled.",
        )
    secret = derive_privacy_secret(settings)
    store = DatabaseMappingStore(db, secret)
    gateway = PrivacyGateway(secret, store=store)
    provider = NvidiaNimProvider(settings, privacy_gateway=gateway)
    try:
        result = assist_draft_revision(
            provider,
            revision=revision,
            paragraphs=list(paragraphs),
            matter_id=matter_id,
            data_category=data_category,
            gateway=gateway,
            approved_anonymized_external=payload.approved_anonymized_external,
        )
    except DraftAssistBlockedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except DraftAssistRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except Exception as exc:  # provider policy/budget/contract failures fail closed
        if type(exc).__name__ in {
            "ProviderPolicyError",
            "ProviderDisabledError",
            "ProviderBudgetError",
            "ProviderUnavailableError",
            "ProviderContractError",
            "PrivacyError",
            "PrivacyBlockedError",
        }:
            detail = "AI wording assistance refused by provider policy or privacy gateway."
        else:
            detail = f"AI wording assistance refused: {type(exc).__name__}"
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from exc
    _audit(
        db,
        user,
        matter_id,
        "drafting.ai_suggestion_created",
        "draft_revision",
        revision.id,
        {
            "draft": draft.id,
            "revision_number": revision.revision_number,
            "source_content_sha256": revision.content_sha256,
            "suggestion_sha256": result["suggestion_sha256"],
            "applied": False,
            "approved": False,
            "requested_model": result.get("requested_model"),
            "privacy_entities": result.get("privacy_entities", []),
            "prompt_tokens": result.get("prompt_tokens"),
            "completion_tokens": result.get("completion_tokens"),
        },
    )
    db.commit()
    return result
