"""Matter lifecycle: stages, prerequisites, returns, exceptions and bound approvals."""

from collections.abc import Generator

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.main import app
from blackcoat.methodology import load_methodology
from blackcoat.models import (
    AuditEvent,
    Base,
    Matter,
    MatterChecklistItem,
    MatterMembership,
    MatterWorkflowApproval,
    User,
)
from blackcoat.permissions import MatterAction, role_allows
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(environment="test")
SECRET = "workflow-test-password"  # noqa: S105 - synthetic test fixture only
BASE = "/api/v1/matters"


def override_db() -> Generator[Session, None, None]:
    with TestingSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


def seed() -> str:
    with TestingSession() as db:
        people = {
            role: User(
                email=f"{role}@example.test",
                display_name=role.title(),
                password_hash=hash_password(SECRET),
                role="staff",
            )
            for role in ("owner", "contributor", "reviewer", "viewer", "outsider")
        }
        matter = Matter(reference="WF-1", title="Workflow matter", jurisdiction="UP GST")
        db.add_all([*people.values(), matter])
        db.flush()
        for role in ("owner", "contributor", "reviewer", "viewer"):
            # Ownership is administrative. Only the professional-authority flag may
            # approve legal findings, so the fixtures state it explicitly.
            db.add(
                MatterMembership(
                    matter_id=matter.id,
                    user_id=people[role].id,
                    matter_role=role,
                    professional_authority=role in {"owner", "reviewer"},
                )
            )
        db.commit()
        return matter.id


def session(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login", json={"email": f"{email}@example.test", "password": SECRET}
    )
    assert response.status_code == 200
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    assert csrf is not None
    return client, {"X-CSRF-Token": csrf}


def mark_done(matter_id: str, *item_ids: str) -> None:
    with TestingSession() as db:
        owner = db.scalar(select(User).where(User.email == "owner@example.test"))
        assert owner is not None
        for item_id in item_ids:
            row = db.scalar(
                select(MatterChecklistItem).where(
                    MatterChecklistItem.matter_id == matter_id,
                    MatterChecklistItem.item_id == item_id,
                )
            )
            if row is None:
                db.add(
                    MatterChecklistItem(
                        matter_id=matter_id,
                        item_id=item_id,
                        stage="notice_received",
                        status="done",
                        evidence="Seeded evidence",
                        updated_by_id=owner.id,
                        version=1,
                    )
                )
            else:
                row.status = "done"
                row.version += 1
        db.commit()


def set_stage(matter_id: str, stage: str) -> None:
    with TestingSession() as db:
        matter = db.get(Matter, matter_id)
        assert matter is not None
        matter.stage = stage
        db.commit()


# Every step in the baseline. Deriving it keeps the test aligned with the method.
ALL_STEPS = tuple(step.id for step in load_methodology().investigation_sequence)


def test_new_matter_starts_at_notice_received_with_the_full_checklist() -> None:
    matter_id = seed()
    owner, headers = session("owner")
    response = owner.get(f"{BASE}/{matter_id}/workflow", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["stage"] == "notice_received"
    assert body["stage_index"] == 0
    assert len(body["checklist"]) == 20
    assert all(item["status"] == "open" for item in body["checklist"])
    assert body["approvals"] == []
    assert any(option["stage"] == "staff_assigned" for option in body["transitions"])


def test_advance_blocks_on_prerequisites_and_passes_once_they_are_done() -> None:
    matter_id = seed()
    set_stage(matter_id, "staff_assigned")
    owner, headers = session("owner")
    blocked = owner.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "document_collection"},
        headers=headers,
    )
    assert blocked.status_code == 409
    assert "identify_proceedings" in blocked.json()["detail"]

    mark_done(matter_id, "identify_proceedings")
    moved = owner.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "document_collection"},
        headers=headers,
    )
    assert moved.status_code == 201
    assert moved.json()["stage"] == "document_collection"
    assert moved.json()["history"][0]["kind"] == "advance"


def test_invalid_transitions_are_rejected() -> None:
    matter_id = seed()
    owner, headers = session("owner")
    endpoint = f"{BASE}/{matter_id}/workflow/transition"
    assert (
        owner.post(endpoint, json={"to_stage": "no_such_stage"}, headers=headers).status_code == 422
    )
    assert (
        owner.post(endpoint, json={"to_stage": "notice_received"}, headers=headers).status_code
        == 409
    )
    skipped = owner.post(endpoint, json={"to_stage": "advocate_discussion"}, headers=headers)
    assert skipped.status_code == 422
    assert "reason" in skipped.json()["detail"]
    short = owner.post(
        endpoint,
        json={"to_stage": "advocate_discussion", "reason": "urgent"},
        headers=headers,
    )
    assert short.status_code == 422


