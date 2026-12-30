"""Editable draft workspace, section locks, supersession and consistency checks."""

from __future__ import annotations

from collections.abc import Generator

import pytest
import test_drafting_and_reports as base
from blackcoat.config import get_settings
from blackcoat.database import get_db
from blackcoat.draft_consistency import check_draft_consistency
from blackcoat.main import app
from blackcoat.models import (
    Base,
    DraftDocument,
    DraftParagraph,
    DraftRevision,
    FindingEvidence,
    Matter,
    MatterAllegation,
    User,
)
from blackcoat.verifier import AuthorityReference, VerifiedPassage, verify_authorities
from blackcoat.workflow import invalidate_approvals
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(base.engine)
    Base.metadata.create_all(base.engine)
    app.dependency_overrides[get_db] = base.override_db
    app.dependency_overrides[get_settings] = lambda: base.SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def _created_draft(owner: TestClient, headers: dict[str, str], ids: dict[str, str]) -> dict:
    response = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts",
        json={"draft_type": "gst_notice_reply", "title": "Workspace draft"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_edit_supersedes_approved_revision_and_blocks_old_export() -> None:
    ids = base.seed()
    base.add_reviewed_record(ids)
    owner, headers = base.session("owner-draft@example.test")
    base._add_accepted_bundle(owner, headers, f"{base.BASE}/matters/{ids['matter']}", ids)
    draft = _created_draft(owner, headers, ids)
    revision = draft["revisions"][0]
    url = f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}"
    approved = owner.post(
        f"{url}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Approved initial revision for the supersession test.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    paragraph = next(
        row for row in revision["paragraphs"] if row["section_key"] == "statement_of_facts"
    )
    edited = owner.post(
        f"{url}/revisions/{revision['id']}/paragraphs/{paragraph['id']}/edit",
        json={
            "text": paragraph["text"] + " The advocate clarified the wording.",
            "note": "Clarity",
        },
        headers=headers,
    )
    assert edited.status_code == 201, edited.text
    data = edited.json()
    assert data["current_revision_number"] == 2
    assert data["status"] == "preliminary_skeleton"
    first = next(row for row in data["revisions"] if row["id"] == revision["id"])
    assert first["status"] == "invalidated"
    assert first["invalidated_reason"] == "Superseded by a later draft revision"
    new_revision = data["revisions"][-1]
    new_paragraph = next(
        row for row in new_revision["paragraphs"] if row["section_key"] == "statement_of_facts"
    )
    assert new_paragraph["text"].endswith("The advocate clarified the wording.")
    old_export = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/exports/draft",
        json={
            "draft_id": draft["id"],
            "revision_id": revision["id"],
            "format": "docx",
            "status": "approved",
        },
        headers=headers,
    )
    assert old_export.status_code == 409


def test_locked_section_cannot_be_edited_or_regenerated_until_unlocked() -> None:
    ids = base.seed()
    base.add_reviewed_record(ids)
    owner, headers = base.session("owner-draft@example.test")
    staff, staff_headers = base.session("staff-draft@example.test")
    draft = _created_draft(owner, headers, ids)
    revision = draft["revisions"][0]
    url = f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}"
    paragraph = next(
        row for row in revision["paragraphs"] if row["section_key"] == "statement_of_facts"
    )
    locked = owner.post(f"{url}/sections/statement_of_facts/lock", headers=headers)
    assert locked.status_code == 201, locked.text
    assert locked.json()["already_locked"] is False
    again = owner.post(f"{url}/sections/statement_of_facts/lock", headers=headers)
    assert again.status_code == 201 and again.json()["already_locked"] is True
    blocked = owner.post(
        f"{url}/revisions/{revision['id']}/paragraphs/{paragraph['id']}/edit",
        json={"text": "Attempt to edit a locked section."},
        headers=headers,
    )
    assert blocked.status_code == 409
    assert "locked" in blocked.text
    regenerate = owner.post(f"{url}/sections/statement_of_facts/regenerate", headers=headers)
    assert regenerate.status_code == 409
    assert staff.get(f"{url}", headers=staff_headers).json()["section_locks"][0]["section_key"] == (
        "statement_of_facts"
    )
    unlocked = owner.post(f"{url}/sections/statement_of_facts/unlock", headers=headers)
    assert unlocked.status_code == 200
    allowed = owner.post(
        f"{url}/revisions/{revision['id']}/paragraphs/{paragraph['id']}/edit",
        json={"text": paragraph["text"] + " Edited after unlock."},
        headers=headers,
    )
    assert allowed.status_code == 201, allowed.text
    compare = owner.get(
        f"{url}/compare",
        params={
            "from_revision": revision["id"],
            "to_revision": allowed.json()["edited_revision_id"],
        },
        headers=headers,
    )
    assert compare.status_code == 200, compare.text
    assert compare.json()["changed_count"] == 1
    assert compare.json()["changes"][0]["change"] == "changed"


