"""Verified hybrid generative drafting: packet, verifier, routes and safety gates."""

from __future__ import annotations

import copy
import json
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
import test_drafting_and_reports as base
from blackcoat import drafting_workspace, hybrid_generation
from blackcoat.config import Settings, get_settings
from blackcoat.database import get_db
from blackcoat.hybrid_generation import (
    MAX_CORRECTION_ATTEMPTS,
    build_case_packet,
    run_hybrid_generation,
    verify_generated_output,
)
from blackcoat.main import app
from blackcoat.models import (
    Base,
    DraftDocument,
    DraftRevision,
    DraftSectionLock,
    HybridGenerationRun,
    Matter,
    User,
)


@pytest.fixture(autouse=True)
def isolated_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(base.engine)
    Base.metadata.create_all(base.engine)
    app.dependency_overrides[get_db] = base.override_db
    app.dependency_overrides[get_settings] = lambda: base.SETTINGS
    yield
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_settings, None)


@dataclass
class FakeProvider:
    responses: list[str]
    calls: list[dict] = field(default_factory=list)

    def generate(self, prompt: str, **kwargs):  # type: ignore[no-untyped-def]
        index = min(len(self.calls), len(self.responses) - 1)
        self.calls.append({"prompt": prompt, **kwargs})
        text = self.responses[index]
        return _generation(text, kwargs)


def _generation(text: str, kwargs: dict):  # type: ignore[no-untyped-def]
    from blackcoat.guard import DataCategory
    from blackcoat.nim import Generation

    return Generation(
        text=text,
        model="fake-returned",
        requested_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        returned_model="fake-returned",
        latency_ms=25.0,
        prompt_tokens=120,
        completion_tokens=80,
        estimated_cost_usd="0.000100",
        data_category=kwargs.get("data_category", DataCategory.SYNTHETIC).value,
        sanitized=True,
        privacy_entities=(),
    )