def test_return_to_an_earlier_stage_needs_a_reason_and_is_audited() -> None:
    matter_id = seed()
    set_stage(matter_id, "independent_review")
    owner, headers = session("owner")
    endpoint = f"{BASE}/{matter_id}/workflow/transition"
    assert (
        owner.post(endpoint, json={"to_stage": "document_collection"}, headers=headers).status_code
        == 422
    )
    returned = owner.post(
        endpoint,
        json={
            "to_stage": "document_collection",
            "reason": "New bank statement changes the reconciliation.",
        },
        headers=headers,
    )
    assert returned.status_code == 201
    assert returned.json()["stage"] == "document_collection"
    assert returned.json()["history"][-1]["kind"] == "return"
    with TestingSession() as db:
        events = db.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "matter.stage_changed")
        ).all()
    assert len(events) == 1


def test_owner_can_record_a_reasoned_exception_to_skip_stages() -> None:
    matter_id = seed()
    owner, headers = session("owner")
    response = owner.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={
            "to_stage": "strategy_approval",
            "reason": "Urgent interim relief; facts already documented by the client.",
        },
        headers=headers,
    )
    assert response.status_code == 201
    body = response.json()
    assert body["stage"] == "strategy_approval"
    assert body["history"][-1]["kind"] == "exception"
    assert body["history"][-1]["reason"].startswith("Urgent interim relief")


def test_staff_cannot_move_a_matter_past_preparation_but_can_return() -> None:
    matter_id = seed()
    set_stage(matter_id, "staff_assigned")
    contributor, headers = session("contributor")
    mark_done(
        matter_id,
        "identify_proceedings",
        "verify_authenticity",
        "departmental_allegations",
        "document_collection",
        "client_interview",
    )
    assert (
        contributor.post(
            f"{BASE}/{matter_id}/workflow/transition",
            json={"to_stage": "document_collection"},
            headers=headers,
        ).status_code
        == 201
    )
    assert (
        contributor.post(
            f"{BASE}/{matter_id}/workflow/transition",
            json={"to_stage": "client_interview"},
            headers=headers,
        ).status_code
        == 201
    )
    blocked = contributor.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "preliminary_facts_and_grounds"},
        headers=headers,
    )
    assert blocked.status_code == 201  # preliminary facts are still preparation

    beyond = contributor.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "ai_investigation"},
        headers=headers,
    )
    assert beyond.status_code == 403  # staff cannot leave the preparation stages

    set_stage(matter_id, "advocate_discussion")
    past_preparation = contributor.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "strategy_approval"},
        headers=headers,
    )
    assert past_preparation.status_code == 403

    back = contributor.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "document_collection", "reason": "A new invoice arrived."},
        headers=headers,
    )
    assert back.status_code == 201


def test_viewer_and_outsider_cannot_change_stage_checklist_or_approve() -> None:
    matter_id = seed()
    viewer, viewer_headers = session("viewer")
    outsider, outsider_headers = session("outsider")
    assert viewer.get(f"{BASE}/{matter_id}/workflow").status_code == 200
    assert (
        viewer.post(
            f"{BASE}/{matter_id}/workflow/transition",
            json={"to_stage": "staff_assigned"},
            headers=viewer_headers,
        ).status_code
        == 403
    )
    assert (
        viewer.put(
            f"{BASE}/{matter_id}/workflow/checklist/identify_proceedings",
            json={"status": "done", "evidence": "Notice on file."},
            headers=viewer_headers,
        ).status_code
        == 403
    )
    assert (
        viewer.post(
            f"{BASE}/{matter_id}/workflow/approvals",
            json={"decision": "approved"},
            headers=viewer_headers,
        ).status_code
        == 403
    )
    assert outsider.get(f"{BASE}/{matter_id}/workflow").status_code == 404
    assert (
        outsider.post(
            f"{BASE}/{matter_id}/workflow/transition",
            json={"to_stage": "staff_assigned"},
            headers=outsider_headers,
        ).status_code
        == 404
    )
    assert (
        outsider.put(
            f"{BASE}/{matter_id}/workflow/checklist/identify_proceedings",
            json={"status": "done"},
            headers=outsider_headers,
        ).status_code
        == 404
    )


