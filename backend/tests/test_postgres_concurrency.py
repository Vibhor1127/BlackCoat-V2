"""Real PostgreSQL concurrency checks for approvals and material changes.

These tests run only when BLACKCOAT_POSTGRES_URL points to a throwaway
PostgreSQL database. They prove that simultaneous writes cannot leave an
outdated approval active after evidence, a finding, an argument or a checklist
changes.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from blackcoat.citations import citation_key
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.methodology import load_methodology
from blackcoat.models import (
    Base,
    Document,
    DocumentVersion,
    FindingEvidence,
    FindingReview,
    InvestigationFinding,
    LegalPassage,
    LegalSource,
    LegalSourceVersion,
    Matter,
    MatterAllegation,
    MatterChecklistItem,
    MatterMembership,
    MatterWorkflowApproval,
    User,
)
from blackcoat.security import hash_password
from blackcoat.workflow import invalidate_approvals
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

POSTGRES_URL = os.environ.get("BLACKCOAT_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not POSTGRES_URL, reason="BLACKCOAT_POSTGRES_URL is not set")
SETTINGS = Settings(environment="test")
SECRET = "concurrency-test-password"  # noqa: S105 - synthetic test fixture only
BASE = "/api/v1/matters"
SCHEMA = "blackcoat_concurrency_tests"


if POSTGRES_URL and "test" not in (make_url(POSTGRES_URL).database or "").lower():
    raise RuntimeError(
        "BLACKCOAT_POSTGRES_URL must name a test database; refusing to use "
        "a development or professional database"
    )

engine = (
    create_engine(
        POSTGRES_URL,
        pool_size=14,
        max_overflow=6,
        connect_args={"options": f"-csearch_path={SCHEMA}"},
    )
    if POSTGRES_URL
    else None
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False) if engine else None


@pytest.fixture(scope="session", autouse=True)
def isolated_schema() -> Generator[None, None, None]:
    """Keep concurrency tables out of public so migration checks stay repeatable."""
    assert POSTGRES_URL is not None
    admin = create_engine(POSTGRES_URL)
    with admin.begin() as connection:
        connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        connection.execute(text(f"CREATE SCHEMA {SCHEMA}"))
    try:
        yield
    finally:
        with admin.begin() as connection:
            connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        admin.dispose()


def override_db() -> Generator[Session, None, None]:
    assert TestingSession is not None
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    assert engine is not None
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> dict[str, str]:
    assert TestingSession is not None
    with TestingSession() as db:
        owner = User(
            email="owner-conc@example.test",
            display_name="Owner",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        reviewer = User(
            email="reviewer-conc@example.test",
            display_name="Reviewer",
            password_hash=hash_password(SECRET),
            role="staff",
        )
        matter = Matter(reference="CONC-1", title="Concurrency matter", jurisdiction="UP GST")
        db.add_all([owner, reviewer, matter])
        db.flush()
        for user, role in ((owner, "owner"), (reviewer, "reviewer")):
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=user.id,
                    matter_role=role,
                    professional_authority=True,
                )
            )
        document = Document(matter_id=matter.id, title="Notice", created_by_id=owner.id)
        db.add(document)
        db.flush()
        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            original_filename="notice.pdf",
            media_type="application/pdf",
            size_bytes=1024,
            sha256="1" * 64,
            storage_key="synthetic/concurrency/1",
            processing_state="available",
            uploaded_by_id=owner.id,
        )
        db.add(version)
        db.flush()
        allegation = MatterAllegation(
            matter_id=matter.id,
            reference="Para 1",
            text="Input tax credit is denied for the period under scrutiny.",
            provision="CGST Act, 2017, s. 16",
            authority="departmental_allegation",
            created_by_id=owner.id,
        )
        db.add(allegation)
        db.flush()
        candidate = InvestigationFinding(
            matter_id=matter.id,
            allegation_id=allegation.id,
            kind="candidate_fact",
            text="The supplier reported the invoice and payment was made by bank.",
            authority="candidate_fact",
            created_by_id=owner.id,
        )
        ground = InvestigationFinding(
            matter_id=matter.id,
            allegation_id=allegation.id,
            kind="potential_ground",
            text="The denial was made without checking the supplier return.",
            authority="staff_preliminary_conclusion",
            created_by_id=owner.id,
        )
        db.add_all([candidate, ground])
        source = LegalSource(
            source_key="in:parliament:cgst-act:2017",
            source_type="statute",
            title="The Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Parliament of India",
            jurisdiction="India (Central)",
            citation="CGST Act, 2017",
            citation_key=citation_key("CGST Act, 2017"),
            canonical_url="https://www.indiacode.nic.in/",
            reuse_allowed=True,
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
        sversion = LegalSourceVersion(
            source_id=source.id,
            version_label="synthetic test version",
            sha256="a" * 64,
            retrieved_at=datetime(2026, 12, 12, tzinfo=UTC),
            effective_from=datetime(2017, 7, 1, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(sversion)
        db.flush()
        passage = LegalPassage(
            source_version_id=sversion.id,
            page_number=10,
            paragraph_number=1,
            anchor="section:9",
            citation="CGST Act, 2017, s. 9",
            text="There shall be levied a tax called the central tax.",
            char_count=51,
            text_sha256="b" * 64,
            source_verified=True,
            source_authenticated=True,
            kind="section",
            section_number="9",
        )
        db.add(passage)
        for step in load_methodology().investigation_sequence:
            db.add(
                MatterChecklistItem(
                    matter_id=matter.id,
                    item_id=step.id,
                    stage=step.stage,
                    status="done",
                    evidence="Completed before concurrency check.",
                    updated_by_id=owner.id,
                    version=1,
                )
            )
        db.commit()
        return {
            "matter": matter.id,
            "owner": owner.id,
            "reviewer": reviewer.id,
            "document": document.id,
            "version": version.id,
            "candidate": candidate.id,
            "ground": ground.id,
            "passage": passage.id,
        }


def login(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": email, "password": SECRET})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def run_together(*calls):  # type: ignore[no-untyped-def]
    barrier = threading.Barrier(len(calls))
    results: list[object] = [None] * len(calls)

    def worker(index: int, call) -> None:  # type: ignore[no-untyped-def]
        barrier.wait()
        results[index] = call()

    threads = [
        threading.Thread(target=worker, args=(index, call)) for index, call in enumerate(calls)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


def test_concurrent_finding_review_allows_only_one_state_bound_decision() -> None:
    ids = seed()
    owner, headers = login("owner-conc@example.test")
    reviewer, rheaders = login("reviewer-conc@example.test")
    endpoint = f"{BASE}/{ids['matter']}/investigation/findings/{ids['candidate']}/reviews"
    body = {"decision": "reject", "note": "Rejected after reading the record."}
    first, second = run_together(
        lambda: owner.post(endpoint, json=body, headers=headers),
        lambda: reviewer.post(endpoint, json=body, headers=rheaders),
    )
    statuses = sorted([first.status_code, second.status_code])  # type: ignore[union-attr]
    assert statuses == [201, 409], statuses


def test_concurrent_evidence_change_and_finding_review_leave_no_stale_review_active() -> None:
    ids = seed()
    owner, headers = login("owner-conc@example.test")
    reviewer, rheaders = login("reviewer-conc@example.test")
    evidence = f"{BASE}/{ids['matter']}/investigation/findings/{ids['candidate']}/evidence"
    review = f"{BASE}/{ids['matter']}/investigation/findings/{ids['candidate']}/reviews"
    added, reviewed = run_together(
        lambda: owner.post(
            evidence,
            json={"document_id": ids["document"], "document_version_id": ids["version"]},
            headers=headers,
        ),
        lambda: reviewer.post(
            review,
            json={"decision": "reject", "note": "Rejected before the late evidence."},
            headers=rheaders,
        ),
    )
    assert added.status_code == 201, added.text  # type: ignore[union-attr]

    # Evidence change may refuse the review, or accept and then invalidate it.
    assert reviewed.status_code in {201, 409}, reviewed.text  # type: ignore[union-attr]
    listed = owner.get(f"{BASE}/{ids['matter']}/investigation/findings", headers=headers).json()
    row = next(item for item in listed if item["id"] == ids["candidate"])
    with TestingSession() as db:
        evidence_row = db.scalars(
            select(FindingEvidence).where(FindingEvidence.finding_id == ids["candidate"])
        ).one()
        review_times = {
            review.id: (review.created_at, review.decision)
            for review in db.scalars(
                select(FindingReview).where(FindingReview.finding_id == ids["candidate"])
            ).all()
        }
    for view in row["reviews"]:
        created_at, decision = review_times[view["id"]]
        if created_at < evidence_row.created_at:
            # A review recorded before the evidence arrived must now be stale.
            assert view["stale"] is True, decision
        if not view["stale"]:
            assert created_at >= evidence_row.created_at, decision


def test_concurrent_workflow_approval_and_checklist_change_never_leave_active_stale() -> None:
    assert TestingSession is not None
    ids = seed()
    owner, headers = login("owner-conc@example.test")
    reviewer, rheaders = login("reviewer-conc@example.test")
    approval = f"{BASE}/{ids['matter']}/workflow/approvals"
    checklist = f"{BASE}/{ids['matter']}/workflow/checklist/reconstruct_facts"
    approved, changed = run_together(
        lambda: reviewer.post(
            approval,
            json={"decision": "approved", "note": "Approved on the checklist."},
            headers=rheaders,
        ),
        lambda: owner.put(
            checklist,
            json={"evidence": "A new ledger changed the reconstructed facts."},
            headers=headers,
        ),
    )
    assert changed.status_code == 200, changed.text  # type: ignore[union-attr]
    assert approved.status_code in {201, 409}, approved.text  # type: ignore[union-attr]

    with TestingSession() as db:
        live = db.scalars(
            select(MatterWorkflowApproval).where(
                MatterWorkflowApproval.matter_id == ids["matter"],
                MatterWorkflowApproval.invalidated_at.is_(None),
            )
        ).all()
        current = db.scalars(
            select(MatterChecklistItem).where(
                MatterChecklistItem.matter_id == ids["matter"],
                MatterChecklistItem.item_id == "reconstruct_facts",
            )
        ).one()
    for row in live:
        # An active approval must have been created after the checklist change.
        assert row.created_at >= current.updated_at, (
            "an approval created before the checklist change stayed active"
        )


def test_concurrent_argument_approval_and_adverse_link_leave_no_outdated_approval() -> None:
    assert TestingSession is not None
    ids = seed()
    owner, headers = login("owner-conc@example.test")
    base = f"{BASE}/{ids['matter']}/investigation"
    argument = owner.post(
        f"{base}/arguments",
        json={
            "ground_finding_id": ids["ground"],
            "text": "The denial ignores the supplier return on record.",
            "basis": "The return was filed before the notice.",
        },
        headers=headers,
    )
    assert argument.status_code == 201, argument.text
    argument_id = argument.json()["id"]
    link = owner.post(
        f"{base}/authorities",
        json={
            "subject_type": "argument",
            "subject_id": argument_id,
            "passage_id": ids["passage"],
            "link_role": "supports",
        },
        headers=headers,
    )
    assert link.status_code == 201, link.text
    owner.post(
        f"{base}/authorities/{link.json()['id']}/assessments",
        json={
            "role": "supporting",
            "binding_state": "persuasive",
            "similar_facts": "Both matters concern a denial made without checking the return.",
            "passage_supports": True,
        },
        headers=headers,
    )
    review = {
        "status": "advocate_approved",
        "note": "Approved after reading the passage and assessment.",
        "adverse_authority_status": "none_found_documented",
        "adverse_authority_note": "Searched the statute and record for adverse authority.",
    }
    approved, adverse = run_together(
        lambda: owner.post(f"{base}/arguments/{argument_id}/review", json=review, headers=headers),
        lambda: owner.post(
            f"{base}/authorities",
            json={
                "subject_type": "argument",
                "subject_id": argument_id,
                "passage_id": ids["passage"],
                "link_role": "contradicts",
                "note": "Contrary view found on the same provision.",
            },
            headers=headers,
        ),
    )
    assert adverse.status_code == 201, adverse.text  # type: ignore[union-attr]
    assert approved.status_code in {200, 409}, approved.text  # type: ignore[union-attr]

    with TestingSession() as db:
        from blackcoat.models import LegalArgument, LegalAuthorityLink

        argument_row = db.get(LegalArgument, argument_id)
        assert argument_row is not None
        adverse_row = db.scalars(
            select(LegalAuthorityLink)
            .where(
                LegalAuthorityLink.subject_id == argument_id,
                LegalAuthorityLink.link_role == "contradicts",
            )
            .order_by(LegalAuthorityLink.created_at.desc())
        ).first()
        assert adverse_row is not None
        if argument_row.status in {"verified", "advocate_approved"}:
            assert argument_row.reviewed_at is not None
            assert argument_row.reviewed_at >= adverse_row.created_at


def test_concurrent_approval_and_invalidation_never_leave_pre_change_approval_active() -> None:
    assert TestingSession is not None
    ids = seed()
    reviewer, rheaders = login("reviewer-conc@example.test")
    logout: list[int] = []

    def approve() -> object:
        response = reviewer.post(
            f"{BASE}/{ids['matter']}/workflow/approvals",
            json={"decision": "approved", "note": "Approved on the current checklist."},
            headers=rheaders,
        )
        logout.append(response.status_code)
        return response

    def withdraw() -> object:
        with TestingSession() as db:
            count = invalidate_approvals(
                db,
                ids["matter"],
                "Evidence changed while an approval was being recorded",
                ids["owner"],
                broad=True,
            )
            db.commit()
            return count, datetime.now(UTC)

    approved, withdrawn = run_together(approve, withdraw)
    assert withdrawn is not None
    _, withdrawal_finished = withdrawn
    with TestingSession() as db:
        rows = db.scalars(
            select(MatterWorkflowApproval).where(MatterWorkflowApproval.matter_id == ids["matter"])
        ).all()
        for row in rows:
            if row.invalidated_at is None:
                # Only an approval recorded after the withdrawal may stay active.
                assert row.created_at > withdrawal_finished, (
                    "an approval recorded before the withdrawal stayed active"
                )