def _prepare(ids: dict[str, str]) -> dict[str, str]:
    record = base.add_reviewed_record(ids)
    owner, headers = base.session("owner-draft@example.test")
    base._add_accepted_bundle(owner, headers, f"{base.BASE}/matters/{ids['matter']}", ids)
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        assert matter is not None
        matter.data_classification = "synthetic_evaluation"
        matter.data_classification_approved_by_id = ids["owner"]
        matter.data_classification_approved_at = datetime(2026, 12, 19, tzinfo=UTC)
        matter.data_classification_basis = "Synthetic evaluation packet approved for trial."
        db.commit()
    created = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts",
        json={"draft_type": "gst_notice_reply", "title": "Hybrid drafting matter"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    result = {
        **record,
        "draft": draft["id"],
        "revision": draft["revisions"][0]["id"],
        "headers": headers,
        "owner_client": owner,
    }
    ids.update(result)
    return result


def good_output(packet: dict) -> dict:
    claim = "The recorded facts and documents support the grounds stated in the packet."
    legal = "The statutory condition recorded in the packet governs the demand."
    issue_ids = list(packet.get("material_issue_ids", []))
    remedy_ids = list(packet.get("remedy_ids", []))
    evidence_ids = [row["id"] for row in packet.get("evidence_references", [])]
    authorities = packet.get("verified_legal_propositions", [])
    adverse = packet.get("adverse_authorities", [])
    supporting_ids = [
        row["authority_link_id"] for row in authorities if row["link_role"] != "adverse"
    ]
    statute_ids = [
        row["authority_link_id"]
        for row in authorities
        if row["authority_type"] != "judgment" and row["link_role"] != "adverse"
    ]
    legal_ids = statute_ids or supporting_ids or [row["authority_link_id"] for row in authorities]
    fact_ids = [
        row["id"]
        for row in packet.get("reviewed_findings", [])
        if row["kind"] not in {"legal_issue", "potential_ground", "ground", "remedy"}
    ]
    fact_id = fact_ids[0] if fact_ids else (issue_ids[0] if issue_ids else remedy_ids[0])
    primary_issue = issue_ids[0] if issue_ids else fact_id
    primary_evidence = evidence_ids[0] if evidence_ids else None
    witness = "The invoice, bank payment and goods receipt are on record."

    def paragraph(
        chain_step: str,
        text: str,
        *,
        findings: list[str] | None = None,
        evidence: list[str] | None = None,
        authority: list[str] | None = None,
    ) -> dict:
        return {
            "chain_step": chain_step,
            "text": text,
            "finding_ids": findings or [],
            "evidence_ids": evidence or [],
            "authority_link_ids": authority or [],
            "unresolved": [],
        }

    sections = []
    for key in packet["template"]["sections"]:
        paragraphs: list[dict] = []
        if key == "preliminary_objections":
            paragraphs.append(
                paragraph(
                    "STATUTORY_CONDITION",
                    legal,
                    findings=[primary_issue],
                    evidence=[primary_evidence] if primary_evidence else [],
                    authority=legal_ids[:1],
                )
            )
            paragraphs.append(
                paragraph("ARGUMENT", claim, findings=[primary_issue], authority=legal_ids[:1])
            )
        elif key == "statement_of_facts":
            paragraphs.append(
                paragraph(
                    "FACT",
                    witness,
                    findings=[fact_id],
                    evidence=[primary_evidence] if primary_evidence else [],
                )
            )
            paragraphs.append(
                paragraph(
                    "EVIDENCE",
                    "The packet evidence reference supports the recorded fact.",
                    findings=[fact_id],
                    evidence=[primary_evidence] if primary_evidence else [],
                )
            )
        elif key == "grounds_of_appeal":
            paragraphs.append(
                paragraph(
                    "STATUTORY_CONDITION",
                    legal,
                    findings=issue_ids,
                    evidence=[primary_evidence] if primary_evidence else [],
                    authority=legal_ids[:1],
                )
            )
            paragraphs.append(
                paragraph(
                    "ARGUMENT",
                    claim,
                    findings=issue_ids,
                    evidence=[primary_evidence] if primary_evidence else [],
                    authority=legal_ids,
                )
            )
            if adverse:
                paragraphs.append(
                    paragraph(
                        "COUNTERARGUMENT",
                        "The adverse authority recorded in the packet is distinguishable "
                        "on the recorded facts.",
                        findings=[primary_issue],
                        authority=[row["authority_link_id"] for row in adverse],
                    )
                )
        elif key in {"evidence_references", "annexure_index"}:
            paragraphs.append(
                paragraph(
                    "EVIDENCE",
                    "The listed evidence is relied on as recorded in the packet.",
                    findings=[fact_id],
                    evidence=evidence_ids,
                )
            )
        elif key == "written_submissions":
            paragraphs.append(
                paragraph(
                    "ARGUMENT",
                    claim,
                    findings=[primary_issue],
                    evidence=[primary_evidence] if primary_evidence else [],
                    authority=legal_ids,
                )
            )
        elif key == "financial_reconciliation":
            paragraphs.append(
                paragraph(
                    "FACT",
                    "No financial figure beyond the packet record is asserted.",
                    findings=[fact_id],
                    evidence=[primary_evidence] if primary_evidence else [],
                )
            )
        elif key == "prayer":
            paragraphs.append(
                paragraph(
                    "RELIEF",
                    "It is prayed that the demand be set aside and a personal hearing be granted.",
                    findings=remedy_ids,
                )
            )
        else:
            paragraphs.append(
                paragraph("ARGUMENT", claim, findings=[primary_issue], authority=legal_ids[:1])
            )
        sections.append(
            {
                "section_key": key,
                "heading": packet["template"]["section_titles"].get(key, key),
                "paragraphs": paragraphs,
            }
        )
    return {
        "status": "draft",
        "title": "Reply to the show cause notice",
        "sections": sections,
        "issues_addressed": issue_ids,
        "relief_requested": ["Set aside the demand and grant a personal hearing."],
        "unresolved_fields": [],
    }


def _packet_for(ids: dict[str, str]) -> tuple[dict, DraftDocument, DraftRevision]:
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        draft = db.get(DraftDocument, ids["draft"])
        revision = db.get(DraftRevision, ids["revision"])
        assert matter is not None and draft is not None and revision is not None
        packet = build_case_packet(db, matter, draft, revision)
        return packet, draft, revision


def test_packet_and_verifier_accepts_traceable_output_and_reports_metrics() -> None:
    ids = base.seed()
    record = _prepare(ids)
    packet, draft, revision = _packet_for(ids)
    assert packet["packet_version"] == "hybrid_case_packet_v1"
    assert packet["source_revision"]["revision_number"] == revision.revision_number
    assert packet["source_revision"]["template_key"] == revision.template_key
    assert packet["adverse_authorities"]
    aliases = packet["_binding"]["findings"]
    assert record["issue"] in aliases.values()
    assert record["remedy"] in aliases.values()
    assert record["issue"] in packet["_binding"]["findings"].values()
    for alias in packet["material_issue_ids"] + packet["remedy_ids"]:
        assert len(alias) < 16
    displayed = hybrid_generation.model_visible_packet(packet)
    assert "_binding" not in displayed
    assert "source_sha" not in json.dumps(displayed)
    assert not hybrid_generation.OPAQUE_TOKEN_RE.search(json.dumps(displayed))
    assert packet["material_issue_ids"]
    output = good_output(packet)
    result = verify_generated_output(packet, output, template_key=draft.draft_type)
    assert result["approval_blocked"] is False, result["issues"]
    assert result["metrics"]["issue_coverage"] == 1.0
    assert result["metrics"]["draft_complete"] is True
    assert result["metrics"]["unsupported_claim_rate"] == 0.0
    assert result["metrics"]["relief_present"] is True


def test_verifier_rejects_each_defect_class_found_in_output() -> None:
    ids = base.seed()
    _prepare(ids)
    packet, draft, _revision = _packet_for(ids)
    template_key = draft.draft_type

    def codes(mutate) -> list[str]:  # type: ignore[no-untyped-def]
        output = copy.deepcopy(good_output(packet))
        mutate(output)
        result = verify_generated_output(packet, output, template_key=template_key)
        assert result["approval_blocked"] is True
        return result["issue_codes"]

    def first_paragraph(output: dict, section_key: str) -> dict:
        for section in output["sections"]:
            if section["section_key"] == section_key:
                return section["paragraphs"][0]
        raise AssertionError(section_key)

    assert "altered_figure" in codes(
        lambda o: first_paragraph(o, "financial_reconciliation").update(
            text="The demand is Rs. 9,99,999.00"
        )
    )
    assert "altered_date" in codes(
        lambda o: first_paragraph(o, "statement_of_facts").update(
            text="The invoice dated 01-01-1999 is on record."
        )
    )
    assert "incorrect_party_identity" in codes(
        lambda o: first_paragraph(o, "preliminary_objections").update(
            text="The registration 27ABCDE1234F1Z5 is on record."
        )
    )
    assert "citation_hallucination" in codes(
        lambda o: first_paragraph(o, "grounds_of_appeal").update(
            text="Section 99 of the CGST Act applies."
        )
    )
    assert "citation_hallucination" in codes(
        lambda o: first_paragraph(o, "grounds_of_appeal").update(
            text="Imaginary Case v. Union of India supports the assessee."
        )
    )
    assert "incorrect_statutory_version" in codes(
        lambda o: first_paragraph(o, "grounds_of_appeal").update(
            text="The CGST Act 2099 applies to this demand."
        )
    )
    assert "unsupported_fact_reference" in codes(
        lambda o: first_paragraph(o, "statement_of_facts").update(finding_ids=["missing-finding"])
    )
    assert "unsupported_evidence_reference" in codes(
        lambda o: first_paragraph(o, "statement_of_facts").update(evidence_ids=["missing-evidence"])
    )
    assert "unsupported_legal_proposition" in codes(
        lambda o: first_paragraph(o, "grounds_of_appeal").update(authority_link_ids=[])
    )
    assert "unsupported_factual_claim" in codes(
        lambda o: first_paragraph(o, "statement_of_facts").update(finding_ids=[], evidence_ids=[])
    )
    assert "unauthorized_liability_admission" in codes(
        lambda o: first_paragraph(o, "written_submissions").update(
            text="The assessee admits the liability and liable to pay Rs. 100."
        )
    )

    def drop_material_issue(o: dict) -> None:
        target = packet["material_issue_ids"][0]
        o["issues_addressed"] = [item for item in o["issues_addressed"] if item != target]
        for section in o["sections"]:
            for paragraph in section["paragraphs"]:
                paragraph["finding_ids"] = [
                    item for item in paragraph["finding_ids"] if item != target
                ]

    assert "material_issue_omitted" in codes(drop_material_issue)
    assert "section_omitted" in codes(
        lambda o: o["sections"].remove(
            next(s for s in o["sections"] if s["section_key"] == "annexure_index")
        )
    )
    assert "prayer_relief_mismatch" in codes(
        lambda o: first_paragraph(o, "prayer").update(
            text="It is prayed that the matter be dismissed."
        )
    )
    assert "remedy_not_traceable" in codes(
        lambda o: first_paragraph(o, "prayer").update(finding_ids=[])
    )
    assert "adverse_authority_omitted" in codes(
        lambda o: [
            section["paragraphs"].__setitem__(
                slice(None),
                [p for p in section["paragraphs"] if p["chain_step"] != "COUNTERARGUMENT"],
            )
            for section in o["sections"]
        ]
    )
    assert "model_abstained" in codes(lambda o: o.update(status="abstain"))
    assert "schema_invalid" in codes(lambda o: o.pop("title"))
    assert "authority_version_unverified" in codes(
        lambda o: (
            [
                row.update(version_status="superseded")
                for row in packet.setdefault("verified_legal_propositions", [])
            ]
            or first_paragraph(o, "grounds_of_appeal").update(authority_link_ids=["nope"])
        )
    )


def test_verifier_flags_unknown_section_and_chronology_contradiction_and_omission() -> None:
    ids = base.seed()
    _prepare(ids)
    packet, draft, _ = _packet_for(ids)
    output = copy.deepcopy(good_output(packet))
    output["sections"].append(
        {
            "section_key": "invented_section",
            "heading": "Invented",
            "paragraphs": [
                {
                    "chain_step": "ARGUMENT",
                    "text": "Invented section.",
                    "finding_ids": [],
                    "evidence_ids": [],
                    "authority_link_ids": [],
                    "unresolved": [],
                }
            ],
        }
    )
    result = verify_generated_output(packet, output, template_key=draft.draft_type)
    assert "section_not_allowed" in result["issue_codes"]
    assert "unsupported_legal_proposition" in result["issue_codes"]
    # Missing section and invalid JSON shape.
    broken = verify_generated_output(packet, {"status": "draft"}, template_key=draft.draft_type)
    assert broken["approval_blocked"] is True
    assert "invalid_json" not in broken["issue_codes"]
    bad_shape = verify_generated_output(packet, "not a dict", template_key=draft.draft_type)
    assert bad_shape["issue_codes"] == ["schema_invalid"]


def test_pipeline_corrects_bounded_times_and_persists_proposal_without_touching_draft() -> None:
    ids = base.seed()
    record = _prepare(ids)
    packet, draft, revision = _packet_for(ids)
    good = good_output(packet)
    bad = copy.deepcopy(good)
    bad["sections"][0]["paragraphs"][0]["text"] += " Section 99 is invented."
    provider = FakeProvider([json.dumps(bad), json.dumps(good)])
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        user = db.get(User, ids["owner"])
        run = run_hybrid_generation(
            db,
            matter=matter,
            draft=draft,
            revision=revision,
            user=user,
            provider=provider,
            settings=Settings(environment="test", nim_max_output_tokens=4096),
            data_category=hybrid_generation.DataCategory.SYNTHETIC,
        )
        db.commit()
        assert run.status == "proposed_pending_review"
        assert run.correction_attempts == 1
        assert run.prompt_tokens == 240
        assert run.completion_tokens == 160
        assert len(provider.calls) == 2
        assert "CORRECTION REQUEST" in provider.calls[1]["prompt"]
        assert provider.calls[0]["model_key"] == hybrid_generation.HYBRID_MODEL
        assert provider.calls[0]["max_tokens"] == 4096
        assert provider.calls[0]["response_format"]["type"] == "json_schema"
        assert db.query(DraftRevision).filter_by(draft_id=draft.id).count() == 1
        assert db.get(DraftDocument, draft.id).current_revision_number == 1
        assert db.query(HybridGenerationRun).count() == 1
    assert record["issue"]


def test_pipeline_fails_closed_after_bounded_correction_attempts() -> None:
    ids = base.seed()
    _prepare(ids)
    packet, draft, revision = _packet_for(ids)
    provider = FakeProvider(["not json"])
    with base.TestingSession() as db:
        run = run_hybrid_generation(
            db,
            matter=db.get(Matter, ids["matter"]),
            draft=draft,
            revision=revision,
            user=db.get(User, ids["owner"]),
            provider=provider,
            settings=Settings(environment="test"),
            data_category=hybrid_generation.DataCategory.SYNTHETIC,
        )
        db.commit()
        assert run.status == "rejected_verification_failed"
        assert run.correction_attempts == MAX_CORRECTION_ATTEMPTS
        assert len(provider.calls) == MAX_CORRECTION_ATTEMPTS + 1
        verification = json.loads(run.verification_json)
        assert "invalid_json" in verification["issue_codes"]
    assert packet


def test_routes_enforce_classification_permissions_apply_locks_and_reject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = base.seed()
    record = _prepare(ids)
    packet, draft, revision = _packet_for(ids)
    good = good_output(packet)
    provider = FakeProvider([json.dumps(good)])
    monkeypatch.setattr(hybrid_generation, "_build_provider", lambda db, settings: (provider, None))
    monkeypatch.setattr(
        hybrid_generation,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            environment="test",
            nim_api_key="synthetic-test-key",
            nim_model="test-model",
            nim_trial_mode=True,
        ),
    )
    owner, headers = base.session("owner-draft@example.test")
    viewer, viewer_headers = base.session("viewer-draft@example.test")
    outsider, outsider_headers = base.session("outsider-draft@example.test")
    base_url = f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{ids['draft']}"
    url = f"{base_url}/revisions/{ids['revision']}/hybrid-generate"
    assert viewer.post(url, json={}, headers=viewer_headers).status_code == 403
    assert outsider.post(url, json={}, headers=outsider_headers).status_code == 404
    # Confidential by default: denied before provider call.
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        matter.data_classification = "confidential_client"
        db.commit()
    denied = owner.post(url, json={}, headers=headers)
    assert denied.status_code == 409
    assert "approved public or synthetic" in denied.text
    assert provider.calls == []
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        matter.data_classification = "synthetic_evaluation"
        db.commit()
    generated = owner.post(url, json={}, headers=headers)
    assert generated.status_code == 201, generated.text
    body = generated.json()
    assert body["status"] == "proposed_pending_review"
    assert body["verification"]["approval_blocked"] is False
    assert body["evidence_summary"]["evidence_references"]
    assert body["packet"]["template"]["key"] == "gst_notice_reply"
    run_id = body["id"]
    assert (
        viewer.get(
            f"{base.BASE}/matters/{ids['matter']}/hybrid-generations", headers=viewer_headers
        ).status_code
        == 200
    )
    assert (
        viewer.post(
            f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{run_id}/reject",
            headers=viewer_headers,
        ).status_code
        == 403
    )
    # Locked sections prevent apply until unlocked.
    locked = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/drafting/drafts/{ids['draft']}/sections/"
        "statement_of_facts/lock",
        json={"reason": "Advocate review lock"},
        headers=headers,
    )
    assert locked.status_code in {200, 201}, locked.text
    blocked_apply = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{run_id}/apply",
        headers=headers,
    )
    assert blocked_apply.status_code == 409
    assert "locked" in blocked_apply.text.lower()
    with base.TestingSession() as db:
        lock = db.query(DraftSectionLock).filter_by(draft_id=ids["draft"]).one()
        lock.unlocked_at = datetime.now(UTC)
        db.commit()
    applied = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{run_id}/apply",
        headers=headers,
    )
    assert applied.status_code == 201, applied.text
    applied_body = applied.json()
    assert applied_body["current_revision_number"] == 2
    assert applied_body["hybrid_generation"]["status"] == "applied"
    applied_revision = next(row for row in applied_body["revisions"] if row["revision_number"] == 2)
    assert applied_body["hybrid_generation"]["applied_revision_id"] == applied_revision["id"]
    with base.TestingSession() as db:
        new_revision = db.get(DraftRevision, applied_revision["id"])
        assert new_revision is not None
        assert new_revision.revision_number == 2
        paragraphs = drafted_paragraph_texts(db, new_revision.id)
        assert any("set aside" in text.casefold() for text in paragraphs)
        assert record["issue"]
    # Failed verification proposal can be rejected but never applied.
    bad = copy.deepcopy(good)
    bad["sections"][0]["paragraphs"][0]["text"] += " Section 99 is invented."
    provider.responses = [json.dumps(bad)]
    provider.calls.clear()
    failed = owner.post(
        f"{base_url}/revisions/{applied_revision['id']}/hybrid-generate",
        json={},
        headers=headers,
    )
    assert failed.status_code == 201, failed.text
    failed_body = failed.json()
    assert failed_body["status"] == "rejected_verification_failed"
    assert failed_body["correction_attempts"] == MAX_CORRECTION_ATTEMPTS
    reject_apply = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{failed_body['id']}/apply",
        headers=headers,
    )
    assert reject_apply.status_code == 409
    rejected = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{failed_body['id']}/reject",
        headers=headers,
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected_by_user"


