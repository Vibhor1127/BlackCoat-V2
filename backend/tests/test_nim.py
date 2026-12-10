import httpx
import pytest
from pydantic import SecretStr

from blackcoat.config import Settings
from blackcoat.nim import NvidiaNimProvider, ProviderContractError, ProviderDisabledError


def test_provider_is_disabled_without_credentials() -> None:
    provider = NvidiaNimProvider(Settings(environment="test"))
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
