"""Controlled AI wording suggestions: refusal, fidelity and suggestion-only tests."""

from __future__ import annotations

import json
from collections.abc import Generator
from dataclasses import dataclass

import pytest
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.drafting_ai import (
    DraftAssistBlockedError,
    DraftAssistRejectedError,
    assist_draft_revision,
)
from blackcoat.guard import DataCategory
from blackcoat.main import app
from blackcoat.models import (
    Base,
    DraftDocument,
    DraftParagraph,
    DraftRevision,
    Matter,
    MatterMembership,
    User,
)
from blackcoat.nim import Generation
from blackcoat.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
SETTINGS = Settings(_env_file=None, environment="test")
PASSWORD = "draft-ai-test-password"  # noqa: S105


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


@dataclass
class FakeProvider:
    response_text: str
    calls: list[dict]

    def generate(self, prompt: str, **kwargs):
        self.calls.append({"prompt": prompt, **kwargs})
        return Generation(
            text=self.response_text,
            model="fake-returned",
            requested_model="fake-requested",
            returned_model="fake-returned",
            latency_ms=12.5,
            prompt_tokens=50,
            completion_tokens=20,
            data_category=kwargs.get("data_category", DataCategory.SYNTHETIC).value,
            sanitized=True,
            privacy_entities=("pan",),
        )


def _revision(
    paragraphs: list[str], blockers: str = "[]"
) -> tuple[DraftRevision, list[DraftParagraph]]:
    revision = DraftRevision(
        id="rev-1",
        draft_id="draft-1",
        matter_id="matter-1",
        revision_number=1,
        status="preliminary_skeleton",
        template_key="gst_notice_reply",
        content_sha256="e" * 64,
        source_snapshot_json="{}",
        blockers_json=blockers,
        warnings_json="[]",
        created_by_id="user-1",
    )
    rows = [
        DraftParagraph(
            id=f"p-{index}",
            revision_id=revision.id,
            matter_id="matter-1",
            position=index,
            section_key="grounds_of_appeal",
            section_title="Grounds",
            heading="Ground",
            chain_step="APPLICATION_TO_FACTS",
            text=text,
            finding_ids_json="[]",
            evidence_links_json="[]",
            authority_link_ids_json="[]",
            blocked=False,
        )
        for index, text in enumerate(paragraphs, start=1)
    ]
    return revision, rows


def test_wording_suggestion_preserves_numbers_citations_and_never_applies() -> None:
    original = "The invoice dated 12-04-2024 has value Rs. 1,00,000 under section 16."
    suggested = "The invoice dated 12-04-2024 has a value of Rs. 1,00,000 under section 16."
    provider = FakeProvider(
        json.dumps(
            {
                "paragraphs": [{"position": 1, "text": suggested}],
                "changes": ["Improved wording only."],
            }
        ),
        [],
    )
    revision, rows = _revision([original])
    result = assist_draft_revision(
        provider,
        revision=revision,
        paragraphs=rows,
        matter_id="matter-1",
        data_category=DataCategory.SYNTHETIC,
    )
    assert result["status"] == "suggestion_only_not_applied"
    assert result["validated"] is True
    assert result["paragraphs"][0]["suggested_text"] == suggested
    assert result["requested_model"] == "fake-requested"
    assert "Do not change any number" in provider.calls[0]["prompt"]
    assert provider.calls[0]["reasoning_effort"] == "none"


def test_changed_amount_or_citation_is_rejected() -> None:
    original = "The invoice dated 12-04-2024 has value Rs. 1,00,000 under section 16."
    bad = "The invoice dated 12-04-2024 has value Rs. 1,50,000 under section 17."
    provider = FakeProvider(
        json.dumps(
            {
                "paragraphs": [{"position": 1, "text": bad}],
                "changes": ["Changed figures."],
            }
        ),
        [],
    )
    revision, rows = _revision([original])
    with pytest.raises(DraftAssistRejectedError, match="numbers"):
        assist_draft_revision(
            provider,
            revision=revision,
            paragraphs=rows,
            matter_id="matter-1",
            data_category=DataCategory.PUBLIC_LEGAL,
        )


