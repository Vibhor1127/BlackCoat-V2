"""Compare deterministic, retrieval-assisted and verified hybrid factual drafting.

Runs against the synthetic fixture in
``data/evaluation/hybrid_drafting_scenarios_v1.json`` using a throwaway SQLite
database. Deterministic and retrieval-assisted arms are always measured offline.
The verified hybrid arm runs only with ``--confirm-live``, an authorized key and
the configured NVIDIA model route; no confidential data is used. Writing quality
and legal correctness stay explicitly unmeasured until advocate evaluation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from blackcoat import drafting, hybrid_generation  # noqa: E402
from blackcoat.config import get_settings  # noqa: E402
from blackcoat.draft_consistency import (  # noqa: E402
    extract_financial_references,
)
from blackcoat.drafting import _create_revision  # noqa: E402
from blackcoat.guard import DataCategory  # noqa: E402
from blackcoat.models import (  # noqa: E402
    AuthorityAssessment,
    Base,
    Document,
    DocumentVersion,
    DraftDocument,
    EvidenceBundle,
    EvidenceBundleItem,
    FindingEvidence,
    GstReconciliationRun,
    InvestigationFinding,
    LegalAuthorityLink,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterAllegation,
    User,
)
from blackcoat.nim import (  # noqa: E402
    NvidiaNimProvider,
    derive_privacy_secret,
)
from blackcoat.privacy import DatabaseMappingStore, PrivacyGateway  # noqa: E402
from blackcoat.retrieval import SearchFilters, search_passages  # noqa: E402
from blackcoat.verification_integration import verify_draft_revision  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

FIXTURE = ROOT / "data" / "evaluation" / "hybrid_drafting_scenarios_v1.json"
DEFAULT_OUTPUT = ROOT / "data" / "evaluation" / "hybrid_drafting_report.json"
ARMS = ("deterministic", "retrieval_assisted", "verified_hybrid")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _user(db: Session) -> User:
    rows = db.query(User).all()
    if rows:
        return rows[0]
    user = User(
        email="hybrid-eval@example.test",
        display_name="Hybrid evaluator",
        password_hash="not-a-login-password",  # noqa: S106
        role="admin",
    )
    db.add(user)
    db.flush()
    return user


def seed_scenario(db: Session, scenario: dict[str, Any], user: User) -> dict[str, Any]:
    now = datetime.now(UTC)
    matter = Matter(
        reference=scenario["reference"],
        title=scenario["title"],
        jurisdiction=scenario["jurisdiction"],
        data_classification="synthetic_evaluation",
        data_classification_basis="Synthetic evaluation fixture approved for hybrid drafting.",
        data_classification_approved_by_id=user.id,
        data_classification_approved_at=now,
    )
    db.add(matter)
    db.flush()
    document = Document(
        matter_id=matter.id, title="Synthetic invoice bundle", created_by_id=user.id
    )
    db.add(document)
    db.flush()
    version = DocumentVersion(
        document_id=document.id,
        version_number=1,
        original_filename=f"{scenario['id']}-invoice.pdf",
        media_type="application/pdf",
        size_bytes=100,
        sha256=_hash(f"{scenario['id']}:invoice-version"),
        storage_key=f"synthetic/eval/{scenario['id']}/invoice",
        processing_state="available",
        uploaded_by_id=user.id,
    )
    db.add(version)
    db.flush()
    allegation_spec = scenario["allegation"]
    allegation = MatterAllegation(
        matter_id=matter.id,
        reference=allegation_spec["reference"],
        text=allegation_spec["text"],
        provision=allegation_spec["provision"],
        amount=float(Decimal(allegation_spec["amount"])),
        tax_period=allegation_spec["tax_period"],
        document_id=document.id,
        document_version_id=version.id,
        page_number=1,
        created_by_id=user.id,
    )
    db.add(allegation)
    db.flush()
    fact = InvestigationFinding(
        matter_id=matter.id,
        kind="reviewed_fact",
        text=scenario["finding_fact"],
        authority="client_statement",
        review_state="reviewed",
        created_by_id=user.id,
    )
    issue = InvestigationFinding(
        matter_id=matter.id,
        kind="legal_issue",
        text=scenario["issue_text"],
        authority="client_statement",
        review_state="reviewed",
        created_by_id=user.id,
    )
    ground = InvestigationFinding(
        matter_id=matter.id,
        kind="potential_ground",
        text=scenario["ground_text"],
        authority="client_statement",
        review_state="reviewed",
        created_by_id=user.id,
    )
    remedy = InvestigationFinding(
        matter_id=matter.id,
        kind="remedy",
        text=scenario["remedy_text"],
        authority="client_statement",
        review_state="reviewed",
        created_by_id=user.id,
    )
    db.add_all([fact, issue, ground, remedy])
    db.flush()
    db.add(
        FindingEvidence(
            finding_id=fact.id,
            document_id=document.id,
            document_version_id=version.id,
            page_number=1,
            relevance="supports",
            note=scenario["evidence_note"],
            added_by_id=user.id,
        )
    )
    run = GstReconciliationRun(
        matter_id=matter.id,
        tax_period=scenario["gst_run"]["tax_period"],
        status="completed",
        input_json="{}",
        result_json=json.dumps(scenario["gst_run"]["result"], sort_keys=True),
        created_by_id=user.id,
    )
    db.add(run)
    bundle = EvidenceBundle(
        matter_id=matter.id,
        title="Synthetic invoice bundle",
        regime="gst",
        transaction_reference="TXN-SYN-1",
        transaction_date=now,
        narrative="Synthetic invoice, payment and goods receipt.",
        reviewer_decision="accepted",
        reviewer_note="Synthetic fixture review.",
        reviewed_by_id=user.id,
        reviewed_at=now,
        created_by_id=user.id,
    )
    db.add(bundle)
    db.flush()
    db.add(
        EvidenceBundleItem(
            bundle_id=bundle.id,
            document_id=document.id,
            document_version_id=version.id,
            page_number=1,
            item_type="supplier_invoice",
            occurred_on=now,
            sequence=1,
            authority_level="party_record",
            added_by_id=user.id,
        )
    )
    db.flush()
    links: dict[str, dict[str, str]] = {}
    passages: list[dict[str, Any]] = []
    for spec in scenario["passages"]:
        key = spec["key"]
        source = LegalSource(
            source_key=f"eval-{scenario['id']}-{key}",
            source_type=spec["source_type"],
            title=spec["title"],
            issuing_authority="Synthetic evaluation fixture",
            jurisdiction="India",
            citation=spec["passage_citation"],
            citation_key=f"eval-{scenario['id']}-{key}",
            canonical_url="urn:blackcoat:synthetic:hybrid-eval",
            license_status="synthetic",
            reuse_allowed=True,
            verification_state="source_authenticated",
            created_at=now,
            updated_at=now,
        )
        db.add(source)
        db.flush()
        version_row = LegalSourceVersion(
            source_id=source.id,
            version_label="v1",
            sha256=_hash(f"{scenario['id']}:{key}:v1"),
            media_type="text/plain",
            byte_size=len(spec["text"]),
            verification_state="source_authentic",
            professional_review_state="approved",
            version_status="current",
            created_at=now,
        )
        db.add(version_row)
        db.flush()
        passage = LegalPassage(
            source_version_id=version_row.id,
            page_number=1,
            paragraph_number=1,
            anchor=spec["anchor"],
            citation=spec["passage_citation"],
            text=spec["text"],
            text_sha256=_hash(spec["text"]),
            source_verified=True,
            source_authenticated=True,
            extraction_state="synthetic_fixture",
            review_state="reviewed",
            professional_reviewed=True,
            created_at=now,
        )
        db.add(passage)
        db.flush()
        passages.append(
            {
                "key": key,
                "passage_id": passage.id,
                "source_id": source.id,
                "version_id": version_row.id,
                "spec": spec,
            }
        )
        if spec.get("linked_initial"):
            link = LegalAuthorityLink(
                matter_id=matter.id,
                subject_type="finding",
                subject_id=issue.id,
                source_id=source.id,
                source_version_id=version_row.id,
                passage_id=passage.id,
                citation=spec["passage_citation"],
                authority_type=spec["source_type"],
                verification_state="professionally_verified",
                professional_review_state="professionally_verified",
                link_role="supports",
                created_by_id=user.id,
            )
            db.add(link)
            db.flush()
            db.add(
                AuthorityAssessment(
                    authority_link_id=link.id,
                    matter_id=matter.id,
                    role="supporting",
                    binding_state="persuasive",
                    passage_supports=True,
                    treatment_known=True,
                    created_by_id=user.id,
                )
            )
            links[key] = {"link_id": link.id}
    db.commit()
    return {
        "matter_id": matter.id,
        "issue_id": issue.id,
        "document_id": document.id,
        "version_id": version.id,
        "passages": passages,
        "links": links,
    }


def _normalise_deterministic(
    paragraphs: list[dict[str, Any]], packet: dict[str, Any]
) -> list[dict[str, Any]]:
    evidence_lookup = {
        (
            item.get("document_id"),
            item.get("document_version_id"),
            item.get("page_number"),
        ): item["id"]
        for item in packet.get("evidence_references", [])
    }
    binding = packet.get("_binding", {})
    # Deterministic paragraphs carry stored record ids; the case packet and the
    # scoring contract use the short model-facing aliases.
    finding_alias = {
        str(record_id): alias for alias, record_id in binding.get("findings", {}).items()
    }
    authority_alias = {
        str(details.get("link_id")): alias
        for alias, details in binding.get("authorities", {}).items()
        if isinstance(details, dict) and details.get("link_id")
    }
    step_map = {
        "FACT": "FACT",
        "EVIDENCE": "EVIDENCE",
        "LEGAL_ISSUE": "FACT",
        "STATUTORY_PROVISION": "STATUTORY_CONDITION",
        "VERIFIED_AUTHORITY": "STATUTORY_CONDITION",
        "APPLICATION_TO_FACTS": "ARGUMENT",
        "COUNTERARGUMENT": "COUNTERARGUMENT",
        "REMEDY": "RELIEF",
    }
    result = []
    for paragraph in paragraphs:
        evidence_ids = []
        for link in paragraph.get("evidence_links", []):
            marker = (
                link.get("document_id"),
                link.get("document_version_id"),
                link.get("page_number"),
            )
            if marker in evidence_lookup:
                evidence_ids.append(evidence_lookup[marker])
        result.append(
            {
                "section_key": paragraph["section_key"],
                "chain_step": step_map.get(paragraph.get("chain_step", ""), "ARGUMENT"),
                "text": paragraph.get("text", ""),
                "finding_ids": [
                    finding_alias.get(str(item), str(item))
                    for item in paragraph.get("finding_ids", [])
                ],
                "evidence_ids": list(dict.fromkeys(evidence_ids)),
                "authority_link_ids": [
                    authority_alias.get(str(item), str(item))
                    for item in paragraph.get("authority_link_ids", [])
                ],
                "unresolved": ["blocked"] if paragraph.get("blocked") else [],
            }
        )
    return result


def _normalise_hybrid(output: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for section in output.get("sections", []) if isinstance(output, dict) else []:
        if not isinstance(section, dict):
            continue
        for paragraph in section.get("paragraphs", []):
            if not isinstance(paragraph, dict):
                continue
            result.append(
                {
                    "section_key": section.get("section_key", ""),
                    "chain_step": paragraph.get("chain_step", ""),
                    "text": paragraph.get("text", ""),
                    "finding_ids": list(paragraph.get("finding_ids", [])),
                    "evidence_ids": list(paragraph.get("evidence_ids", [])),
                    "authority_link_ids": list(paragraph.get("authority_link_ids", [])),
                    "unresolved": list(paragraph.get("unresolved", [])),
                }
            )
    return result


def score_arm(
    packet: dict[str, Any],
    paragraphs: list[dict[str, Any]],
    template_key: str,
    *,
    verification: dict[str, Any] | None,
    latency_ms: float,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    estimated_cost_usd: str | None,
) -> dict[str, Any]:
    required_sections = list(packet["template"]["sections"])
    allowed_sections = set(required_sections)
    finding_ids = {str(row["id"]) for row in packet.get("reviewed_findings", [])}
    evidence_ids = {str(row["id"]) for row in packet.get("evidence_references", [])}
    authorities = {
        str(row["authority_link_id"]): row for row in packet.get("verified_legal_propositions", [])
    }
    valid_authority_ids = {
        key
        for key, row in authorities.items()
        if row.get("version_sha256") and row.get("version_status") == "current"
    }
    material_ids = {str(item) for item in packet.get("material_issue_ids", [])}
    allowed_figures: set[Decimal] = set()
    for value in packet.get("allowed_figures", []):
        try:
            allowed_figures.add(Decimal(str(value)).quantize(Decimal("0.01")))
        except InvalidOperation:
            pass
    legal_texts = " ".join(
        f"{row.get('citation', '')} {row.get('source_citation', '')} "
        f"{row.get('passage_citation', '')} {row.get('exact_text', '')} "
        f"{row.get('source_title', '')}"
        for row in authorities.values()
    )
    allowed_statute_refs = hybrid_generation._statute_tokens(legal_texts)
    allowed_case_text = hybrid_generation._normalise_legal_text(legal_texts)
    allowed_act_years = hybrid_generation._act_year_tokens(legal_texts)

    total_refs = 0
    unsupported_refs = 0
    covered_issues: set[str] = set()
    financial_refs = 0
    financial_mismatches = 0
    citation_refs = 0
    citation_mismatches = 0
    date_mismatches = 0
    allowed_dates = hybrid_generation._allowed_dates_in_packet(packet)
    admissions = 0
    present_sections: set[str] = set()
    unresolved_markers = False
    for paragraph in paragraphs:
        section_key = paragraph["section_key"]
        if section_key in allowed_sections:
            present_sections.add(section_key)
        text = paragraph["text"]
        if "[unresolved" in text.casefold() or paragraph.get("unresolved"):
            unresolved_markers = True
        for key in paragraph.get("finding_ids", []):
            total_refs += 1
            if key in finding_ids:
                covered_issues.add(key)
            else:
                unsupported_refs += 1
        for key in paragraph.get("evidence_ids", []):
            total_refs += 1
            if key not in evidence_ids:
                unsupported_refs += 1
        for key in paragraph.get("authority_link_ids", []):
            total_refs += 1
            citation_refs += 1
            if key in valid_authority_ids:
                continue
            unsupported_refs += 1
            citation_mismatches += 1
        for ref in extract_financial_references(text):
            financial_refs += 1
            if allowed_figures and ref.amount not in allowed_figures:
                financial_mismatches += 1
        for match in hybrid_generation.STATUTE_REF_RE.finditer(text):
            citation_refs += 1
            token = match.group(0).casefold().replace(" ", "").replace(".", "")
            if token not in allowed_statute_refs:
                citation_mismatches += 1
        for match in hybrid_generation.CASE_NAME_RE.finditer(text):
            citation_refs += 1
            name = hybrid_generation._normalise_legal_text(f"{match.group(1)} v {match.group(2)}")
            if name not in allowed_case_text:
                citation_mismatches += 1
        for token in hybrid_generation._act_year_tokens(text):
            citation_refs += 1
            if token not in allowed_act_years:
                citation_mismatches += 1
        found_dates: list[str] = []
        for pattern in hybrid_generation.DATE_RES:
            for match in pattern.finditer(text):
                parsed = hybrid_generation._parse_date(match)
                if parsed is not None:
                    found_dates.append(parsed)
        for date_value in set(found_dates):
            if allowed_dates and date_value not in allowed_dates:
                date_mismatches += 1
        if hybrid_generation._admission_found(text):
            admissions += 1

    material_covered = material_ids & covered_issues
    complete = (
        bool(paragraphs)
        and all(section in present_sections for section in required_sections)
        and not unresolved_markers
    )
    fact_dates: list[str] = []
    for paragraph in paragraphs:
        if paragraph["section_key"] != "statement_of_facts":
            continue
        for pattern in hybrid_generation.DATE_RES:
            for match in pattern.finditer(paragraph["text"]):
                parsed = hybrid_generation._parse_date(match)
                if parsed is not None:
                    fact_dates.append(parsed)
    if len(fact_dates) != len(set(fact_dates)):
        fact_dates = sorted(set(fact_dates))
    out_of_order = sum(
        1
        for previous, current in zip(fact_dates, fact_dates[1:], strict=False)
        if current < previous
    )
    return {
        "paragraph_count": len(paragraphs),
        "sections_present": len(present_sections),
        "sections_required": len(required_sections),
        "draft_completeness": 1.0 if complete else 0.0,
        "factual_fidelity": (round(1 - unsupported_refs / total_refs, 4) if total_refs else None),
        "unsupported_claim_rate": (round(unsupported_refs / total_refs, 4) if total_refs else None),
        "financial_consistency": (
            round(1 - financial_mismatches / financial_refs, 4) if financial_refs else None
        ),
        "financial_reference_count": financial_refs,
        "financial_mismatch_count": financial_mismatches,
        "citation_support": (
            round(1 - citation_mismatches / citation_refs, 4) if citation_refs else 1.0
        ),
        "citation_reference_count": citation_refs,
        "citation_mismatch_count": citation_mismatches,
        "issue_coverage": (
            round(len(material_covered) / len(material_ids), 4) if material_ids else None
        ),
        "material_issues_total": len(material_ids),
        "material_issues_covered": len(material_covered),
        "contradiction_rate": (
            round((admissions + out_of_order + date_mismatches) / len(paragraphs), 4)
            if paragraphs
            else None
        ),
        "admission_count": admissions,
        "chronology_violation_count": out_of_order,
        "altered_date_count": date_mismatches,
        "verification_rejection_rate": (
            1.0
            if verification and verification.get("approval_blocked")
            else 0.0
            if verification
            else None
        ),
        "verification_issue_codes": list(verification.get("issue_codes", []))
        if verification
        else [],
        "verification_approval_blockers": list(verification.get("approval_blockers", []))[:10]
        if verification
        else [],
        "latency_ms": round(latency_ms, 2),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": (
            (prompt_tokens or 0) + (completion_tokens or 0)
            if prompt_tokens is not None or completion_tokens is not None
            else None
        ),
        "estimated_cost_usd": estimated_cost_usd,
        "writing_quality": {
            "status": "not_measured",
            "reason": "Requires independent advocate evaluation of blinded drafts.",
        },
        "legal_correctness": {
            "status": "not_measured",
            "reason": "Requires independent advocate evaluation of blinded drafts.",
        },
    }


def _packet_for(db: Session, matter: Matter, draft: DraftDocument, revision: Any) -> dict[str, Any]:
    return hybrid_generation.build_case_packet(db, matter, draft, revision)


def _retrieve_extra_links(
    db: Session, user: User, matter: Matter, seeded: dict[str, Any]
) -> tuple[int, int, float]:
    started = time.perf_counter()
    db.expire_all()
    query = "input tax credit invoice payment goods receipt"
    hits = search_passages(db, query, limit=10, filters=SearchFilters(limit=10))
    hit_ids = {hit.passage_id for hit in hits}
    by_passage = {row["passage_id"]: row for row in seeded["passages"]}
    added = 0
    for passage_id in hit_ids:
        seeded_row = by_passage.get(passage_id)
        if seeded_row is None:
            continue
        spec = seeded_row["spec"]
        if spec.get("linked_initial") or seeded_row["key"] in seeded["links"]:
            continue
        role = spec.get("role", "supporting")
        link = LegalAuthorityLink(
            matter_id=matter.id,
            subject_type="finding",
            subject_id=seeded["issue_id"],
            source_id=seeded_row["source_id"],
            source_version_id=seeded_row["version_id"],
            passage_id=passage_id,
            citation=spec["passage_citation"],
            authority_type=spec["source_type"],
            verification_state="professionally_verified",
            professional_review_state="professionally_verified",
            link_role="adverse" if role == "adverse" else "supports",
            created_by_id=user.id,
        )
        db.add(link)
        db.flush()
        db.add(
            AuthorityAssessment(
                authority_link_id=link.id,
                matter_id=matter.id,
                role="adverse" if role == "adverse" else "supporting",
                binding_state="persuasive" if spec["source_type"] == "judgment" else None,
                passage_supports=role != "adverse",
                treatment_known=True,
                differing_facts=(
                    "Synthetic adverse case involved no proof of goods receipt."
                    if role == "adverse"
                    else None
                ),
                created_by_id=user.id,
            )
        )
        seeded["links"][seeded_row["key"]] = {"link_id": link.id}
        added += 1
    db.commit()
    db.expire_all()
    elapsed = (time.perf_counter() - started) * 1000
    return len(hit_ids), added, elapsed


def run_evaluation(confirm_live: bool) -> dict[str, Any]:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    settings = get_settings()
    live_provider: NvidiaNimProvider | None = None
    live_blocked_reason: str | None = None
    gateway: PrivacyGateway | None = None
    if confirm_live:
        with SessionLocal() as probe:
            secret = derive_privacy_secret(settings)
            gateway = PrivacyGateway(secret, store=DatabaseMappingStore(probe, secret))
            live_provider = NvidiaNimProvider(settings, privacy_gateway=gateway)
        if not live_provider.enabled:
            live_blocked_reason = (
                "Provider disabled: --confirm-live needs an authorized key and model route."
            )
    scenarios_report: list[dict[str, Any]] = []
    with SessionLocal() as db:
        user = _user(db)
        db.commit()
        for scenario in fixture["scenarios"]:
            seeded = seed_scenario(db, scenario, user)
            matter = db.get(Matter, seeded["matter_id"])
            template_key = scenario["template_key"]

            # Arm 1: deterministic drafting from initial recorded links.
            started = time.perf_counter()
            draft1 = DraftDocument(
                matter_id=matter.id,
                draft_type=template_key,
                template_label=drafting.TEMPLATE_BY_KEY[template_key]["label"],
                title="Deterministic evaluation draft",
                status="preliminary_skeleton",
                current_revision_number=1,
                created_by_id=user.id,
            )
            db.add(draft1)
            db.flush()
            rev1, rows1 = _create_revision(db, user, draft1, 1)
            db.flush()
            verification1 = verify_draft_revision(db, matter, rev1)
            db.commit()
            latency1 = (time.perf_counter() - started) * 1000
            packet1 = _packet_for(db, matter, draft1, rev1)
            det_paragraphs = [
                {
                    "section_key": row.section_key,
                    "chain_step": row.chain_step,
                    "text": row.text,
                    "finding_ids": json.loads(row.finding_ids_json),
                    "evidence_links": json.loads(row.evidence_links_json),
                    "authority_link_ids": json.loads(row.authority_link_ids_json),
                    "blocked": row.blocked,
                }
                for row in rows1
            ]
            det_score = score_arm(
                packet1,
                _normalise_deterministic(det_paragraphs, packet1),
                template_key,
                verification=verification1,
                latency_ms=latency1,
                prompt_tokens=0,
                completion_tokens=0,
                estimated_cost_usd="0.000000",
            )

            # Arm 2: governed retrieval adds verified authorities, then deterministic builder.
            hit_count, added_links, retrieval_ms = _retrieve_extra_links(db, user, matter, seeded)
            started2 = time.perf_counter()
            draft2 = DraftDocument(
                matter_id=matter.id,
                draft_type=template_key,
                template_label=drafting.TEMPLATE_BY_KEY[template_key]["label"],
                title="Retrieval-assisted evaluation draft",
                status="preliminary_skeleton",
                current_revision_number=1,
                created_by_id=user.id,
            )
            db.add(draft2)
            db.flush()
            rev2, rows2 = _create_revision(db, user, draft2, 1)
            db.flush()
            verification2 = verify_draft_revision(db, matter, rev2)
            db.commit()
            latency2 = (time.perf_counter() - started2) * 1000 + retrieval_ms
            packet2 = _packet_for(db, matter, draft2, rev2)
            ret_paragraphs = [
                {
                    "section_key": row.section_key,
                    "chain_step": row.chain_step,
                    "text": row.text,
                    "finding_ids": json.loads(row.finding_ids_json),
                    "evidence_links": json.loads(row.evidence_links_json),
                    "authority_link_ids": json.loads(row.authority_link_ids_json),
                    "blocked": row.blocked,
                }
                for row in rows2
            ]
            ret_score = score_arm(
                packet2,
                _normalise_deterministic(ret_paragraphs, packet2),
                template_key,
                verification=verification2,
                latency_ms=latency2,
                prompt_tokens=0,
                completion_tokens=0,
                estimated_cost_usd="0.000000",
            )

            # Arm 3: verified hybrid generative drafting on the same retrieved record.
            if not confirm_live:
                hybrid_arm: dict[str, Any] = {
                    "status": "blocked_requires_confirm_live",
                    "reason": "Pass --confirm-live with authorized credentials to run the model.",
                }
            elif live_provider is None or not live_provider.enabled:
                hybrid_arm = {
                    "status": "blocked_provider_disabled",
                    "reason": live_blocked_reason,
                }
            else:
                run = hybrid_generation.run_hybrid_generation(
                    db,
                    matter=matter,
                    draft=draft2,
                    revision=rev2,
                    user=user,
                    provider=live_provider,
                    settings=settings,
                    data_category=DataCategory.SYNTHETIC,
                    gateway=gateway,
                )
                db.commit()
                output = json.loads(run.output_json or "{}")
                verification3 = json.loads(run.verification_json or "{}")
                try:
                    output_dict = output if isinstance(output, dict) else {}
                    score = score_arm(
                        packet2,
                        _normalise_hybrid(output_dict),
                        template_key,
                        verification=verification3,
                        latency_ms=run.latency_ms,
                        prompt_tokens=run.prompt_tokens,
                        completion_tokens=run.completion_tokens,
                        estimated_cost_usd=run.estimated_cost_usd,
                    )
                    hybrid_arm = {
                        "status": run.status,
                        "model": run.model,
                        "requested_model": run.requested_model,
                        "correction_attempts": run.correction_attempts,
                        "verification_issue_codes": verification3.get("issue_codes", []),
                        "verification_approval_blocked": verification3.get("approval_blocked"),
                        "metrics": score,
                    }
                except Exception as exc:  # noqa: BLE001
                    hybrid_arm = {
                        "status": "evaluation_error",
                        "error": type(exc).__name__,
                        "verification_approval_blocked": verification3.get("approval_blocked"),
                    }

            scenarios_report.append(
                {
                    "id": scenario["id"],
                    "reference": scenario["reference"],
                    "template_key": template_key,
                    "retrieval": {
                        "query": scenario["retrieval_query"],
                        "hits": hit_count,
                        "added_links": added_links,
                        "latency_ms": round(retrieval_ms, 2),
                    },
                    "arms": {
                        "deterministic": {
                            "status": "completed_offline",
                            "draft_id": draft1.id,
                            "revision_id": rev1.id,
                            "metrics": det_score,
                        },
                        "retrieval_assisted": {
                            "status": "completed_offline",
                            "draft_id": draft2.id,
                            "revision_id": rev2.id,
                            "metrics": ret_score,
                        },
                        "verified_hybrid": hybrid_arm,
                    },
                }
            )
    aggregate: dict[str, Any] = {}
    for arm in ARMS:
        arm_metrics = []
        statuses = []
        cost = Decimal("0")
        for scenario in scenarios_report:
            entry = scenario["arms"][arm]
            statuses.append(entry["status"])
            metrics = entry.get("metrics")
            if metrics and (
                entry.get("verification_approval_blocked") is not None
                or arm != "verified_hybrid"
                or "status" in entry
            ):
                arm_metrics.append(metrics)
                if metrics.get("estimated_cost_usd"):
                    try:
                        cost += Decimal(str(metrics["estimated_cost_usd"]))
                    except InvalidOperation:
                        pass
        keys = (
            "draft_completeness",
            "factual_fidelity",
            "unsupported_claim_rate",
            "financial_consistency",
            "citation_support",
            "issue_coverage",
            "contradiction_rate",
            "verification_rejection_rate",
            "latency_ms",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
        )
        averaged: dict[str, Any] = {}
        for key in keys:
            values = [
                float(metrics[key]) for metrics in arm_metrics if metrics.get(key) is not None
            ]
            averaged[key] = round(sum(values) / len(values), 4) if values else None
        aggregate[arm] = {
            "scenarios_with_metrics": len(arm_metrics),
            "statuses": statuses,
            "mean_metrics": averaged,
            "total_estimated_cost_usd": f"{cost:.6f}",
        }
    return {
        "report_version": "hybrid_drafting_evaluation_v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "mode": "live_confirmed" if confirm_live else "offline_no_live_call",
        "fixture": str(FIXTURE.relative_to(ROOT)).replace("\\", "/"),
        "scenario_count": len(scenarios_report),
        "requested_model": hybrid_generation.HYBRID_MODEL,
        "aggregate": aggregate,
        "scenarios": scenarios_report,
        "unmeasured": {
            "writing_quality": "Requires independent advocate blinded evaluation.",
            "legal_correctness": "Requires independent advocate blinded evaluation.",
            "professional_approval": "Never produced by this evaluation.",
        },
        "limitations": [
            "Synthetic fixtures only; no real notice, taxpayer or judgment is represented.",
            "Deterministic and retrieval-assisted arms use the existing deterministic builder "
            "and independent verifier.",
            "The verified hybrid arm tests the controlled provider pipeline and deterministic "
            "output verifier.",
            "Verification rejection is a gate outcome, not a measure of legal correctness.",
            "No training, fine-tuning, deployment or filing occurs.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    report = run_evaluation(args.confirm_live)
    output = Path(args.output)
    output.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
