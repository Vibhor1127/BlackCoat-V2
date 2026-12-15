"""NVIDIA NIM provider adapter with a fail-closed readiness contract.

Live inference stays disabled until an approved model, an environment key and a
measured evaluation exist. Mock transports exercise the provider contract only.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from .config import Settings
from .nim_models import REGISTRY, ModelUnavailableError, require_enabled


class ProviderDisabledError(RuntimeError):
    pass


class ProviderContractError(RuntimeError):
    pass


class ProviderUnavailableError(RuntimeError):
    pass


class ProviderBudgetError(RuntimeError):
    pass


@dataclass(frozen=True)
class Generation:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: Decimal = Decimal("0")


def _estimated_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


class NvidiaNimProvider:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self._settings.ai_enabled

    def _mock_contract_allowed(self) -> bool:
        return self._settings.environment == "test" and self._transport is not None

    def health(self) -> dict[str, Any]:
        """Report readiness without making a network call."""
        model = self._settings.nim_model
        catalog = REGISTRY.get(model) if model else None
        checks = {
            "api_key_present": self._settings.nim_api_key is not None,
            "model_configured": bool(model),
            "catalog_verified": catalog is not None,
            "model_approved": bool(catalog and catalog.status == "approved" and catalog.enabled),
            "revision_recorded": bool(self._settings.nim_model_revision.strip()),
            "mock_contract_only": not self.enabled,
        }
        ready = all(
            checks[key]
            for key in ("api_key_present", "model_configured", "catalog_verified", "model_approved")
        )
        return {
            "enabled": self.enabled,
            "ready_for_live_inference": ready and self.enabled,
            "state": "ready" if ready and self.enabled else "disabled_pending_authorization",
            "model": model,
            "model_revision": self._settings.nim_model_revision,
            "catalog_status": catalog.status if catalog else None,
            "embedding_dimension": catalog.embedding_dimension if catalog else None,
            "timeout_seconds": self._settings.nim_timeout_seconds,
            "max_retries": self._settings.nim_max_retries,
            "input_token_budget": self._settings.nim_input_token_budget,
            "max_output_tokens": self._settings.nim_max_output_tokens,
            "request_cost_budget_usd": str(self._settings.nim_request_cost_budget_usd),
            "checks": checks,
            "semantic_retrieval_verified": False,
            "generation_verified": False,
        }

    def _prepare(self, prompt: str) -> tuple[str, str, int]:
        if not prompt.strip():
            raise ValueError("prompt must not be empty")
        key = self._settings.nim_api_key
        model = self._settings.nim_model
        if key is None or model is None:
            raise ProviderDisabledError("NVIDIA NIM configuration is incomplete")
        if not self._mock_contract_allowed():
            try:
                require_enabled(model)
            except ModelUnavailableError as exc:
                raise ProviderDisabledError(str(exc)) from exc
        if len(prompt) > self._settings.nim_max_prompt_chars:
            raise ProviderBudgetError("Prompt exceeds the configured character budget")
        prompt_tokens = _estimated_tokens(prompt)
        if prompt_tokens > self._settings.nim_input_token_budget:
            raise ProviderBudgetError("Prompt exceeds the configured input token budget")
        estimated_max_cost = (
            Decimal(prompt_tokens) / Decimal(1000) * self._settings.nim_input_cost_per_1k_usd
            + Decimal(self._settings.nim_max_output_tokens)
            / Decimal(1000)
            * self._settings.nim_output_cost_per_1k_usd
        )
        if estimated_max_cost > self._settings.nim_request_cost_budget_usd:
            raise ProviderBudgetError("Estimated request cost exceeds the configured budget")
        return key.get_secret_value(), model, prompt_tokens

    def generate(self, prompt: str) -> Generation:
        if not self.enabled:
            raise ProviderDisabledError(
                "NVIDIA NIM is disabled until model and credentials are set"
            )
        key, model, prompt_tokens = self._prepare(prompt)
        with httpx.Client(
            base_url=self._settings.nim_base_url,
            timeout=self._settings.nim_timeout_seconds,
            transport=self._transport,
            headers={"Authorization": f"Bearer {key}"},
        ) as client:
            response = self._post_with_retries(client, prompt, model)
        return self._parse_response(
            response,
            model,
            prompt_tokens=prompt_tokens,
        )

    def _post_with_retries(self, client: httpx.Client, prompt: str, model: str) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(self._settings.nim_max_retries + 1):
            try:
                response = client.post(
                    "/chat/completions",
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0,
                        "max_tokens": self._settings.nim_max_output_tokens,
                    },
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt >= self._settings.nim_max_retries:
                    raise ProviderUnavailableError("NVIDIA NIM request failed") from exc
                self._sleep(attempt, None)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                last_error = ProviderUnavailableError(
                    f"NVIDIA NIM returned HTTP {response.status_code}"
                )
                if attempt >= self._settings.nim_max_retries:
                    raise last_error
                self._sleep(attempt, response.headers.get("Retry-After"))
                continue
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise ProviderContractError(
                    f"NVIDIA NIM rejected the request with HTTP {response.status_code}"
                ) from exc
            return response
        raise ProviderUnavailableError("NVIDIA NIM request failed") from last_error

    def _sleep(self, attempt: int, retry_after: str | None) -> None:
        delay = min(
            self._settings.nim_retry_backoff_seconds * (2**attempt),
            4.0,
        )
        if retry_after:
            try:
                delay = min(float(retry_after), 4.0)
            except ValueError:
                pass
        if delay > 0:
            time.sleep(delay)

    def _parse_response(
        self, response: httpx.Response, requested_model: str, *, prompt_tokens: int = 0
    ) -> Generation:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderContractError("NIM response was not valid JSON") from exc
        try:
            content = payload["choices"][0]["message"]["content"]
            model = payload.get("model", requested_model)
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderContractError("NIM response did not match the expected contract") from exc
        if not isinstance(content, str) or not content.strip() or not isinstance(model, str):
            raise ProviderContractError("NIM response contained invalid generation fields")
        usage = payload.get("usage", {})
        if not isinstance(usage, dict):
            raise ProviderContractError("NIM usage field is malformed")
        completion_tokens = usage.get("completion_tokens")
        usage_prompt_tokens = usage.get("prompt_tokens")
        if completion_tokens is not None and (
            not isinstance(completion_tokens, int) or completion_tokens < 0
        ):
            raise ProviderContractError("NIM completion token usage is invalid")
        if usage_prompt_tokens is not None and (
            not isinstance(usage_prompt_tokens, int) or usage_prompt_tokens < 0
        ):
            raise ProviderContractError("NIM prompt token usage is invalid")
        actual_prompt_tokens = usage_prompt_tokens or prompt_tokens
        actual_completion_tokens = (
            completion_tokens if completion_tokens is not None else _estimated_tokens(content)
        )
        if actual_completion_tokens > self._settings.nim_max_output_tokens:
            raise ProviderContractError("NIM response exceeded the output token budget")
        if actual_prompt_tokens > self._settings.nim_input_token_budget:
            raise ProviderContractError("NIM usage exceeded the input token budget")
        cost = (
            Decimal(actual_prompt_tokens) / Decimal(1000) * self._settings.nim_input_cost_per_1k_usd
            + Decimal(actual_completion_tokens)
            / Decimal(1000)
            * self._settings.nim_output_cost_per_1k_usd
        )
        return Generation(
            text=content,
            model=model,
            prompt_tokens=actual_prompt_tokens,
            completion_tokens=actual_completion_tokens,
            estimated_cost_usd=cost,
        )