def test_checklist_update_needs_csrf_and_rejects_a_stale_version() -> None:
    matter_id = seed()
    owner, headers = session("owner")
    endpoint = f"{BASE}/{matter_id}/workflow/checklist/departmental_allegations"
    assert owner.put(endpoint, json={"status": "in_progress"}, headers={}).status_code == 403
    first = owner.put(
        endpoint,
        json={"status": "in_progress", "evidence": "Notice para 4.", "expected_version": 0},
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["version"] == 1

    stale = owner.put(
        endpoint,
        json={"status": "done", "expected_version": 0},
        headers=headers,
    )
    assert stale.status_code == 409
    assert (
        owner.put(
            endpoint,
            json={"status": "no_such_status"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        owner.put(
            f"{BASE}/{matter_id}/workflow/checklist/no_such_item",
            json={"status": "done"},
            headers=headers,
        ).status_code
        == 404
    )


def test_only_a_reviewer_can_mark_an_item_not_applicable_or_comment() -> None:
    matter_id = seed()
    contributor, contributor_headers = session("contributor")
    reviewer, reviewer_headers = session("reviewer")
    endpoint = f"{BASE}/{matter_id}/workflow/checklist/precedent_research"
    assert (
        contributor.put(
            endpoint, json={"status": "not_applicable"}, headers=contributor_headers
        ).status_code
        == 403
    )
    assert (
        contributor.put(
            endpoint, json={"reviewer_comment": "Check this."}, headers=contributor_headers
        ).status_code
        == 403
    )
    assert (
        reviewer.put(
            endpoint,
            json={"status": "not_applicable", "reviewer_comment": "No judicial issue yet."},
            headers=reviewer_headers,
        ).status_code
        == 200
    )


def test_approval_is_bound_to_the_checklist_and_goes_stale_on_change() -> None:
    matter_id = seed()
    set_stage(matter_id, "strategy_approval")
    mark_done(matter_id, *ALL_STEPS)
    reviewer, reviewer_headers = session("reviewer")
    owner, owner_headers = session("owner")

    approved = reviewer.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved", "note": "Findings accepted."},
        headers=reviewer_headers,
    )
    assert approved.status_code == 201
    assert approved.json()["stale"] is False

    before = owner.get(f"{BASE}/{matter_id}/workflow", headers=owner_headers).json()
    drafting = next(o for o in before["transitions"] if o["stage"] == "professional_drafting")
    assert drafting["allowed"] is True

    move = owner.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "professional_drafting"},
        headers=owner_headers,
    )
    assert move.status_code == 201

    changed = owner.put(
        f"{BASE}/{matter_id}/workflow/checklist/reconstruct_facts",
        json={"evidence": "A second ledger changed the reconstructed facts."},
        headers=owner_headers,
    )
    assert changed.status_code == 200

    workflow = owner.get(f"{BASE}/{matter_id}/workflow", headers=owner_headers).json()
    assert workflow["approvals"][-1]["stale"] is True

    set_stage(matter_id, "strategy_approval")
    blocked = owner.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "professional_drafting"},
        headers=owner_headers,
    )
    assert blocked.status_code == 409
    assert "approval:strategy_approval" in blocked.json()["detail"]


def test_an_approval_is_refused_while_the_investigation_is_incomplete() -> None:
    matter_id = seed()
    set_stage(matter_id, "strategy_approval")
    reviewer, reviewer_headers = session("reviewer")
    response = reviewer.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved"},
        headers=reviewer_headers,
    )
    assert response.status_code == 409
    assert "incomplete" in response.json()["detail"]
    assert "identify_proceedings" in response.json()["detail"]


def test_an_approval_is_stale_when_the_methodology_version_changes() -> None:
    matter_id = seed()
    set_stage(matter_id, "strategy_approval")
    mark_done(matter_id, *ALL_STEPS)
    reviewer, reviewer_headers = session("reviewer")
    approved = reviewer.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved"},
        headers=reviewer_headers,
    )
    assert approved.status_code == 201
    assert approved.json()["methodology_version"] == "1.0"
    with TestingSession() as db:
        row = db.scalars(select(MatterWorkflowApproval)).one()
        row.methodology_version = "0.9"
        db.commit()
    workflow = reviewer.get(f"{BASE}/{matter_id}/workflow", headers=reviewer_headers).json()
    assert workflow["approvals"][-1]["stale"] is True


