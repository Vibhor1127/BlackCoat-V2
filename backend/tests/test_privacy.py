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