def drafted_paragraph_texts(db, revision_id: str) -> list[str]:  # type: ignore[no-untyped-def]
    from blackcoat.models import DraftParagraph

    rows = db.query(DraftParagraph).filter_by(revision_id=revision_id).all()
    return [row.text for row in rows]


def test_import_hygiene_helper() -> None:
    assert drafting_workspace.router is not None


def test_verify_generated_output_rejects_extra_schema_keys() -> None:
    """Closed-schema checks reject unsupported keys at every nesting level."""
    ids = base.seed()
    data = _prepare(ids)
    with base.TestingSession() as db:
        matter = db.get(Matter, ids["matter"])
        draft = db.get(DraftDocument, data["draft"])
        revision = db.get(DraftRevision, data["revision"])
        assert matter is not None and draft is not None and revision is not None
        packet = build_case_packet(db, matter, draft, revision)

    base_output = {
        "status": "draft",
        "title": "Draft Reply",
        "sections": [
            {
                "section_key": "statement_of_facts",
                "heading": "Statement of Facts",
                "paragraphs": [
                    {
                        "chain_step": "FACT",
                        "text": "The notice relates to the recorded tax period.",
                        "finding_ids": [],
                        "evidence_ids": [],
                        "authority_link_ids": [],
                        "unresolved": [],
                    }
                ],
            }
        ],
        "issues_addressed": [],
        "relief_requested": [],
        "unresolved_fields": [
            {"field": "hearing_date", "reason": "Not supplied.", "blocking": True}
        ],
    }

    # Extra key at top level
    out_top = copy.deepcopy(base_output)
    out_top["unexpected_top"] = True
    res_top = verify_generated_output(packet, out_top, template_key="gst_notice_reply")
    assert res_top["approval_blocked"] is True
    assert any(
        i["code"] == "schema_invalid" and "unexpected_top" in str(i) for i in res_top["issues"]
    )

    # Extra key in unresolved_fields item
    out_unf = copy.deepcopy(base_output)
    out_unf["unresolved_fields"][0]["extra_flag"] = "x"
    res_unf = verify_generated_output(packet, out_unf, template_key="gst_notice_reply")
    assert res_unf["approval_blocked"] is True
    assert any(i["code"] == "schema_invalid" and "extra_flag" in str(i) for i in res_unf["issues"])

    # Extra key in section
    out_sec = copy.deepcopy(base_output)
    out_sec["sections"][0]["extra_sec"] = 1
    res_sec = verify_generated_output(packet, out_sec, template_key="gst_notice_reply")
    assert res_sec["approval_blocked"] is True
    assert any(i["code"] == "schema_invalid" and "extra_sec" in str(i) for i in res_sec["issues"])

    # Extra key in paragraph
    out_para = copy.deepcopy(base_output)
    out_para["sections"][0]["paragraphs"][0]["extra_para"] = "bad"
    res_para = verify_generated_output(packet, out_para, template_key="gst_notice_reply")
    assert res_para["approval_blocked"] is True
    assert any(
        i["code"] == "paragraph_schema_invalid" and "extra_para" in str(i)
        for i in res_para["issues"]
    )


