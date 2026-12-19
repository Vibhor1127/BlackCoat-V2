"""Operational wiring of the independent verifier into answers and drafts.

Verification is layered and bound to the exact evidence:

* factual verification is kept separate from legal verification;
* citation authenticity, exact quotation, version hash and applicability are
  re-checked against the database, not trusted from a model or caller;
* professional approval is a separate state and stays blocked while any
  material claim is unresolved;
* source or passage changes alter the binding hash and invalidate an earlier
  verification result.

A database hash match still proves only source authenticity. It does not prove
that the provision applies to the matter.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .applicability import _jurisdiction_compatible  # noqa: PLC2701 - shared rule
from .citations import citation_key, verify_citation
from .draft_consistency import check_draft_consistency
from .legal_versions import VERIFIED_STATES
from .models import (
    AuthorityAssessment,
    DraftParagraph,
    DraftParagraphReview,
    DraftRevision,
    LegalAuthorityLink,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
)
from .verifier import (
    AuthorityReference,
    VerifiedPassage,
    verify_authorities,
)

ENGINE = "independent_verifier_v2"
NOTICE = (
    "Deterministic independent verification only. Citation authenticity, legal "
    "applicability and professional approval are separate states. A hash match "
    "does not prove that a provision applies to the facts."
)


def _normalise(value: str) -> str:
    return " ".join(value.casefold().split())


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_json(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _as_of_moment(as_of: date | None) -> date:
    return as_of or datetime.now(UTC).date()


def _version_status(version: LegalSourceVersion, passage: LegalPassage, as_of: date | None) -> str:
    if version.version_status in {"superseded", "repealed"}:
        return version.version_status
    if version.version_status != "current":
        return version.version_status
    moment = _as_of_moment(as_of)
    start = version.effective_from.date() if version.effective_from else None
    end = version.effective_to.date() if version.effective_to else None
    if start is not None and moment < start:
        return "not_yet_effective"
    if end is not None and moment >= end:
        return "historical"
    if not (passage.source_verified and passage.source_authenticated):
        return "source_not_authenticated"
    return "current"


def _verified_passage(
    passage: LegalPassage,
    version: LegalSourceVersion,
    source: LegalSource,
    *,
    as_of: date | None = None,
) -> VerifiedPassage:
    reviewed = (
        version.professional_review_state in {"approved", "professionally_verified"}
        and passage.review_state in {"accepted", "reviewed"}
        and passage.professional_reviewed
    )
    return VerifiedPassage(
        passage_id=passage.id,
        citation=passage.citation,
        exact_text=passage.text,
        version_sha256=version.sha256,
        version_status=_version_status(version, passage, as_of),
        jurisdiction=source.jurisdiction,
        kind=passage.kind,
        professional_reviewed=reviewed,
    )


def _load_passage_rows(
    db: Session, passage_ids: list[str]
) -> dict[str, tuple[LegalPassage, LegalSourceVersion, LegalSource]]:
    if not passage_ids:
        return {}
    rows = db.execute(
        select(LegalPassage, LegalSourceVersion, LegalSource)
        .join(LegalSourceVersion, LegalPassage.source_version_id == LegalSourceVersion.id)
        .join(LegalSource, LegalSourceVersion.source_id == LegalSource.id)
        .where(LegalPassage.id.in_(passage_ids))
    ).all()
    return {passage.id: (passage, version, source) for passage, version, source in rows}


def verify_grounded_passages(
    db: Session,
    exact_passages: list[dict[str, object]],
    *,
    question: str,
    as_of: date | None = None,
    jurisdiction: str | None = None,
    adverse_passage_ids: list[str] | None = None,
    established_fact_count: int = 0,
    disputed_fact_count: int = 0,
    matter_evidence_count: int = 0,
) -> dict[str, object]:
    """Re-verify every returned passage against the current database state."""

    passage_ids = [str(row.get("passage_id", "")) for row in exact_passages]
    rows = _load_passage_rows(db, passage_ids)
    verified_passages: list[VerifiedPassage] = []
    refs: list[AuthorityReference] = []
    pre_issues: dict[str, list[str]] = {}
    claims_meta: dict[str, dict[str, object]] = {}
    for index, row in enumerate(exact_passages):
        passage_id = str(row.get("passage_id", ""))
        claim_id = f"passage:{passage_id}"
        issues = pre_issues.setdefault(claim_id, [])
        found_row = rows.get(passage_id)
        if found_row is None:
            refs.append(
                AuthorityReference(
                    authority_id=claim_id,
                    citation=str(row.get("citation", "")),
                    passage_id=passage_id,
                    version_sha256=str(row.get("version_sha256", "")) or None,
                    quoted_text=str(row.get("exact_text", "")),
                    claim_text=question,
                )
            )
            claims_meta[claim_id] = {
                "passage_id": passage_id,
                "citation": str(row.get("citation", "")),
                "quote_sha256": sha256_text(str(row.get("exact_text", ""))),
                "version_sha256": str(row.get("version_sha256", "")),
            }
            continue
        passage, version, source = found_row
        if str(row.get("version_sha256", "")) != version.sha256:
            issues.append("version_hash_mismatch")
        if _normalise(str(row.get("citation", ""))) != _normalise(passage.citation):
            issues.append("citation_identity_mismatch")
        if _normalise(str(row.get("exact_text", ""))) != _normalise(passage.text):
            issues.append("quote_not_in_passage")
        found_citation = verify_citation(db, passage.citation, as_of=as_of)
        citation_text = _normalise(passage.citation)
        source_citation = _normalise(source.citation)
        citation_text_ok = (
            citation_text.startswith(source_citation)
            or source_citation.startswith(citation_text)
            or passage.citation.strip() == source.citation.strip()
        )
        canonical_source_ok = (
            citation_key(source.citation) is not None
            and citation_text_ok
            and source.verification_state in {*VERIFIED_STATES, "source_authenticated"}
            and version.verification_state in {*VERIFIED_STATES, "source_authenticated"}
            and version.professional_review_state != "rejected"
            and passage.source_authenticated
            and passage.source_verified
        )
        resolved_ok = (
            found_citation.source_id == source.id
            and found_citation.version_id == version.id
            and found_citation.source_authenticated
            and (
                found_citation.passage_id == passage.id
                or (found_citation.anchor is not None and found_citation.anchor == passage.anchor)
            )
        )
        if not resolved_ok and not canonical_source_ok:
            issues.append("citation_identity_not_independently_verified")
        if (
            jurisdiction
            and source.jurisdiction
            and not _jurisdiction_compatible(jurisdiction, source.jurisdiction)
        ):
            issues.append("jurisdiction_mismatch")
        verified_passages.append(_verified_passage(passage, version, source, as_of=as_of))
        refs.append(
            AuthorityReference(
                authority_id=claim_id,
                citation=passage.citation,
                passage_id=passage.id,
                version_sha256=str(row.get("version_sha256", "")) or None,
                quoted_text=str(row.get("exact_text", "")),
                claim_text=question,
            )
        )
        claims_meta[claim_id] = {
            "passage_id": passage.id,
            "version_id": version.id,
            "source_id": source.id,
            "citation": passage.citation,
            "kind": passage.kind,
            "version_label": version.version_label,
            "version_status": version.version_status,
            "version_sha256": version.sha256,
            "text_sha256": passage.text_sha256,
            "quote_sha256": sha256_text(str(row.get("exact_text", ""))),
            "professional_review_state": version.professional_review_state,
            "passage_review_state": passage.review_state,
            "order": index,
            "arguably_inapplicable": bool(row.get("arguably_inapplicable")),
            "adverse_authority": bool(row.get("adverse_authority")),
        }
    result = verify_authorities(
        refs,
        passages=verified_passages,
        required_jurisdiction=jurisdiction,
        adverse_authority_ids=tuple(adverse_passage_ids or ()),
    )
    claims: list[dict[str, object]] = []
    withheld: list[str] = []
    displayable_passages: list[str] = []
    authenticity_issues: list[str] = []
    applicability_issues: list[str] = []
    approval_blockers: list[str] = []
    for claim in result.claims:
        meta = claims_meta.get(claim.claim_id, {})
        issues = list(pre_issues.get(claim.claim_id, []))
        issues.extend(issue.code for issue in claim.issues)
        issues = list(dict.fromkeys(issues))
        status = "withheld" if issues else "approved"
        if status == "withheld":
            withheld.append(claim.claim_id)
            approval_blockers.extend(f"{claim.claim_id}:{code}" for code in issues)
        authenticity_codes = {
            "citation_not_found",
            "citation_incomplete",
            "citation_identity_mismatch",
            "citation_identity_not_independently_verified",
            "quote_not_in_passage",
            "version_hash_mismatch",
            "version_inapplicable",
            "jurisdiction_mismatch",
            "citation_not_authenticated",
        }
        applicability_codes = {
            "version_inapplicable",
            "jurisdiction_mismatch",
            "exception_not_addressed",
            "professional_review_pending",
        }
        blocking_display = [code for code in issues if code in authenticity_codes]
        if blocking_display:
            authenticity_issues.extend(blocking_display)
        else:
            displayable_passages.append(str(meta.get("passage_id", "")))
        if any(code in applicability_codes for code in issues):
            applicability_issues.extend(code for code in issues if code in applicability_codes)
        issue_rows: list[dict[str, str]] = [
            {"code": code, "detail": "rechecked against governed evidence"}
            for code in pre_issues.get(claim.claim_id, [])
        ]
        issue_rows.extend({"code": issue.code, "detail": issue.detail} for issue in claim.issues)
        claims.append(
            {
                **meta,
                "claim_id": claim.claim_id,
                "status": status,
                "checks": list(claim.checks),
                "issues": issue_rows,
                "evidence_binding_sha256": sha256_json(
                    {
                        "passage_id": meta.get("passage_id"),
                        "version_id": meta.get("version_id"),
                        "version_sha256": meta.get("version_sha256"),
                        "quote_sha256": meta.get("quote_sha256"),
                        "citation": meta.get("citation"),
                    }
                ),
            }
        )
    claims.sort(key=lambda item: int(item.get("order", 0)))
    binding = sha256_json(
        {
            "engine": ENGINE,
            "question_sha256": sha256_text(question),
            "as_of": as_of.isoformat() if as_of else None,
            "jurisdiction": jurisdiction,
            "claims": [
                {
                    "claim_id": item["claim_id"],
                    "passage_id": item.get("passage_id"),
                    "version_sha256": item.get("version_sha256"),
                    "quote_sha256": item.get("quote_sha256"),
                    "status": item["status"],
                    "issues": [issue["code"] for issue in item["issues"]],
                }
                for item in claims
            ],
        }
    )
    factual_state = (
        "verified_facts_present"
        if established_fact_count > 0
        else "no_professionally_verified_matter_facts"
    )
    return {
        "engine": ENGINE,
        "notice": NOTICE,
        "claims": claims,
        "approved_claim_ids": [item["claim_id"] for item in claims if item["status"] == "approved"],
        "withheld_claim_ids": withheld,
        "displayable_passage_ids": displayable_passages,
        "unresolved_claims": [
            {
                "claim_id": item["claim_id"],
                "citation": item.get("citation"),
                "issues": [issue["code"] for issue in item["issues"]],
            }
            for item in claims
            if item["status"] == "withheld"
        ],
        "adverse_authorities_preserved": list(result.adverse_authorities_preserved),
        "approval_blocked": bool(withheld) or not claims,
        "approval_blockers": list(dict.fromkeys(approval_blockers or ["no_verified_claim"])),
        "professional_review_required": True,
        "dimensions": {
            "factual_verification": {
                "state": factual_state,
                "verified_facts": established_fact_count,
                "unreviewed_facts": disputed_fact_count,
                "linked_matter_evidence": matter_evidence_count,
                "note": (
                    "Matter facts remain separate from statutory text. Only a "
                    "professionally reviewed finding counts as an established fact."
                ),
            },
            "citation_authenticity": {
                "state": "verified" if not authenticity_issues else "failed",
                "verified_passages": len(displayable_passages),
                "returned_passages": len(exact_passages),
                "issue_count": len(authenticity_issues),
                "issues": sorted(set(authenticity_issues)),
            },
            "legal_applicability": {
                "state": "blocked" if applicability_issues else "checked",
                "as_of": as_of.isoformat() if as_of else None,
                "jurisdiction": jurisdiction,
                "issues": sorted(set(applicability_issues)),
                "note": (
                    "Applicability is checked for version status, effective period, "
                    "jurisdiction, exception handling and professional review."
                ),
            },
            "professional_approval": {
                "state": "blocked" if withheld or not claims else "ready",
                "required": True,
                "blocking_claims": withheld,
                "reason": (
                    "Every material claim must be resolved before an advocate can "
                    "approve the affected draft or filing."
                ),
            },
        },
        "binding_sha256": binding,
    }


def verify_draft_revision(
    db: Session, matter: Matter, revision: DraftRevision
) -> dict[str, object]:
    """Verify every authority relied on by one exact draft revision."""

    paragraphs = list(
        db.scalars(
            select(DraftParagraph)
            .where(DraftParagraph.revision_id == revision.id)
            .order_by(DraftParagraph.position, DraftParagraph.id)
        ).all()
    )
    used_ids: list[str] = []
    for paragraph in paragraphs:
        for authority_id in json.loads(paragraph.authority_link_ids_json or "[]"):
            value = str(authority_id)
            if value not in used_ids:
                used_ids.append(value)
    links = (
        list(
            db.scalars(
                select(LegalAuthorityLink).where(
                    LegalAuthorityLink.matter_id == matter.id,
                    LegalAuthorityLink.id.in_(used_ids),
                )
            ).all()
        )
        if used_ids
        else []
    )
    link_by_id = {link.id: link for link in links}
    ordered_links = [link_by_id[item] for item in used_ids if item in link_by_id]
    adverse_ids = [
        link.id
        for link in ordered_links
        if link.link_role == "adverse"
        or any(
            assessment.role in {"adverse", "distinguishable"}
            for assessment in db.scalars(
                select(AuthorityAssessment).where(AuthorityAssessment.authority_link_id == link.id)
            ).all()
        )
    ]
    rows = _load_passage_rows(db, [link.passage_id for link in ordered_links if link.passage_id])
    verified_passages: list[VerifiedPassage] = []
    refs: list[AuthorityReference] = []
    pre_issues: dict[str, list[str]] = {}
    claims_meta: dict[str, dict[str, object]] = {}
    for link in ordered_links:
        issues: list[str] = []
        row = rows.get(link.passage_id) if link.passage_id else None
        if row is None:
            issues.append("citation_not_found")
            refs.append(
                AuthorityReference(
                    authority_id=link.id,
                    citation=link.citation,
                    passage_id=link.passage_id or "",
                    version_sha256=None,
                    quoted_text=None,
                    claim_text="draft authority link",
                )
            )
            claims_meta[link.id] = {
                "citation": link.citation,
                "passage_id": link.passage_id,
                "authority_type": link.authority_type,
            }
            pre_issues[link.id] = issues
            continue
        passage, version, source = row
        if version.id != link.source_version_id or source.id != link.source_id:
            issues.append("version_source_identity_mismatch")
        if not (passage.source_verified and passage.source_authenticated):
            issues.append("citation_not_authenticated")
        if version.verification_state not in {*VERIFIED_STATES, "source_authenticated"}:
            issues.append("citation_not_authenticated")
        if not link.citation.strip():
            issues.append("citation_incomplete")
        resolved = verify_citation(db, link.citation) if link.citation.strip() else None
        if resolved is not None and resolved.status != "not_found":
            if (
                resolved.source_id != source.id
                or resolved.version_id != version.id
                or (resolved.passage_id and resolved.passage_id != passage.id)
            ):
                issues.append("citation_identity_mismatch")
        elif link.citation.strip():
            left = _normalise(link.citation)
            right = _normalise(passage.citation)
            if left not in right and right not in left:
                issues.append("citation_identity_mismatch")
        if source.jurisdiction and matter.jurisdiction:
            if not _jurisdiction_compatible(matter.jurisdiction, source.jurisdiction):
                issues.append("jurisdiction_mismatch")
        reviewed = (
            link.verification_state in {"source_authentic", "professionally_verified"}
            and link.professional_review_state in {"approved", "professionally_verified"}
            and version.professional_review_state in {"approved", "professionally_verified"}
            and passage.review_state in {"accepted", "reviewed"}
            and passage.professional_reviewed
        )
        verified = _verified_passage(passage, version, source)
        if not reviewed:
            verified = VerifiedPassage(
                passage_id=verified.passage_id,
                citation=verified.citation,
                exact_text=verified.exact_text,
                version_sha256=verified.version_sha256,
                version_status=verified.version_status,
                jurisdiction=verified.jurisdiction,
                kind=verified.kind,
                professional_reviewed=False,
            )
        verified_passages.append(verified)
        refs.append(
            AuthorityReference(
                authority_id=link.id,
                citation=passage.citation,
                passage_id=passage.id,
                version_sha256=version.sha256,
                quoted_text=None,
                claim_text="draft authority link",
            )
        )
        claims_meta[link.id] = {
            "citation": link.citation,
            "resolved_citation": passage.citation,
            "passage_id": passage.id,
            "version_id": version.id,
            "source_id": source.id,
            "authority_type": link.authority_type,
            "version_sha256": version.sha256,
            "text_sha256": passage.text_sha256,
            "version_label": version.version_label,
            "version_status": version.version_status,
            "professional_review_state": version.professional_review_state,
            "passage_review_state": passage.review_state,
            "link_verification_state": link.verification_state,
            "link_professional_review_state": link.professional_review_state,
            "order": len(claims_meta),
        }
        pre_issues[link.id] = issues
    result = verify_authorities(
        refs,
        passages=verified_passages,
        adverse_authority_ids=tuple(adverse_ids),
    )
    claims: list[dict[str, object]] = []
    withheld: list[str] = []
    approval_blockers: list[str] = []
    for claim in result.claims:
        meta = claims_meta.get(claim.claim_id, {})
        issues = list(pre_issues.get(claim.claim_id, []))
        issues.extend(issue.code for issue in claim.issues)
        issues = list(dict.fromkeys(issues))
        status = "withheld" if issues else "approved"
        if status == "withheld":
            withheld.append(claim.claim_id)
            approval_blockers.extend(f"{claim.claim_id}:{code}" for code in issues)
        issue_rows = [
            {"code": code, "detail": "rechecked against governed authority"}
            for code in pre_issues.get(claim.claim_id, [])
        ]
        issue_rows.extend({"code": issue.code, "detail": issue.detail} for issue in claim.issues)
        claims.append(
            {
                **meta,
                "claim_id": claim.claim_id,
                "status": status,
                "checks": list(claim.checks),
                "issues": issue_rows,
                "evidence_binding_sha256": sha256_json(
                    {
                        "passage_id": meta.get("passage_id"),
                        "version_sha256": meta.get("version_sha256"),
                        "text_sha256": meta.get("text_sha256"),
                        "citation": meta.get("resolved_citation") or meta.get("citation"),
                    }
                ),
            }
        )
    claims.sort(key=lambda item: int(item.get("order", 0)))
    binding = sha256_json(
        {
            "engine": ENGINE,
            "revision_id": revision.id,
            "content_sha256": revision.content_sha256,
            "authority_claims": [
                {
                    "claim_id": item["claim_id"],
                    "passage_id": item.get("passage_id"),
                    "version_sha256": item.get("version_sha256"),
                    "text_sha256": item.get("text_sha256"),
                    "status": item["status"],
                    "issues": [issue["code"] for issue in item["issues"]],
                }
                for item in claims
            ],
        }
    )
    consistency = check_draft_consistency(db, matter, revision)
    from .drafting import _paragraph_state_sha256

    state_by_paragraph = {item.id: _paragraph_state_sha256(item) for item in paragraphs}
    paragraph_review_rows = db.scalars(
        select(DraftParagraphReview).where(DraftParagraphReview.revision_id == revision.id)
    ).all()
    for review in paragraph_review_rows:
        if review.decision not in {"changes_requested", "rejected"}:
            continue
        if review.revision_content_sha256 != revision.content_sha256:
            continue
        if review.paragraph_state_sha256 != state_by_paragraph.get(review.paragraph_id):
            continue
        approval_blockers.append(f"paragraph_review_{review.decision}:{review.paragraph_id}")
    return {
        "engine": ENGINE,
        "notice": NOTICE,
        "revision_id": revision.id,
        "content_sha256": revision.content_sha256,
        "claims": claims,
        "approved_claim_ids": [item["claim_id"] for item in claims if item["status"] == "approved"],
        "withheld_claim_ids": withheld,
        "unresolved_claims": [
            {
                "claim_id": item["claim_id"],
                "citation": item.get("citation"),
                "issues": [issue["code"] for issue in item["issues"]],
            }
            for item in claims
            if item["status"] == "withheld"
        ],
        "adverse_authorities_preserved": list(result.adverse_authorities_preserved),
        "approval_blocked": bool(withheld) or consistency["approval_blocked"],
        "approval_blockers": list(
            dict.fromkeys([*approval_blockers, *consistency["approval_blockers"]])
        ),
        "consistency": consistency,
        "dimensions": {
            "citation_authenticity": {
                "state": "verified"
                if all(
                    not {
                        "citation_not_found",
                        "citation_not_authenticated",
                        "citation_identity_mismatch",
                        "version_source_identity_mismatch",
                    }
                    & {issue["code"] for issue in item["issues"]}
                    for item in claims
                )
                else "failed"
            },
            "legal_applicability": {
                "state": "checked"
                if not any(
                    issue["code"] in {"version_inapplicable", "jurisdiction_mismatch"}
                    for item in claims
                    for issue in item["issues"]
                )
                else "blocked"
            },
            "professional_approval": {
                "state": "blocked" if withheld else "ready",
                "required": True,
                "blocking_claims": withheld,
            },
        },
        "binding_sha256": binding,
    }


def verify_structured_claim(
    db: Session,
    *,
    claim_id: str,
    citation: str,
    passage_id: str,
    quoted_text: str,
    version_sha256: str | None,
    as_of: date | None = None,
) -> tuple[dict[str, object], dict[str, str]]:
    """Run the layered verifier on one caller or pipeline supplied claim."""

    row = _load_passage_rows(db, [passage_id]).get(passage_id)
    verified_passages: list[VerifiedPassage] = []
    if row is not None:
        passage, version, source = row
        verified_passages.append(_verified_passage(passage, version, source, as_of=as_of))
        effective_citation = passage.citation
    else:
        effective_citation = citation
    result = verify_authorities(
        [
            AuthorityReference(
                authority_id=claim_id,
                citation=effective_citation,
                passage_id=passage_id,
                version_sha256=version_sha256 or None,
                quoted_text=quoted_text or None,
                claim_text=quoted_text or citation,
            )
        ],
        passages=verified_passages,
        required_jurisdiction=None,
    )
    item = result.claims[0]
    issues = list(dict.fromkeys(issue.code for issue in item.issues))
    status = "withheld" if issues else "approved"
    check = {
        "claim_id": claim_id,
        "citation": citation,
        "passage_id": passage_id,
        "status": status,
        "checks": list(item.checks),
        "issues": [{"code": issue.code, "detail": issue.detail} for issue in item.issues],
        "evidence_binding_sha256": sha256_json(
            {
                "passage_id": passage_id,
                "version_sha256": version_sha256,
                "quote_sha256": sha256_text(quoted_text) if quoted_text else None,
            }
        ),
    }
    meta = {
        "status": "withheld" if issues else "supported",
        "reason": "; ".join(issues) if issues else "independent_verification_passed",
    }
    return check, meta
