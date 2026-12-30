"""Read-only legal knowledge-graph traversal over existing PostgreSQL relationships.

This is BlackCoat's matter/legal graph, not Graphify's repository code graph. It
uses existing foreign keys and link tables; no graph database is introduced.
Traversal supports evidence traceability, contradiction detection and retrieval
review without changing any legal record.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from .auth import CurrentUser, DbDependency
from .matters import require_matter_access
from .models import (
    AuthorityAssessment,
    Document,
    DocumentVersion,
    FindingEvidence,
    InvestigationFinding,
    LegalAuthorityLink,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterAllegation,
)
from .permissions import MatterAction

router = APIRouter(prefix="/matters/{matter_id}", tags=["legal-graph"])

VERIFIED_LINK_STATES = {"source_authentic", "professionally_verified"}


def build_legal_graph(db: DbDependency, matter_id: str) -> dict[str, Any]:
    """Return nodes, typed edges and review gaps built from stored relationships."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    edge_keys: set[tuple[str, str, str]] = set()

    def node(key: str, kind: str, label: str, **extra: Any) -> str:
        node_id = f"{kind}:{key}"
        nodes.setdefault(
            node_id,
            {"id": node_id, "kind": kind, "key": key, "label": label[:200], **extra},
        )
        return node_id

    def edge(source: str, target: str, relation: str, **extra: Any) -> None:
        marker = (source, target, relation)
        if marker in edge_keys:
            return
        edge_keys.add(marker)
        edges.append({"source": source, "target": target, "relation": relation, **extra})

    matter = db.get(Matter, matter_id)
    if matter is None:
        return {"matter_id": matter_id, "nodes": [], "edges": [], "gaps": [], "counts": {}}
    matter_node = node(
        matter_id,
        "matter",
        matter.reference,
        title=matter.title,
        data_classification=matter.data_classification,
    )
    allegations = db.scalars(
        select(MatterAllegation)
        .where(MatterAllegation.matter_id == matter_id)
        .order_by(MatterAllegation.created_at)
    ).all()
    for allegation in allegations:
        allegation_node = node(
            allegation.id,
            "allegation",
            f"{allegation.reference} {allegation.provision}".strip(),
            provision=allegation.provision,
            amount=allegation.amount,
            tax_period=allegation.tax_period,
        )
        edge(matter_node, allegation_node, "matter_has_allegation")

    findings = db.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.matter_id == matter_id)
        .order_by(InvestigationFinding.created_at, InvestigationFinding.id)
    ).all()
    finding_nodes: dict[str, str] = {}
    for finding in findings:
        finding_node = node(
            finding.id,
            "finding",
            f"{finding.kind}: {finding.text}",
            finding_kind=finding.kind,
            review_state=finding.review_state,
        )
        finding_nodes[finding.id] = finding_node
        edge(matter_node, finding_node, "matter_has_finding")
        if finding.kind in {"potential_ground", "ground", "legal_issue"}:
            for allegation in allegations:
                if allegation.provision and allegation.provision in finding.text:
                    edge(
                        f"allegation:{allegation.id}",
                        finding_node,
                        "allegation_raises_issue",
                    )

    evidence_rows = (
        db.scalars(
            select(FindingEvidence)
            .where(FindingEvidence.finding_id.in_([row.id for row in findings]))
            .order_by(FindingEvidence.id)
        ).all()
        if findings
        else []
    )
    evidence_by_finding: dict[str, list[str]] = {}
    evidence_by_document: dict[str, list[FindingEvidence]] = {}
    for evidence in evidence_rows:
        evidence_node = node(
            evidence.id,
            "evidence",
            evidence.note or f"Page {evidence.page_number}",
            page_number=evidence.page_number,
            relevance=evidence.relevance,
            document_id=evidence.document_id,
        )
        evidence_by_finding.setdefault(evidence.finding_id, []).append(evidence.id)
        evidence_by_document.setdefault(evidence.document_id, []).append(evidence)
        if evidence.finding_id in finding_nodes:
            edge(evidence_node, finding_nodes[evidence.finding_id], "evidence_supports_finding")
            edge(finding_nodes[evidence.finding_id], evidence_node, "finding_relies_on_evidence")

    documents = db.scalars(
        select(Document).where(Document.matter_id == matter_id).order_by(Document.created_at)
    ).all()
    for document in documents:
        document_node = node(document.id, "document", document.title)
        edge(matter_node, document_node, "matter_has_document")
        versions = db.scalars(
            select(DocumentVersion).where(DocumentVersion.document_id == document.id)
        ).all()
        for version in versions:
            version_node = node(
                version.id,
                "document_version",
                f"{document.title} v{version.version_number}",
                processing_state=version.processing_state,
            )
            edge(document_node, version_node, "document_has_version")
            for evidence in evidence_by_document.get(document.id, []):
                if evidence.document_version_id == version.id:
                    edge(f"evidence:{evidence.id}", version_node, "evidence_from_version")

    links = db.scalars(
        select(LegalAuthorityLink)
        .where(LegalAuthorityLink.matter_id == matter_id)
        .order_by(LegalAuthorityLink.created_at, LegalAuthorityLink.id)
    ).all()
    assessments = db.scalars(
        select(AuthorityAssessment).where(AuthorityAssessment.matter_id == matter_id)
    ).all()
    assessments_by_link: dict[str, list[AuthorityAssessment]] = {}
    for assessment in assessments:
        assessments_by_link.setdefault(assessment.authority_link_id, []).append(assessment)
    adverse_links: list[dict[str, Any]] = []
    excluded_links: list[dict[str, Any]] = []
    for link in links:
        subject_node: str | None = None
        if link.subject_type == "finding" and link.subject_id in finding_nodes:
            subject_node = finding_nodes[link.subject_id]
        else:
            subject_node = node(
                link.subject_id,
                link.subject_type or "subject",
                f"{link.subject_type}:{link.subject_id}",
            )
            edge(matter_node, subject_node, f"matter_has_{link.subject_type}")
        link_node = node(
            link.id,
            "authority_link",
            link.citation or link.id,
            authority_type=link.authority_type,
            verification_state=link.verification_state,
            professional_review_state=link.professional_review_state,
            link_role=link.link_role,
            anchor=link.anchor,
        )
        edge(subject_node, link_node, "subject_cites_authority")
        passage = db.get(LegalPassage, link.passage_id) if link.passage_id else None
        version = db.get(LegalSourceVersion, link.source_version_id)
        source = db.get(LegalSource, link.source_id)
        if passage is not None:
            passage_node = node(
                passage.id,
                "legal_passage",
                passage.citation or passage.anchor,
                source_verified=passage.source_verified,
                source_authenticated=passage.source_authenticated,
                review_state=passage.review_state,
                professional_reviewed=passage.professional_reviewed,
            )
            edge(link_node, passage_node, "link_points_to_passage")
        if version is not None:
            version_node = node(
                version.id,
                "legal_source_version",
                f"{source.title if source else 'source'} {version.version_label}",
                version_status=version.version_status,
                verification_state=version.verification_state,
                sha256=version.sha256,
            )
            edge(link_node, version_node, "link_bound_to_version")
            if passage is not None:
                edge(f"legal_passage:{passage.id}", version_node, "passage_belongs_to_version")
        if source is not None:
            source_node = node(
                source.id,
                "legal_source",
                source.title,
                source_type=source.source_type,
                citation=source.citation,
                jurisdiction=source.jurisdiction,
            )
            edge(link_node, source_node, "link_from_source")
        for assessment in assessments_by_link.get(link.id, []):
            assessment_node = node(
                assessment.id,
                "authority_assessment",
                f"{assessment.role} ({assessment.binding_state or 'unset'})",
                role=assessment.role,
                binding_state=assessment.binding_state,
                passage_supports=assessment.passage_supports,
                treatment_known=assessment.treatment_known,
            )
            edge(link_node, assessment_node, "authority_has_assessment")
        role = link.link_role
        if role == "adverse" or any(
            row.role in {"adverse", "distinguishable"}
            for row in assessments_by_link.get(link.id, [])
        ):
            adverse_links.append(
                {
                    "authority_link_id": link.id,
                    "subject_type": link.subject_type,
                    "subject_id": link.subject_id,
                    "citation": link.citation,
                    "treatment_known": any(
                        row.treatment_known for row in assessments_by_link.get(link.id, [])
                    ),
                }
            )
        if link.verification_state not in VERIFIED_LINK_STATES:
            excluded_links.append(
                {
                    "authority_link_id": link.id,
                    "subject_id": link.subject_id,
                    "reason": "link_not_independently_verified",
                }
            )

    gaps: list[dict[str, Any]] = []
    for finding in findings:
        if finding.kind in {"legal_issue", "potential_ground", "ground"}:
            linked = [link.id for link in links if link.subject_id == finding.id]
            verified = [
                link.id
                for link in links
                if link.subject_id == finding.id and link.verification_state in VERIFIED_LINK_STATES
            ]
            if not linked:
                gaps.append(
                    {
                        "kind": "issue_without_authority",
                        "finding_id": finding.id,
                        "detail": finding.text[:200],
                    }
                )
            elif not verified:
                gaps.append(
                    {
                        "kind": "issue_without_verified_authority",
                        "finding_id": finding.id,
                        "detail": finding.text[:200],
                    }
                )
        if finding.kind not in {"legal_issue", "remedy"} and not evidence_by_finding.get(
            finding.id
        ):
            gaps.append(
                {
                    "kind": "finding_without_evidence"
                    if finding.review_state == "reviewed"
                    else "unreviewed_finding_without_evidence",
                    "finding_id": finding.id,
                    "detail": finding.text[:200],
                }
            )
    for row in adverse_links:
        if not row["treatment_known"]:
            gaps.append(
                {
                    "kind": "adverse_authority_treatment_unknown",
                    "authority_link_id": row["authority_link_id"],
                    "detail": row["citation"],
                }
            )
    for row in excluded_links:
        gaps.append(
            {
                "kind": "authority_link_not_verified",
                "authority_link_id": row["authority_link_id"],
                "detail": row["reason"],
            }
        )
    for allegation in allegations:
        if not any(
            allegation.provision and allegation.provision in finding.text for finding in findings
        ):
            gaps.append(
                {
                    "kind": "allegation_without_linked_issue",
                    "allegation_id": allegation.id,
                    "detail": allegation.reference,
                }
            )

    kind_counts: dict[str, int] = {}
    for item in nodes.values():
        kind_counts[item["kind"]] = kind_counts.get(item["kind"], 0) + 1
    return {
        "matter_id": matter_id,
        "engine": "postgres_relational_legal_graph_v1",
        "nodes": list(nodes.values()),
        "edges": edges,
        "adverse_authorities": adverse_links,
        "excluded_authorities": excluded_links,
        "gaps": gaps,
        "counts": {
            "nodes": len(nodes),
            "edges": len(edges),
            "node_kinds": kind_counts,
            "findings": len(findings),
            "reviewed_findings": sum(
                1
                for row in findings
                if row.review_state in {"reviewed", "verified", "approved", "advocate_approved"}
            ),
            "evidence_links": len(evidence_rows),
            "documents": len(documents),
            "authority_links": len(links),
            "adverse_authorities": len(adverse_links),
            "gaps": len(gaps),
        },
        "notice": (
            "Graph traversal over existing relational records only. It does not add legal "
            "authority, verify passages, or replace independent verification."
        ),
    }


@router.get("/legal-graph")
def get_legal_graph(matter_id: str, db: DbDependency, user: CurrentUser) -> dict[str, Any]:
    require_matter_access(db, user, matter_id, MatterAction.MATTER_READ)
    return build_legal_graph(db, matter_id)