def test_restore_gateway_text_fails_closed_on_unknown_placeholder_in_title() -> None:
    """Recursive placeholder restoration rejects unknown placeholders outside paragraph text."""
    from blackcoat.privacy import DatabaseMappingStore, PrivacyError, PrivacyGateway

    ids = base.seed()
    _prepare(ids)
    with base.TestingSession() as db:
        gateway_key = "test-key-32-bytes-minimum-padding!"
        gateway = PrivacyGateway(
            secret=gateway_key,
            store=DatabaseMappingStore(db, gateway_key),
        )
        output = {
            "status": "draft",
            "title": "Reply for [PARTY_0123456789]",
            "sections": [],
            "issues_addressed": [],
            "relief_requested": [],
            "unresolved_fields": [],
        }
        with pytest.raises(PrivacyError):
            hybrid_generation._restore_gateway_text(output, gateway, ids["matter"])


def test_apply_rejects_tampered_packet_hash() -> None:
    """Applying a proposal whose stored packet hash does not match fails with 409."""
    ids = base.seed()
    data = _prepare(ids)
    owner = data["owner_client"]
    headers = data["headers"]

    with base.TestingSession() as db:
        run = HybridGenerationRun(
            matter_id=ids["matter"],
            draft_id=data["draft"],
            source_revision_id=data["revision"],
            template_key="gst_notice_reply",
            status="proposed_pending_review",
            packet_json=json.dumps({"matter": {"id": ids["matter"]}}),
            packet_sha256="0" * 64,
            source_snapshot_sha256="0" * 64,
            output_json=json.dumps({"status": "draft", "sections": []}),
            verification_json=json.dumps({"approval_blocked": False, "issues": []}),
            model="fake-returned",
            created_by_id=ids["owner"],
        )
        db.add(run)
        db.commit()
        run_id = run.id

    resp = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{run_id}/apply",
        headers=headers,
    )
    assert resp.status_code == 409, resp.text
    assert "integrity check" in resp.json()["detail"].lower()


def test_apply_rejects_template_mismatch() -> None:
    """Applying a proposal created for a different template key fails with 409."""
    ids = base.seed()
    data = _prepare(ids)
    owner = data["owner_client"]
    headers = data["headers"]

    with base.TestingSession() as db:
        run = HybridGenerationRun(
            matter_id=ids["matter"],
            draft_id=data["draft"],
            source_revision_id=data["revision"],
            template_key="different_template_key",
            status="proposed_pending_review",
            packet_json=json.dumps({}),
            packet_sha256="0" * 64,
            source_snapshot_sha256="0" * 64,
            output_json=json.dumps({"status": "draft", "sections": []}),
            verification_json=json.dumps({"approval_blocked": False, "issues": []}),
            model="fake-returned",
            created_by_id=ids["owner"],
        )
        db.add(run)
        db.commit()
        run_id = run.id

    resp = owner.post(
        f"{base.BASE}/matters/{ids['matter']}/hybrid-generations/{run_id}/apply",
        headers=headers,
    )
    assert resp.status_code == 409, resp.text
    assert "template" in resp.json()["detail"].lower()
