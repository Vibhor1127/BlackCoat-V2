import httpx
import pytest
from blackcoat.config import Settings
from blackcoat.nim import (
    NvidiaNimProvider,
    ProviderBudgetError,
    ProviderContractError,
    ProviderDisabledError,
    ProviderUnavailableError,
)
from pydantic import SecretStr


def test_provider_is_disabled_without_credentials() -> None:
    provider = NvidiaNimProvider(Settings(_env_file=None, environment="test"))
    assert provider.enabled is False
    with pytest.raises(ProviderDisabledError):
        provider.generate("Research a synthetic legal issue")


def test_provider_contract_with_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [{"message": {"content": "Mocked evidence-grounded result"}}],
            },
        )

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
    )
    result = NvidiaNimProvider(settings, httpx.MockTransport(handler)).generate("Synthetic query")
    assert result.text == "Mocked evidence-grounded result"
    assert result.model == "test-model"


def test_provider_rejects_malformed_contract() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": []}))
    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
    )
    with pytest.raises(ProviderContractError):
        NvidiaNimProvider(settings, transport).generate("Synthetic query")


def test_health_reports_readiness_without_network_calls() -> None:
    provider = NvidiaNimProvider(Settings(_env_file=None, environment="test"))
    health = provider.health()
    assert health["enabled"] is False
    assert health["ready_for_live_inference"] is False
    assert health["state"] == "disabled_pending_authorization"
    assert health["catalog_status"] is None
    assert health["checks"]["api_key_present"] is False
    assert health["semantic_retrieval_verified"] is False

    configured = NvidiaNimProvider(
        Settings(
            environment="test",
            nim_api_key=SecretStr("test-key"),
            nim_model="nvidia/nv-embedqa-e5-v5",
            nim_model_revision="1.0",
        )
    )
    health = configured.health()
    assert health["catalog_status"] == "catalog_verified"
    assert health["embedding_dimension"] == 1024
    assert health["model_revision"] == "1.0"
    assert health["ready_for_live_inference"] is False
    assert health["checks"]["catalog_verified"] is True
    assert health["checks"]["model_approved"] is False
    assert health["checks"]["revision_recorded"] is True


def test_rate_limit_retry_is_bounded_and_then_succeeds() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "busy"})
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [{"message": {"content": "After retry"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 3},
            },
        )

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_max_retries=2,
        nim_retry_backoff_seconds=0,
    )
    result = NvidiaNimProvider(settings, httpx.MockTransport(handler)).generate("query")
    assert result.text == "After retry"
    assert calls["count"] == 2
    assert result.prompt_tokens == 3
    assert result.completion_tokens == 3


def test_exhausted_rate_limit_is_reported() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(429, json={"error": "busy"}))
    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_max_retries=1,
        nim_retry_backoff_seconds=0,
    )
    with pytest.raises(ProviderUnavailableError):
        NvidiaNimProvider(settings, transport).generate("query")


def test_budgets_and_unknown_models_fail_closed() -> None:
    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_max_prompt_chars=5,
    )
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    with pytest.raises(ProviderBudgetError):
        NvidiaNimProvider(settings, transport).generate("too long")

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="unlisted/model",
    )
    with pytest.raises(ProviderDisabledError):
        NvidiaNimProvider(settings).generate("query")


def test_output_usage_budget_is_enforced() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [{"message": {"content": "answer"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 99},
            },
        )
    )
    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_max_output_tokens=10,
    )
    with pytest.raises(ProviderContractError):
        NvidiaNimProvider(settings, transport).generate("query")


def test_timeout_retries_are_bounded_and_error_does_not_echo_key() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ReadTimeout("synthetic timeout")

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-secret-key-not-for-output"),
        nim_model="test-model",
        nim_max_retries=2,
        nim_retry_backoff_seconds=0,
        nim_trial_mode=True,
    )
    provider = NvidiaNimProvider(settings, httpx.MockTransport(handler))
    with pytest.raises(ProviderUnavailableError) as error:
        provider.generate("Synthetic timeout test")
    assert calls["count"] == 3
    assert "test-secret-key-not-for-output" not in str(error.value)
    assert error.value.__cause__ is not None
    assert "test-secret-key-not-for-output" not in str(error.value.__cause__)


def test_provider_5xx_is_bounded_and_4xx_contract_error_is_clear() -> None:
    calls = {"count": 0}

    def unavailable(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503, json={"error": "temporary"})

    settings = Settings(
        environment="test",
        nim_api_key=SecretStr("test-key"),
        nim_model="test-model",
        nim_max_retries=1,
        nim_retry_backoff_seconds=0,
        nim_trial_mode=True,
    )
    provider = NvidiaNimProvider(settings, httpx.MockTransport(unavailable))
    with pytest.raises(ProviderUnavailableError, match="HTTP 503"):
        provider.generate("Synthetic unavailable test")
    assert calls["count"] == 2

    bad_request = NvidiaNimProvider(
        settings,
        httpx.MockTransport(lambda request: httpx.Response(400, json={"error": "bad"})),
    )
    with pytest.raises(ProviderContractError, match="HTTP 400"):
        bad_request.generate("Synthetic bad request test")
