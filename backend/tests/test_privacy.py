"""Privacy gateway, Guard refusal paths and guarded provider payload tests."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from blackcoat.config import Settings
from blackcoat.guard import BlackCoatGuard, DataCategory, Operation
from blackcoat.models import Base, Matter, PrivacyPlaceholderMapping
from blackcoat.nim import NvidiaNimProvider, ProviderPolicyError
from blackcoat.privacy import (
    DatabaseMappingStore,
    InMemoryMappingStore,
    PrivacyBlockedError,
    PrivacyGateway,
    detect_hidden_content,
    detect_sensitive,
)
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

SECRET = "synthetic-test-privacy-secret-16"  # noqa: S105
SAMPLE = (
    "Notice to M/s Acme Traders Private Limited, GSTIN 27ABCDE1234F1Z5, "
    "PAN ABCDE1234F, Aadhaar 2345 6789 0123, email owner@example.test, "
    "phone +91 9876543210, bank account number 123456789012, IFSC HDFC0001234, "
    "CIN L12345MH2020PLC123456. Proprietor: Ramesh Kumar. "
    "Registered address: 12 Example Road, Mumbai 400001. Amount Rs. 1,25,000 on 12-04-2024."
)


def test_detects_all_restricted_identifier_types_without_external_calls() -> None:
    kinds = {entity.kind.value for entity in detect_sensitive(SAMPLE)}
    assert {
        "pan",
        "gstin",
        "aadhaar",
        "bank_account",
        "ifsc",
        "phone",
        "email",
        "person_name",
        "business_name",
        "address",
        "financial_identifier",
    } <= kinds


def test_sanitization_is_stable_and_matter_scoped() -> None:
    store = InMemoryMappingStore()
    gateway = PrivacyGateway(SECRET, store=store)
    first = gateway.sanitize(SAMPLE, matter_id="matter-1")
    second = gateway.sanitize(SAMPLE, matter_id="matter-1")
    other = gateway.sanitize(SAMPLE, matter_id="matter-2")
    assert first.text == second.text
    assert first.text != other.text
    for raw in (
        "27ABCDE1234F1Z5",
        "ABCDE1234F",
        "2345 6789 0123",
        "owner@example.test",
        "9876543210",
        "123456789012",
        "HDFC0001234",
        "Ramesh Kumar",
        "Acme Traders",
    ):
        assert raw not in first.text
    assert "[PAN_" in first.text
    assert "[GSTIN_" in first.text
    assert "Pseudonymization is not anonymity" in " ".join(first.residual_notes)
    restored = gateway.restore(first.text, matter_id="matter-1")
    assert "ABCDE1234F" in restored
    assert "owner@example.test" in restored
    # A different matter cannot restore the same placeholders.
    assert gateway.restore(first.text, matter_id="matter-2") == first.text


def test_hidden_and_unclassified_content_fails_closed() -> None:
    gateway = PrivacyGateway(SECRET)
    assert detect_hidden_content("visible\u200bhidden") == ["invisible_unicode"]
    assert detect_hidden_content("body<!-- secret -->") == ["hidden_markup_or_metadata"]
    with pytest.raises(PrivacyBlockedError, match="hidden or invisible"):
        gateway.sanitize("visible\u200bhidden", matter_id="m1")
    with pytest.raises(PrivacyBlockedError, match="hidden or invisible"):
        gateway.sanitize("text <span style='display:none'>x</span>", matter_id="m1")
    with pytest.raises(PrivacyBlockedError, match="unclassified long identifier"):
        gateway.sanitize("Reference ABCDEF1234567890XYZ", matter_id="m1")


def test_database_mapping_is_encrypted_and_matter_scoped(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'privacy.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Matter(reference="SYN-PRIV-1", title="Synthetic privacy", jurisdiction="India"))
        db.add(Matter(reference="SYN-PRIV-2", title="Synthetic privacy 2", jurisdiction="India"))
        db.commit()
        matters = db.query(Matter).order_by(Matter.reference).all()
        store = DatabaseMappingStore(db, SECRET)
        gateway = PrivacyGateway(SECRET, store=store)
        result = gateway.sanitize("PAN ABCDE1234F", matter_id=matters[0].id)
        db.commit()
        row = db.query(PrivacyPlaceholderMapping).one()
        assert "ABCDE1234F" not in row.encrypted_value
        assert row.placeholder in result.text
        assert gateway.restore(result.text, matter_id=matters[0].id) == "PAN ABCDE1234F"
        assert gateway.restore(result.text, matter_id=matters[1].id) == result.text
    engine.dispose()


@pytest.mark.parametrize(
    "operation",
    [
        Operation.EXTERNAL_INFERENCE,
        Operation.EXTERNAL_EMBEDDING,
        Operation.EXTERNAL_RERANKING,
        Operation.EXTERNAL_VISION,
        Operation.EXTERNAL_TRANSLATION,
    ],
)
@pytest.mark.parametrize(
    "category",
    [DataCategory.CONFIDENTIAL_CLIENT, DataCategory.RESTRICTED_FINANCIAL_IDENTITY],
)
def test_guard_denies_confidential_and_restricted_for_all_external_ai(
    operation: Operation, category: DataCategory
) -> None:
    decision = BlackCoatGuard().decide(operation, category)
    assert decision.allowed is False
    assert decision.code == "CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED"


def test_guard_requires_separate_approval_for_anonymized_external_use() -> None:
    guard = BlackCoatGuard()
    denied = guard.decide(Operation.EXTERNAL_INFERENCE, DataCategory.AUTHORIZED_ANONYMIZED)
    assert denied.allowed is False
    assert denied.code == "ANONYMIZED_EXTERNAL_APPROVAL_REQUIRED"
    allowed = guard.decide(
        Operation.EXTERNAL_INFERENCE,
        DataCategory.AUTHORIZED_ANONYMIZED,
        approved_anonymized_external=True,
    )
    assert allowed.allowed is True


def test_gateway_refuses_anonymized_without_approval() -> None:
    gateway = PrivacyGateway(SECRET)
    with pytest.raises(PrivacyBlockedError, match="ANONYMIZED_EXTERNAL_APPROVAL_REQUIRED"):
        gateway.external_decision(
            operation=Operation.EXTERNAL_INFERENCE,
            data_category=DataCategory.AUTHORIZED_ANONYMIZED,
            text="Synthetic anonymized text",
            matter_id="m1",
        )


def test_provider_refuses_confidential_before_network_and_sanitizes_synthetic() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [{"message": {"content": "safe"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1},
            },
        )

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_trial_mode=True,
    )
    provider = NvidiaNimProvider(settings, httpx.MockTransport(handler))
    with pytest.raises(ProviderPolicyError, match="CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED"):
        provider.generate(
            "Confidential PAN ABCDE1234F",
            data_category=DataCategory.CONFIDENTIAL_CLIENT,
            matter_id="m1",
        )
    assert calls == []

    result = provider.generate(
        "Synthetic fixture with fake PAN ABCDE1234F",
        data_category=DataCategory.SYNTHETIC,
        matter_id="m1",
    )
    assert result.sanitized is True
    assert "pan" in result.privacy_entities
    assert "ABCDE1234F" not in json.dumps(calls[0])
    assert "[PAN_" in calls[0]["messages"][0]["content"]


def test_provider_embedding_refusal_and_sanitized_request() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "data": [{"embedding": [0.1, 0.2, 0.3], "index": 0}],
                "usage": {"prompt_tokens": 3, "total_tokens": 3},
            },
        )

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_trial_mode=True,
    )
    provider = NvidiaNimProvider(settings, httpx.MockTransport(handler))
    with pytest.raises(ProviderPolicyError, match="CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED"):
        provider.embed(
            "Email owner@example.test",
            data_category=DataCategory.CONFIDENTIAL_CLIENT,
            matter_id="m1",
        )
    assert calls == []
    embedding = provider.embed(
        "Synthetic public sentence",
        input_type="query",
        data_category=DataCategory.SYNTHETIC,
        matter_id="m1",
    )
    assert embedding.dimensions == 3
    assert calls[0]["input_type"] == "query"
    assert calls[0]["input"] == ["Synthetic public sentence"]


def test_provider_vision_requires_image_attestation() -> None:
    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_trial_mode=True,
    )
    provider = NvidiaNimProvider(
        settings,
        httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    with pytest.raises(ProviderPolicyError, match="public or synthetic image attestation"):
        provider.generate_vision(
            "read this",
            "data:image/png;base64,AAAA",
            image_public_or_synthetic=False,
            matter_id="m1",
        )


def test_mixed_public_confidential_and_forged_categories_fail_closed() -> None:
    gateway = PrivacyGateway(SECRET)
    with pytest.raises(PrivacyBlockedError, match="public legal material contains identifying"):
        gateway.external_decision(
            operation=Operation.EXTERNAL_INFERENCE,
            data_category=DataCategory.PUBLIC_LEGAL,
            text="Public statute extract. Client PAN ABCDE1234F",
            matter_id="m1",
        )
    decision, sanitized = gateway.external_decision(
        operation=Operation.EXTERNAL_INFERENCE,
        data_category=DataCategory.SYNTHETIC,
        text="Synthetic fixture with PAN ABCDE1234F dated 12-04-2024 for Rs. 1,00,000",
        matter_id="m1",
    )
    assert decision.allowed is True
    assert sanitized is not None
    assert "[PAN_" in sanitized.text
    assert any("financial amounts" in note for note in sanitized.residual_notes)
    assert any("Unique dates" in note for note in sanitized.residual_notes)


@pytest.mark.parametrize(
    "text",
    [
        "PAN abcde1234f",
        "PAN ABCDE 1234 F",
        "GSTIN 27 abcde 1234 f 1z5",
    ],
)
def test_lowercase_and_separator_identifier_formats_are_detected(text: str) -> None:
    gateway = PrivacyGateway(SECRET)
    result = gateway.sanitize(text, matter_id="m1")
    assert result.entities
    assert "abcdef1234f" not in result.text.casefold()
    assert "abcde" not in result.text.casefold()


def test_unicode_normalized_identifiers_fail_closed() -> None:
    gateway = PrivacyGateway(SECRET)
    with pytest.raises(PrivacyBlockedError, match="Unicode-normalized text"):
        gateway.sanitize(
            "PAN \uff21\uff22\uff23\uff24\uff25\uff11\uff12\uff13\uff14\uff26", matter_id="m1"
        )


def test_cross_matter_placeholder_and_wrong_key_are_rejected(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'privacy-strict.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        first = Matter(reference="SYN-STRICT-1", title="Synthetic", jurisdiction="India")
        second = Matter(reference="SYN-STRICT-2", title="Synthetic", jurisdiction="India")
        db.add_all([first, second])
        db.commit()
        store = DatabaseMappingStore(db, SECRET)
        gateway = PrivacyGateway(SECRET, store=store)
        sanitized = gateway.sanitize("PAN ABCDE1234F", matter_id=first.id)
        db.commit()
        with pytest.raises(PrivacyBlockedError, match="not owned by this matter"):
            gateway.restore(sanitized.text, matter_id=second.id, strict=True)
        wrong_key = DatabaseMappingStore(db, "another-synthetic-secret-key")
        with pytest.raises(Exception, match="cannot be decrypted"):
            wrong_key.restore(first.id, sanitized.text.strip("PAN ").strip())
        with pytest.raises(Exception):  # noqa: B017 - constructor rejects short key
            PrivacyGateway("short")
        with pytest.raises(Exception):  # noqa: B017
            gateway.sanitize("text", matter_id="")
    engine.dispose()


def test_vision_rejects_metadata_active_content_and_non_trial_category() -> None:
    import base64

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_trial_mode=True,
    )
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    provider = NvidiaNimProvider(settings, httpx.MockTransport(handler))
    with_exif = base64.b64encode(b"Exif" + b"\x00" * 16).decode("ascii")
    with pytest.raises(ProviderPolicyError, match="embedded metadata"):
        provider.generate_vision(
            "Read the synthetic image",
            f"data:image/jpeg;base64,{with_exif}",
            image_public_or_synthetic=True,
            data_category=DataCategory.SYNTHETIC,
            matter_id="m1",
        )
    with_svg = base64.b64encode(b"<svg><text>secret</text></svg>").decode("ascii")
    with pytest.raises(ProviderPolicyError, match="active markup|base64"):
        provider.generate_vision(
            "Read the synthetic image",
            f"data:image/png;base64,{with_svg}",
            image_public_or_synthetic=True,
            data_category=DataCategory.SYNTHETIC,
            matter_id="m1",
        )
    with pytest.raises(ProviderPolicyError, match="only permits public or synthetic"):
        provider.generate_vision(
            "Read the synthetic image",
            "data:image/png;base64,AAAA",
            image_public_or_synthetic=True,
            data_category=DataCategory.AUTHORIZED_ANONYMIZED,
            matter_id="m1",
            approved_anonymized_external=True,
        )
    assert calls["count"] == 0


def test_translation_and_embedding_external_refusal_never_open_network() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500)

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_trial_mode=True,
    )
    provider = NvidiaNimProvider(settings, httpx.MockTransport(handler))
    with pytest.raises(ProviderPolicyError, match="CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED"):
        provider.generate(
            "GSTIN 27ABCDE1234F1Z5 confidential client notice",
            data_category=DataCategory.CONFIDENTIAL_CLIENT,
            matter_id="m1",
            purpose="translation",
        )
    with pytest.raises(ProviderPolicyError, match="CONFIDENTIAL_EXTERNAL_INFERENCE_DENIED"):
        provider.embed(
            "Confidential bank account 123456789012",
            data_category=DataCategory.RESTRICTED_FINANCIAL_IDENTITY,
            matter_id="m1",
        )
    assert calls["count"] == 0


def test_errors_do_not_echo_secret_values_or_raw_identifiers() -> None:
    gateway = PrivacyGateway(SECRET)
    raw_pan = "ABCDE1234F"
    with pytest.raises(PrivacyBlockedError) as hidden_error:
        gateway.sanitize(f"hidden<!-- {raw_pan} -->", matter_id="m1")
    assert raw_pan not in str(hidden_error.value)
    with pytest.raises(PrivacyBlockedError) as unicode_error:
        gateway.sanitize(
            "PAN \uff21\uff22\uff23\uff24\uff25\uff11\uff12\uff13\uff14\uff26", matter_id="m1"
        )
    assert "ABCDE" not in str(unicode_error.value)


def test_approved_matter_classification_requires_authorised_owner_and_audit(
    tmp_path: Path,
) -> None:
    from collections.abc import Generator

    from blackcoat.database import get_db
    from blackcoat.main import app
    from blackcoat.models import AuditEvent, MatterMembership, User
    from blackcoat.security import hash_password
    from fastapi.testclient import TestClient

    engine = create_engine(f"sqlite:///{tmp_path / 'classification.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as db:
        owner = User(
            email="owner-class@example.test",
            display_name="Owner",
            password_hash=hash_password("classification-test-pass"),
            role="staff",
        )
        contributor = User(
            email="contrib-class@example.test",
            display_name="Contributor",
            password_hash=hash_password("classification-test-pass"),
            role="staff",
        )
        matter = Matter(reference="CLS-1", title="Classification matter", jurisdiction="India")
        db.add_all([owner, contributor, matter])
        db.flush()
        db.add_all(
            [
                MatterMembership(
                    matter_id=matter.id,
                    user_id=owner.id,
                    matter_role="owner",
                    professional_authority=True,
                ),
                MatterMembership(
                    matter_id=matter.id,
                    user_id=contributor.id,
                    matter_role="contributor",
                    professional_authority=False,
                ),
            ]
        )
        db.commit()
        matter_id = matter.id

    def override_db() -> Generator:
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    try:
        owner_client = TestClient(app)
        login = owner_client.post(
            "/api/v1/auth/login",
            json={"email": "owner-class@example.test", "password": "classification-test-pass"},
        )
        assert login.status_code == 200
        csrf = owner_client.cookies.get("blackcoat_csrf")
        headers = {"X-CSRF-Token": csrf or ""}
        payload = {
            "classification": "synthetic_evaluation",
            "basis": "Synthetic evaluation workspace with no client data.",
            "attestation": "I confirm this matter contains only synthetic data.",
        }
        approved = owner_client.post(
            f"/api/v1/matters/{matter_id}/privacy-classification",
            json=payload,
            headers=headers,
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["data_classification"] == "synthetic_evaluation"
        assert approved.json()["data_classification_approved"] is True

        contributor_client = TestClient(app)
        login2 = contributor_client.post(
            "/api/v1/auth/login",
            json={
                "email": "contrib-class@example.test",
                "password": "classification-test-pass",
            },
        )
        assert login2.status_code == 200
        csrf2 = contributor_client.cookies.get("blackcoat_csrf")
        denied = contributor_client.post(
            f"/api/v1/matters/{matter_id}/privacy-classification",
            json=payload,
            headers={"X-CSRF-Token": csrf2 or ""},
        )
        assert denied.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
    with Session() as db:
        events = db.query(AuditEvent).filter(AuditEvent.matter_id == matter_id).all()
        assert any(event.event_type == "matter.privacy_classification_approved" for event in events)
        stored = db.get(Matter, matter_id)
        assert stored is not None and stored.data_classification_approved_by_id is not None
    engine.dispose()
