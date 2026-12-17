"""Bounded live end-to-end verification through the actual application API.

Usage:
    ./.venv/Scripts/python.exe scripts/verify_live_end_to_end.py --confirm-live

The script uses a temporary SQLite database and synthetic data only. It calls the
real FastAPI drafting route, real NIM provider, local privacy gateway and local
mapping store. It also exercises the protected grounded-answer route. The script
never prints or writes the API key, raw model output or client-like text. It
records hashes, checks and token usage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

OUTPUT = ROOT / "data" / "evaluation" / "live_end_to_end_report.json"
PARAGRAPH = (
    "M/s Synthetic Traders Private Limited (PAN ABCDE1234F) received a synthetic "
    "notice dated 12-04-2024. The notice alleges a demand of Rs. 1,00,000 under "
    "section 61 of the CGST Act, 2017."
)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _seed_database(db_path: Path) -> dict[str, str]:
    from blackcoat.models import (
        Base,
        DraftDocument,
        DraftParagraph,
        DraftRevision,
        LegalPassage,
        LegalSource,
        LegalSourceVersion,
        Matter,
        MatterMembership,
        PrivacyPlaceholderMapping,
        User,
    )
    from blackcoat.citations import citation_key
    from blackcoat.database import get_engine
    from blackcoat.security import hash_password
    from sqlalchemy import select

    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    from sqlalchemy.orm import sessionmaker

    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as db:
        user = User(
            email="live-synthetic@example.test",
            display_name="Synthetic advocate",
            password_hash=hash_password("live-synthetic-test-pass"),
            role="staff",
        )
        matter = Matter(
            reference="LIVE-SYN-1",
            title="Synthetic live verification matter",
            jurisdiction="Synthetic Union",
            data_classification="synthetic_evaluation",
        )
        confidential = Matter(
            reference="LIVE-CONF-1",
            title="Synthetic confidential refusal matter",
            jurisdiction="Synthetic Union",
        )
        db.add_all([user, matter, confidential])
        db.flush()
        matter.data_classification_basis = "Synthetic evaluation fixture with no client data."
        matter.data_classification_approved_by_id = user.id
        matter.data_classification_approved_at = datetime.now(UTC)
        for target in (matter, confidential):
            db.add(
                MatterMembership(
                    matter_id=target.id,
                    user_id=user.id,
                    matter_role="owner",
                    professional_authority=True,
                )
            )

        def add_draft(target: Matter, title: str) -> tuple[str, str]:
            draft = DraftDocument(
                matter_id=target.id,
                draft_type="gst_notice_reply",
                template_label="GST notice reply",
                title=title,
                status="preliminary_skeleton",
                current_revision_number=1,
                created_by_id=user.id,
            )
            db.add(draft)
            db.flush()
            revision = DraftRevision(
                draft_id=draft.id,
                matter_id=target.id,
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
                    revision_id=revision.id,
                    matter_id=target.id,
                    position=1,
                    section_key="statement_of_facts",
                    section_title="Statement of facts",
                    heading="Synthetic fact",
                    chain_step="FACT",
                    text=PARAGRAPH,
                    finding_ids_json="[]",
                    evidence_links_json="[]",
                    authority_link_ids_json="[]",
                    blocked=False,
                )
            )
            return draft.id, revision.id

        draft_id, revision_id = add_draft(matter, "Synthetic live wording test")
        confidential_draft, confidential_revision = add_draft(confidential, "Confidential refusal")

        source = LegalSource(
            source_key="synthetic-live-grounded-corpus",
            source_type="statute",
            title="The Central Goods and Services Tax Act, 2017",
            short_title="CGST Act, 2017",
            issuing_authority="Synthetic test authority",
            jurisdiction="Synthetic Union",
            citation="CGST Act, 2017",
            citation_key="",
            verification_state="source_authentic",
        )
        db.add(source)
        db.flush()
        source.citation_key = citation_key("CGST Act, 2017")
        version = LegalSourceVersion(
            source_id=source.id,
            version_label="Synthetic current",
            sha256="c" * 64,
            source_url="",
            retrieved_at=datetime(2026, 12, 17, tzinfo=UTC),
            effective_from=datetime(2026, 4, 1, tzinfo=UTC),
            version_status="current",
            verification_state="source_authentic",
            professional_review_state="pending",
        )
        db.add(version)
        db.flush()
        db.add(
            LegalPassage(
                source_version_id=version.id,
                page_number=1,
                paragraph_number=1,
                anchor="section:61",
                citation="CGST Act, 2017, s. 61",
                text="A registered person must keep records of input credit for six years.",
                char_count=67,
                text_sha256="d" * 64,
                source_verified=True,
                source_authenticated=True,
                kind="section",
                section_number="61",
                review_state="pending",
            )
        )
        db.commit()
        return {
            "matter_id": matter.id,
            "draft_id": draft_id,
            "revision_id": revision_id,
            "confidential_matter_id": confidential.id,
            "confidential_draft_id": confidential_draft,
            "confidential_revision_id": confidential_revision,
            "email": user.email,
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument("--output", default=str(OUTPUT))
    args = parser.parse_args()
    if not args.confirm_live:
        print("Dry run. Pass --confirm-live to make a bounded live synthetic call.")
        return 0
    with tempfile.TemporaryDirectory(prefix="blackcoat-live-", ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "live.db"
        os.environ["BLACKCOAT_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
        os.environ["BLACKCOAT_ENVIRONMENT"] = "development"
        from blackcoat.config import get_settings

        get_settings.cache_clear()
        settings = get_settings()
        if not settings.ai_enabled or settings.nim_api_key is None:
            print("Live verification requires the authorized development NIM key and trial mode.")
            return 1
        if settings.environment != "development" or not settings.nim_trial_mode:
            print("Refusing live verification outside the development trial policy.")
            return 1

        import httpx
        from blackcoat.database import get_session_factory
        from blackcoat.main import app
        from blackcoat.models import AuditEvent, PrivacyPlaceholderMapping
        from fastapi.testclient import TestClient
        from sqlalchemy import select

        ids = _seed_database(db_path)
        network = {"calls": 0}
        original_send = httpx.Client.send

        def counted_send(self: httpx.Client, request: httpx.Request, **kwargs: Any) -> httpx.Response:
            if "integrate.api.nvidia.com" in str(request.url):
                network["calls"] += 1
            return original_send(self, request, **kwargs)

        client = TestClient(app)
        login = client.post(
            "/api/v1/auth/login",
            json={"email": ids["email"], "password": "live-synthetic-test-pass"},
        )
        if login.status_code != 200:
            print(f"Login failed with HTTP {login.status_code}")
            return 1
        csrf = client.cookies.get(settings.csrf_cookie_name)
        if not csrf:
            print("No CSRF cookie was issued.")
            return 1
        headers = {"X-CSRF-Token": csrf}

        # 1. Actual application route -> provider -> privacy gateway -> provider -> validation.
        started = time.perf_counter()
        httpx.Client.send = counted_send  # type: ignore[method-assign]
        response = client.post(
            f"/api/v1/matters/{ids['matter_id']}/drafting/drafts/{ids['draft_id']}"
            f"/revisions/{ids['revision_id']}/ai-assist",
            json={},
            headers=headers,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
        positive_network_calls = network["calls"]
        httpx.Client.send = original_send  # type: ignore[method-assign]
        if response.status_code != 200:
            print(f"Live drafting assistance failed with HTTP {response.status_code}: {response.text[:400]}")
            return 1
        body = response.json()
        suggested = body["paragraphs"][0]["suggested_text"]
        checks = {
            "authorized_provider_execution": positive_network_calls >= 1,
            "structured_response_validated": body.get("validated") is True
            and body.get("status") == "suggestion_only_not_applied",
            "privacy_gateway_sanitized": body.get("sanitized") is True
            and "pan" in body.get("privacy_entities", []),
            "exact_amount_preserved": "1,00,000" in suggested and "Rs. 1,00,000" in suggested,
            "date_preserved": "12-04-2024" in suggested,
            "statutory_reference_preserved": "section 61" in suggested
            and "CGST Act, 2017" in suggested,
            "business_name_and_pan_restored": "Synthetic Traders Private Limited" in suggested
            and "ABCDE1234F" in suggested,
            "no_raw_key_in_response": settings.nim_api_key.get_secret_value() not in response.text,
        }

        # 2. Confidential refusal path: route must return 409 before any network call.
        before_refusal = network["calls"]
        httpx.Client.send = counted_send  # type: ignore[method-assign]
        refused = client.post(
            f"/api/v1/matters/{ids['confidential_matter_id']}/drafting/drafts/"
            f"{ids['confidential_draft_id']}/revisions/{ids['confidential_revision_id']}/ai-assist",
            json={},
            headers=headers,
        )
        refused_network_calls = network["calls"] - before_refusal
        httpx.Client.send = original_send  # type: ignore[method-assign]
        checks["confidential_refused_before_network"] = (
            refused.status_code == 409 and refused_network_calls == 0
        )

        # 3. Protected grounded-answer route with exact citation and unsupported proposition.
        grounded = client.post(
            "/api/v1/legal/answers/grounded",
            headers=headers,
            json={
                "question": "records of input credit six years",
                "jurisdiction": "Synthetic Union",
                "propositions": [
                    {
                        "text": "A registered person must keep records of input credit.",
                        "citation": "CGST Act, 2017, s. 61",
                    },
                    {
                        "text": "A registered person must pay tax under section 17.",
                        "citation": "CGST Act, 2017, s. 61",
                    },
                ],
            },
        )
        abstained = client.post(
            "/api/v1/legal/answers/grounded",
            headers=headers,
            json={"question": "criminal bail for a negotiable instrument offence"},
        )
        checks["grounded_boundary_citation_preserved"] = bool(
            grounded.status_code == 200
            and grounded.json().get("answer_state") == "evidence_boundary"
            and grounded.json().get("citation_verified") is True
            and grounded.json().get("exact_passages", [{}])[0].get("citation")
            == "CGST Act, 2017, s. 61"
        )
        checks["unsupported_proposition_rejected"] = bool(
            grounded.status_code == 200
            and grounded.json().get("propositions_verified") is False
            and len(grounded.json().get("unsupported_propositions", [])) == 1
            and "UNSUPPORTED_PROPOSITION_REJECTED" in grounded.json().get("blockers", [])
        )
        checks["correct_abstention"] = bool(
            abstained.status_code == 200
            and abstained.json().get("answer_state") == "abstained"
            and abstained.json().get("exact_passages") == []
        )

        # 4. Local persistence: audit and encrypted mapping contain no raw identifiers.
        with get_session_factory()() as db:
            audit_rows = db.scalars(
                select(AuditEvent).where(AuditEvent.event_type == "drafting.ai_suggestion_created")
            ).all()
            mappings = db.scalars(
                select(PrivacyPlaceholderMapping).where(
                    PrivacyPlaceholderMapping.matter_id == ids["matter_id"]
                )
            ).all()
            checks["audit_recorded_without_raw_text"] = (
                len(audit_rows) == 1
                and "ABCDE1234F" not in audit_rows[0].detail_json
                and "Synthetic Traders" not in audit_rows[0].detail_json
            )
            checks["encrypted_local_mapping"] = bool(mappings) and all(
                "ABCDE1234F" not in row.encrypted_value
                and "Synthetic Traders" not in row.encrypted_value
                for row in mappings
            )

        report = {
            "status": "completed" if all(checks.values()) else "failed_checks",
            "checked_at": datetime.now(UTC).isoformat(),
            "data_class": "synthetic",
            "model_requested": body.get("requested_model"),
            "model_returned": body.get("model"),
            "usage": {
                "live_provider_requests": positive_network_calls,
                "prompt_tokens": body.get("prompt_tokens"),
                "completion_tokens": body.get("completion_tokens"),
                "latency_ms": body.get("latency_ms"),
                "route_elapsed_ms": elapsed_ms,
            },
            "checks": checks,
            "privacy": {
                "sanitized": body.get("sanitized"),
                "entity_kinds": body.get("privacy_entities", []),
                "confidential_refusal_http": refused.status_code,
                "confidential_network_calls": refused_network_calls,
            },
            "hashes": {
                "source_paragraph_sha256": _sha(PARAGRAPH),
                "suggested_paragraph_sha256": _sha(suggested),
                "suggestion_sha256": body.get("suggestion_sha256"),
            },
            "notice": (
                "Synthetic live verification only. This proves guarded connectivity, "
                "structured validation and deterministic boundary behaviour, not legal accuracy."
            ),
        }
        Path(args.output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