def test_a_reviewer_cannot_approve_their_own_checklist_work() -> None:
    matter_id = seed()
    set_stage(matter_id, "strategy_approval")
    mark_done(matter_id, *ALL_STEPS)
    reviewer, reviewer_headers = session("reviewer")
    assert (
        reviewer.put(
            f"{BASE}/{matter_id}/workflow/checklist/limitation",
            json={"status": "done", "evidence": "Checked against the notice date."},
            headers=reviewer_headers,
        ).status_code
        == 200
    )
    refused = reviewer.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved"},
        headers=reviewer_headers,
    )
    assert refused.status_code == 403

    other, other_headers = session("owner")
    accepted = other.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved"},
        headers=other_headers,
    )
    assert accepted.status_code == 201


def test_an_exception_cannot_bypass_an_advocate_approval() -> None:
    matter_id = seed()
    set_stage(matter_id, "strategy_approval")
    mark_done(matter_id, *ALL_STEPS)
    owner, headers = session("owner")
    response = owner.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={
            "to_stage": "professional_drafting",
            "reason": "The client is pressing for a draft today.",
        },
        headers=headers,
    )
    assert response.status_code == 409
    assert "approval:strategy_approval" in response.json()["detail"]


def test_stage_titles_and_step_stages_come_from_the_baseline() -> None:
    matter_id = seed()
    owner, headers = session("owner")
    body = owner.get(f"{BASE}/{matter_id}/workflow", headers=headers).json()
    assert body["stage_title"] == "Notice received"
    first = body["checklist"][0]
    assert first["item_id"] == "identify_proceedings"
    assert first["stage"] == "notice_received"
    titles = {option["stage"]: option["title"] for option in body["transitions"]}
    assert titles["authorized_filing_or_export"] == "Authorised filing or export"


def test_only_one_stage_change_succeeds_from_the_same_view() -> None:
    matter_id = seed()
    set_stage(matter_id, "staff_assigned")
    first, first_headers = session("owner")
    second, second_headers = session("reviewer")
    assert first.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "document_collection"},
        headers=first_headers,
    ).status_code in (201, 409)
    mark_done(matter_id, "identify_proceedings")
    # A stale second view cannot repeat the move; the stage has already changed.
    set_stage(matter_id, "document_collection")
    repeated = second.post(
        f"{BASE}/{matter_id}/workflow/transition",
        json={"to_stage": "document_collection"},
        headers=second_headers,
    )
    assert repeated.status_code == 409
    assert "already at this stage" in repeated.json()["detail"]


def test_matter_ownership_alone_does_not_approve_legal_findings() -> None:
    matter_id = seed()
    set_stage(matter_id, "strategy_approval")
    mark_done(matter_id, *ALL_STEPS)
    owner, headers = session("owner")

    with TestingSession() as db:
        membership = db.scalar(
            select(MatterMembership).where(
                MatterMembership.matter_id == matter_id,
                MatterMembership.matter_role == "owner",
            )
        )
        assert membership is not None
        membership.professional_authority = False
        db.commit()

    refused = owner.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved", "note": "The owner signs off."},
        headers=headers,
    )
    assert refused.status_code == 403
    assert "Professional authority" in refused.json()["detail"]

    reviewer, reviewer_headers = session("reviewer")
    accepted = reviewer.post(
        f"{BASE}/{matter_id}/workflow/approvals",
        json={"decision": "approved", "note": "Reviewed as the authorised advocate."},
        headers=reviewer_headers,
    )
    assert accepted.status_code == 201

    me = owner.get(f"{BASE}/{matter_id}", headers=headers).json()
    assert me["matter_role"] == "owner"
    assert me["professional_authority"] is False


def test_workflow_permission_matrix_is_deny_by_default() -> None:
    assert role_allows("owner", MatterAction.WORKFLOW_APPROVE)
    assert role_allows("reviewer", MatterAction.WORKFLOW_APPROVE)
    assert not role_allows("contributor", MatterAction.WORKFLOW_APPROVE)
    assert not role_allows("contributor", MatterAction.CHECKLIST_REVIEW)
    assert role_allows("contributor", MatterAction.CHECKLIST_WRITE)
    assert not role_allows("viewer", MatterAction.MATTER_STAGE_CHANGE)
    assert not role_allows("unknown-role", MatterAction.MATTER_STAGE_CHANGE)