def test_confidential_or_blocked_draft_refuses_before_provider_call() -> None:
    provider = FakeProvider("{}", [])
    revision, rows = _revision(["A fact with Rs. 100."])
    with pytest.raises(DraftAssistBlockedError, match="confidential or restricted"):
        assist_draft_revision(
            provider,
            revision=revision,
            paragraphs=rows,
            matter_id="matter-1",
            data_category=DataCategory.CONFIDENTIAL_CLIENT,
        )
    blocked_revision, blocked_rows = _revision(["A fact."], blockers='["Missing evidence"]')
    with pytest.raises(DraftAssistBlockedError, match="blockers"):
        assist_draft_revision(
            provider,
            revision=blocked_revision,
            paragraphs=blocked_rows,
            matter_id="matter-1",
            data_category=DataCategory.SYNTHETIC,
        )
    assert provider.calls == []


def _seed_confidential_matter() -> str:
    with TestingSession() as db:
        user = User(
            email="ai-staff@example.test",
            display_name="AI staff",
            password_hash=hash_password(PASSWORD),
            role="staff",
        )
        matter = Matter(reference="AI-1", title="Confidential matter", jurisdiction="India")
        db.add_all([user, matter])
        db.flush()
        db.add(
            MatterMembership(
                matter_id=matter.id,
                user_id=user.id,
                matter_role="contributor",
                professional_authority=False,
            )
        )
        draft = DraftDocument(
            id="draft-api-1",
            matter_id=matter.id,
            draft_type="gst_notice_reply",
            template_label="GST notice reply",
            title="Draft",
            status="preliminary_skeleton",
            current_revision_number=1,
            created_by_id=user.id,
        )
        db.add(draft)
        db.flush()
        revision = DraftRevision(
            id="rev-api-1",
            draft_id=draft.id,
            matter_id=matter.id,
            revision_number=1,
            status="preliminary_skeleton",
            template_key="gst_notice_reply",
            content_sha256="a" * 64,
            source_snapshot_json="{}",
            blockers_json="[]",
            warnings_json="[]",
            created_by_id=user.id,
        )
        db.add(revision)
        db.flush()
        db.add(
            DraftParagraph(
                id="p-api-1",
                revision_id=revision.id,
                matter_id=matter.id,
                position=1,
                section_key="statement_of_facts",
                section_title="Facts",
                heading="Fact",
                chain_step="FACT",
                text="A synthetic fact.",
                finding_ids_json="[]",
                evidence_links_json="[]",
                authority_link_ids_json="[]",
                blocked=False,
            )
        )
        db.commit()
        return matter.id


def test_ai_assist_endpoint_denies_confidential_matter_before_network() -> None:
    matter_id = _seed_confidential_matter()
    client = TestClient(app)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "ai-staff@example.test", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    response = client.post(
        f"/api/v1/matters/{matter_id}/drafting/drafts/draft-api-1/revisions/rev-api-1/ai-assist",
        json={},
        headers={"X-CSRF-Token": csrf or ""},
    )
    assert response.status_code == 409
    assert "confidential, restricted or has no approved privacy classification" in response.text


def test_drafting_refuses_forged_synthetic_classification_without_approval() -> None:
    _seed_confidential_matter()
    with TestingSession() as db:
        matter = db.query(Matter).filter(Matter.reference == "AI-1").one()
        matter.data_classification = "synthetic_evaluation"
        db.commit()
        matter_id = matter.id
    client = TestClient(app)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "ai-staff@example.test", "password": PASSWORD},
    )
    assert login.status_code == 200
    csrf = client.cookies.get(SETTINGS.csrf_cookie_name)
    response = client.post(
        f"/api/v1/matters/{matter_id}/drafting/drafts/draft-api-1/revisions/rev-api-1/ai-assist",
        json={},
        headers={"X-CSRF-Token": csrf or ""},
    )
    assert response.status_code == 409
    assert "no approved privacy classification" in response.text