def test_wrong_figure_and_wrong_financial_year_block_approval() -> None:
    ids = base.seed()
    base.add_reviewed_record(ids)
    with base.TestingSession() as db:
        owner_row = db.get(User, ids["owner"])
        assert owner_row is not None
        db.add(
            MatterAllegation(
                matter_id=ids["matter"],
                reference="ALG-1",
                text="Excess input tax credit of Rs 100.00 alleged.",
                provision="s. 16",
                amount=100.0,
                tax_period="FY 2024-25",
                authority="departmental_allegation",
                created_by_id=ids["owner"],
            )
        )
        db.commit()
    owner, headers = base.session("owner-draft@example.test")
    base._add_accepted_bundle(owner, headers, f"{base.BASE}/matters/{ids['matter']}", ids)
    draft = _created_draft(owner, headers, ids)
    revision = draft["revisions"][0]
    url = f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}"
    paragraph = next(
        row for row in revision["paragraphs"] if row["section_key"] == "statement_of_facts"
    )
    edited = owner.post(
        f"{url}/revisions/{revision['id']}/paragraphs/{paragraph['id']}/edit",
        json={
            "text": ("The invoice is on record. The alleged demand is Rs 999.00 for FY 2025-26.")
        },
        headers=headers,
    )
    assert edited.status_code == 201, edited.text
    new_revision = edited.json()["revisions"][-1]
    approval = owner.post(
        f"{url}/revisions/{new_revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Wrong figure and period must block approval.",
            "expected_content_sha256": new_revision["content_sha256"],
        },
        headers=headers,
    )
    assert approval.status_code == 409, approval.text
    assert "figure_not_in_reconciliation" in approval.text
    assert "financial_year_inconsistency" in approval.text


def test_consistency_detects_chronology_and_wrong_prayer_relief() -> None:
    ids = base.seed()
    owner, _headers = base.session("owner-draft@example.test")
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        draft = DraftDocument(
            matter_id=ids["matter"],
            draft_type="gst_first_appeal",
            template_label="GST first appeal",
            title="Consistency check",
            created_by_id=ids["owner"],
        )
        db.add(draft)
        db.flush()
        revision = DraftRevision(
            draft_id=draft.id,
            matter_id=ids["matter"],
            revision_number=1,
            template_key="gst_first_appeal",
            content_sha256="c" * 64,
            created_by_id=ids["owner"],
        )
        db.add(revision)
        db.flush()
        for position, (section, text) in enumerate(
            (
                ("statement_of_facts", "The order is dated 2024-05-10."),
                ("statement_of_facts", "The notice is dated 2024-04-01."),
                ("prayer", "The applicant prays that the order be rectified."),
            )
        ):
            db.add(
                DraftParagraph(
                    revision_id=revision.id,
                    matter_id=ids["matter"],
                    position=position,
                    section_key=section,
                    section_title=section,
                    heading=section,
                    text=text,
                )
            )
        db.commit()
        assert matter is not None
        result = check_draft_consistency(db, matter, revision)
    assert result["approval_blocked"] is True
    assert "chronology_out_of_order" in result["approval_blockers"]
    assert "prayer_relief_mismatch" in result["approval_blockers"]
    del owner


def test_citation_exists_but_quote_does_not_support_proposition_is_withheld() -> None:
    passage = VerifiedPassage(
        passage_id="passage-1",
        citation="CGST Act, 2017, s. 16",
        exact_text="A registered person may claim input tax credit subject to conditions.",
        version_sha256="a" * 64,
        version_status="current",
        jurisdiction="India",
        kind="section",
        professional_reviewed=True,
    )
    result = verify_authorities(
        [
            AuthorityReference(
                authority_id="claim-1",
                citation="CGST Act, 2017, s. 16",
                passage_id="passage-1",
                version_sha256="a" * 64,
                quoted_text="The Act always allows an unconditional refund in every case.",
                claim_text="An unconditional refund is always available.",
            )
        ],
        passages=[passage],
    )
    claim = result.claims[0]
    assert claim.status == "withheld"
    assert "quote_not_in_passage" in {issue.code for issue in claim.issues}


def test_new_contradictory_document_evidence_invalidates_approved_draft() -> None:
    ids = base.seed()
    record = base.add_reviewed_record(ids)
    owner, headers = base.session("owner-draft@example.test")
    base._add_accepted_bundle(owner, headers, f"{base.BASE}/matters/{ids['matter']}", ids)
    draft = _created_draft(owner, headers, ids)
    revision = draft["revisions"][0]
    url = f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}"
    approved = owner.post(
        f"{url}/revisions/{revision['id']}/review",
        json={
            "decision": "advocate_approved",
            "note": "Approved before contradictory document evidence arrived.",
            "expected_content_sha256": revision["content_sha256"],
        },
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    with base.TestingSession() as db:
        db.add(
            FindingEvidence(
                finding_id=record["fact"],
                document_id=ids["document"],
                document_version_id=ids["version"],
                page_number=2,
                relevance="contradicts",
                note="New document contradicts the approved fact.",
                added_by_id=ids["owner"],
            )
        )
        db.flush()
        invalidate_approvals(
            db,
            ids["matter"],
            "New contradictory document evidence arrived",
            ids["owner"],
            broad=True,
        )
        db.commit()
    refreshed = owner.get(url, headers=headers)
    assert refreshed.status_code == 200
    stored = next(row for row in refreshed.json()["revisions"] if row["id"] == revision["id"])
    assert stored["status"] == "invalidated"
    assert stored["invalidated_reason"]
    export = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/exports/draft",
        json={
            "draft_id": draft["id"],
            "revision_id": revision["id"],
            "format": "docx",
            "status": "approved",
        },
        headers=headers,
    )
    assert export.status_code == 409


def test_financial_reference_formats_and_non_amount_exclusions() -> None:
    from blackcoat.draft_consistency import extract_financial_references

    text = (
        "The alleged tax is ₹5,64,000 and Rs. 5,64,000 and INR 564000 and 5,64,000/-. "
        "The demand of 50000 is disputed. Invoice INV-564000 dated 12/03/2024 under "
        "section 16 and rule 96B mentions 2 invoices on page 1200."
    )
    amounts = {f"{row.amount:.2f}" for row in extract_financial_references(text)}
    assert "564000.00" in amounts
    assert "50000.00" in amounts
    assert "16.00" not in amounts
    assert "2.00" not in amounts
    assert "1200.00" not in amounts
    clean = (
        "Section 16 and Rule 96B apply. Invoice 123456 dated 12.03.2024. "
        "There are 3 invoices on page 1200 for FY 2024-25."
    )
    assert extract_financial_references(clean) == []


def test_pointwise_paragraph_review_binds_exact_state_and_goes_stale() -> None:
    ids = base.seed()
    base.add_reviewed_record(ids)
    owner, headers = base.session("owner-draft@example.test")
    staff, staff_headers = base.session("staff-draft@example.test")
    base._add_accepted_bundle(owner, headers, f"{base.BASE}/matters/{ids['matter']}", ids)
    draft = _created_draft(owner, headers, ids)
    revision = draft["revisions"][0]
    paragraph = next(
        row for row in revision["paragraphs"] if row["section_key"] == "statement_of_facts"
    )
    url = (
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}"
        f"/revisions/{revision['id']}/paragraphs/{paragraph['id']}/reviews"
    )
    forbidden = staff.post(
        url,
        json={
            "decision": "approved",
            "note": "Staff cannot approve a paragraph.",
            "expected_paragraph_state_sha256": paragraph["state_sha256"],
        },
        headers=staff_headers,
    )
    assert forbidden.status_code in {403}
    wrong_state = owner.post(
        url,
        json={
            "decision": "changes_requested",
            "note": "Stale state must be refused.",
            "expected_paragraph_state_sha256": "0" * 64,
        },
        headers=headers,
    )
    assert wrong_state.status_code == 409
    recorded = owner.post(
        url,
        json={
            "decision": "changes_requested",
            "note": "Add the invoice date before approval.",
            "expected_paragraph_state_sha256": paragraph["state_sha256"],
        },
        headers=headers,
    )
    assert recorded.status_code == 201, recorded.text
    fetched = owner.get(
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}",
        headers=headers,
    )
    stored = next(row for row in fetched.json()["revisions"] if row["id"] == revision["id"])
    assert stored["paragraph_reviews"][0]["decision"] == "changes_requested"
    assert stored["paragraph_reviews"][0]["stale"] is False
    edited = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}"
        f"/revisions/{revision['id']}/paragraphs/{paragraph['id']}/edit",
        json={"text": paragraph["text"] + " Edited."},
        headers=headers,
    )
    assert edited.status_code == 201, edited.text
    fetched_after = owner.get(
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{draft['id']}",
        headers=headers,
    )
    old_revision = next(
        row for row in fetched_after.json()["revisions"] if row["id"] == revision["id"]
    )
    assert old_revision["paragraph_reviews"][0]["stale"] is True
    assert "newer_revision_exists" in old_revision["paragraph_reviews"][0]["stale_reasons"]
