"""NVIDIA NIM provider adapter with Guard, privacy gateway and bounded budgets.

Every external call passes the deterministic BlackCoat Guard and privacy gateway
before any network request. Public and synthetic data may use the guarded
development trial with live-verified models. Confidential and restricted data
are refused before the HTTP client is opened. No key is printed or logged.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from .config import Settings
from .guard import DataCategory, Operation
from .nim_models import (
    REGISTRY,
    ModelUnavailableError,
    require_enabled,
    require_trial_usable,
    route_for,
)
from .privacy import PrivacyBlockedError, PrivacyGateway


class ProviderDisabledError(RuntimeError):
    pass


class ProviderPolicyError(ProviderDisabledError):
    """Guard or privacy gateway refused the request before any network call."""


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
    requested_model: str = ""
    returned_model: str = ""
    reasoning_tokens: int = 0
    latency_ms: float = 0.0
    data_category: str = "synthetic"
    sanitized: bool = False
    privacy_entities: tuple[str, ...] = ()


@dataclass(frozen=True)
class EmbeddingGeneration:
    vector: tuple[float, ...]
    model: str
    requested_model: str
    dimensions: int
    prompt_tokens: int
    total_tokens: int
    latency_ms: float
    estimated_cost_usd: Decimal = Decimal("0")
    sanitized: bool = False
    privacy_entities: tuple[str, ...] = ()


def _estimated_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def derive_privacy_secret(settings: Settings) -> str:
    """Return the server-side local privacy secret without exposing the API key."""
    key = (
        settings.privacy_mapping_key.get_secret_value()
        if settings.privacy_mapping_key is not None
        else None
    )
    if key:
        return key
    if settings.nim_api_key is not None:
        # Domain-separated local derivation. This secret is never sent to
        # NVIDIA; only the Authorization key itself is sent to the API.
        return hashlib.sha256(
            ("blackcoat-local-privacy|" + settings.nim_api_key.get_secret_value()).encode()
        ).hexdigest()
    return hashlib.sha256(b"blackcoat-disabled-provider").hexdigest()


class NvidiaNimProvider:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
        *,
        privacy_gateway: PrivacyGateway | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._privacy = privacy_gateway or self._build_privacy_gateway(settings)

    @staticmethod
    def _build_privacy_gateway(settings: Settings) -> PrivacyGateway:
        return PrivacyGateway(derive_privacy_secret(settings))

    @property
    def enabled(self) -> bool:
        return self._settings.ai_enabled

    def _mock_contract_allowed(self) -> bool:
        return self._settings.environment == "test" and self._transport is not None

    def _trial_active(self) -> bool:
        return self._settings.nim_trial_mode and self._settings.environment == "development"

    def _configured_model(self, task: str = "legal_document_intelligence") -> str | None:
        configured = (self._settings.nim_model or "").strip()
        if configured:
            return configured
        if self._trial_active():
            return route_for(task)
        return None

    def health(self) -> dict[str, Any]:
        """Report readiness without making a network call."""
        model = self._configured_model()
        catalog = REGISTRY.get(model) if model else None
        trial = self._trial_active()
        live_model = bool(
            trial
            and catalog is not None
            and catalog.status in {"live_verified", "benchmarked", "approved"}
        )
        checks = {
            "api_key_present": self._settings.nim_api_key is not None,
            "model_configured": bool(model),
            "catalog_verified": catalog is not None,
            "model_approved": bool(catalog and catalog.status == "approved" and catalog.enabled),
            "trial_model_available": live_model,
            "revision_recorded": bool(
                self._settings.nim_model_revision.strip()
                or (catalog and catalog.status == "approved")
            ),
            "trial_mode": trial,
            "mock_contract_only": not (live_model or self.enabled),
        }
        ready = all(
            checks[key] for key in ("api_key_present", "model_configured", "catalog_verified")
        ) and (checks["model_approved"] or live_model)
        return {
            "enabled": self.enabled,
            "ready_for_live_inference": ready and self.enabled,
            "state": "ready" if ready and self.enabled else "disabled_pending_authorization",
            "model": model,
            "model_revision": self._settings.nim_model_revision
            or (catalog.notes if catalog else ""),
            "catalog_status": catalog.status if catalog else None,
            "embedding_dimension": catalog.embedding_dimension if catalog else None,
            "timeout_seconds": self._settings.nim_timeout_seconds,
            "max_retries": self._settings.nim_max_retries,
            "input_token_budget": self._settings.nim_input_token_budget,
            "max_output_tokens": self._settings.nim_max_output_tokens,
            "request_cost_budget_usd": str(self._settings.nim_request_cost_budget_usd),
            "checks": checks,
            "semantic_retrieval_verified": False,
            "generation_verified": bool(live_model),
            "trial_data_scope": ["public_legal", "synthetic"],
            "confidential_external_calls": "denied_by_guard",
        }

    def _privacy_payload(
        self,
        *,
        text: str,
        operation: Operation,
        data_category: DataCategory,
        matter_id: str,
        approved_anonymized_external: bool,
    ) -> tuple[str, bool, tuple[str, ...]]:
        try:
            _, sanitized = self._privacy.external_decision(
                operation=operation,
                data_category=data_category,
                text=text,
                matter_id=matter_id,
                approved_anonymized_external=approved_anonymized_external,
            )
        except PrivacyBlockedError as exc:
            raise ProviderPolicyError(str(exc)) from exc
        if sanitized is None:
            raise ProviderPolicyError("privacy gateway returned no sanitized payload")
        kinds = tuple(sorted({str(row["kind"]) for row in sanitized.entities}))
        return sanitized.text, bool(sanitized.entities), kinds

    def _check_model(self, model: str, task: str) -> None:
        if self._mock_contract_allowed():
            return
        try:
            if self._trial_active():
                require_trial_usable(model)
            else:
                require_enabled(model)
        except ModelUnavailableError as exc:
            raise ProviderDisabledError(str(exc)) from exc

    def _prepare(
        self,
        prompt: str,
        *,
        task: str,
        model_key: str | None = None,
        data_category: DataCategory = DataCategory.SYNTHETIC,
        matter_id: str = "external-call",
        operation: Operation = Operation.EXTERNAL_INFERENCE,
        approved_anonymized_external: bool = False,
    ) -> tuple[str, str, int, str, bool, tuple[str, ...]]:
        if not prompt.strip():
            raise ValueError("prompt must not be empty")
        sanitized_prompt, was_sanitized, privacy_kinds = self._privacy_payload(
            text=prompt,
            operation=operation,
            data_category=data_category,
            matter_id=matter_id,
            approved_anonymized_external=approved_anonymized_external,
        )
        key = self._settings.nim_api_key
        model = model_key or self._configured_model(task)
        if key is None or model is None:
            raise ProviderDisabledError("NVIDIA NIM configuration is incomplete")
        self._check_model(model, task)
        if len(sanitized_prompt) > self._settings.nim_max_prompt_chars:
            raise ProviderBudgetError("Prompt exceeds the configured character budget")
        prompt_tokens = _estimated_tokens(sanitized_prompt)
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
        return (
            key.get_secret_value(),
            model,
            prompt_tokens,
            sanitized_prompt,
            was_sanitized,
            privacy_kinds,
        )

    def _client(self, key: str) -> httpx.Client:
        return httpx.Client(
            base_url=self._settings.nim_base_url,
            timeout=self._settings.nim_timeout_seconds,
            transport=self._transport,
            headers={"Authorization": f"Bearer {key}"},
        )

    def generate(
        self,
        prompt: str,
        *,
        data_category: DataCategory = DataCategory.SYNTHETIC,
        matter_id: str = "external-call",
        task: str = "legal_document_intelligence",
        model_key: str | None = None,
        reasoning_effort: str | None = None,
        response_format: dict[str, Any] | None = None,
        max_tokens: int | None = None,
        purpose: str = "inference",
        approved_anonymized_external: bool = False,
    ) -> Generation:
        if not self.enabled:
            raise ProviderDisabledError(
                "NVIDIA NIM is disabled until model and credentials are set"
            )
        operation = {
            "translation": Operation.EXTERNAL_TRANSLATION,
            "vision": Operation.EXTERNAL_VISION,
        }.get(purpose, Operation.EXTERNAL_INFERENCE)
        key, model, prompt_tokens, safe_prompt, sanitized, kinds = self._prepare(
            prompt,
            task=task,
            model_key=model_key,
            data_category=data_category,
            matter_id=matter_id,
            operation=operation,
            approved_anonymized_external=approved_anonymized_external,
        )
        output_budget = min(
            max_tokens or self._settings.nim_max_output_tokens, self._settings.nim_max_output_tokens
        )
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": safe_prompt}],
            "temperature": 0,
            "max_tokens": output_budget,
        }
        if reasoning_effort is not None:
            body["reasoning_effort"] = reasoning_effort
        if response_format is not None:
            body["response_format"] = response_format
        started = time.perf_counter()
        with self._client(key) as client:
            response = self._post_with_retries(client, "/chat/completions", body)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        generation = self._parse_response(
            response,
            model,
            prompt_tokens=prompt_tokens,
            data_category=data_category,
        )
        return Generation(
            text=generation.text,
            model=generation.model,
            prompt_tokens=generation.prompt_tokens,
            completion_tokens=generation.completion_tokens,
            estimated_cost_usd=generation.estimated_cost_usd,
            requested_model=model,
            returned_model=generation.model,
            reasoning_tokens=generation.reasoning_tokens,
            latency_ms=latency_ms,
            data_category=data_category.value,
            sanitized=sanitized,
            privacy_entities=kinds,
        )

    def generate_vision(
        self,
        prompt: str,
        image_data_url: str,
        *,
        image_public_or_synthetic: bool,
        data_category: DataCategory = DataCategory.SYNTHETIC,
        matter_id: str = "external-call",
        model_key: str | None = None,
        reasoning_effort: str = "none",
        max_tokens: int = 32,
        approved_anonymized_external: bool = False,
    ) -> Generation:
        """Vision is allowed only for public/synthetic images in the trial."""
        if not self.enabled:
            raise ProviderDisabledError("NVIDIA NIM is disabled")
        if not image_public_or_synthetic:
            raise ProviderPolicyError(
                "vision requires public or synthetic image attestation; "
                "confidential document images are denied locally"
            )
        if data_category not in {
            DataCategory.SYNTHETIC,
            DataCategory.PUBLIC_LEGAL,
        }:
            raise ProviderPolicyError(
                "vision only permits public or synthetic data categories in the trial"
            )
        allowed_prefixes = (
            "data:image/png;base64,",
            "data:image/jpeg;base64,",
            "data:image/webp;base64,",
        )
        if not image_data_url.startswith(allowed_prefixes):
            raise ProviderPolicyError(
                "vision input must be a local base64 PNG, JPEG or WebP data URL; "
                "remote URLs, SVG and active content are denied"
            )
        try:
            raw_image = base64.b64decode(image_data_url.split(",", 1)[1], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ProviderPolicyError("vision image data URL is not valid base64") from exc
        if raw_image.startswith(b"<svg") or b"<!--" in raw_image:
            raise ProviderPolicyError("vision image contains active markup; external call denied")
        if (
            b"Exif" in raw_image
            or b"<x:xmpmeta" in raw_image
            or b"http://ns.adobe.com/xap" in raw_image
        ):
            raise ProviderPolicyError(
                "vision image contains embedded metadata; strip metadata before external use"
            )
        operation = Operation.EXTERNAL_VISION
        key, model, prompt_tokens, safe_prompt, sanitized, kinds = self._prepare(
            prompt,
            task="vision",
            model_key=model_key,
            data_category=data_category,
            matter_id=matter_id,
            operation=operation,
            approved_anonymized_external=approved_anonymized_external,
        )
        if "image_url" not in (REGISTRY.get(model).capabilities if model in REGISTRY else ()):
            raise ProviderPolicyError(f"model {model} does not support image input")
        body = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": safe_prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": image_data_url, "detail": "low"},
                        },
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": min(max_tokens, self._settings.nim_max_output_tokens),
            "reasoning_effort": reasoning_effort,
        }
        started = time.perf_counter()
        with self._client(key) as client:
            response = self._post_with_retries(client, "/chat/completions", body)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        parsed = self._parse_response(
            response, model, prompt_tokens=prompt_tokens, data_category=data_category
        )
        return Generation(
            text=parsed.text,
            model=parsed.model,
            prompt_tokens=parsed.prompt_tokens,
            completion_tokens=parsed.completion_tokens,
            estimated_cost_usd=parsed.estimated_cost_usd,
            requested_model=model,
            returned_model=parsed.model,
            reasoning_tokens=parsed.reasoning_tokens,
            latency_ms=latency_ms,
            data_category=data_category.value,
            sanitized=sanitized,
            privacy_entities=kinds,
        )

    def embed(
        self,
        text: str,
        *,
        input_type: str = "query",
        data_category: DataCategory = DataCategory.PUBLIC_LEGAL,
        matter_id: str = "external-call",
        model_key: str | None = None,
        approved_anonymized_external: bool = False,
    ) -> EmbeddingGeneration:
        if not self.enabled:
            raise ProviderDisabledError("NVIDIA NIM is disabled")
        if input_type not in {"query", "passage"}:
            raise ValueError("input_type must be query or passage")
        key, model, prompt_tokens, safe_text, sanitized, kinds = self._prepare(
            text,
            task="embedding",
            model_key=model_key,
            data_category=data_category,
            matter_id=matter_id,
            operation=Operation.EXTERNAL_EMBEDDING,
            approved_anonymized_external=approved_anonymized_external,
        )
        body = {
            "model": model,
            "input": [safe_text],
            "input_type": input_type,
            "encoding_format": "float",
            "truncate": "NONE",
        }
        started = time.perf_counter()
        with self._client(key) as client:
            response = self._post_with_retries(client, "/embeddings", body)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderContractError("NIM embedding response was not valid JSON") from exc
        try:
            data = payload["data"]
            vector = data[0]["embedding"]
            returned_model = payload.get("model", model)
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderContractError(
                "NIM embedding response did not match the contract"
            ) from exc
        if (
            not isinstance(vector, list)
            or not vector
            or not all(isinstance(value, (int, float)) for value in vector)
        ):
            raise ProviderContractError("NIM embedding vector is malformed")
        catalog = REGISTRY.get(model)
        if catalog and catalog.embedding_dimension and len(vector) != catalog.embedding_dimension:
            raise ProviderContractError(
                f"embedding dimension {len(vector)} does not match registered "
                f"{catalog.embedding_dimension}"
            )
        usage = payload.get("usage", {}) if isinstance(payload.get("usage"), dict) else {}
        reported_prompt = usage.get("prompt_tokens")
        total_tokens = usage.get("total_tokens")
        prompt_actual = reported_prompt if isinstance(reported_prompt, int) else prompt_tokens
        total_actual = total_tokens if isinstance(total_tokens, int) else prompt_actual
        return EmbeddingGeneration(
            vector=tuple(float(value) for value in vector),
            model=str(returned_model),
            requested_model=model,
            dimensions=len(vector),
            prompt_tokens=prompt_actual,
            total_tokens=total_actual,
            latency_ms=latency_ms,
            sanitized=sanitized,
            privacy_entities=kinds,
        )

    def _post_with_retries(
        self, client: httpx.Client, path: str, body: dict[str, Any]
    ) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(self._settings.nim_max_retries + 1):
            try:
                response = client.post(path, json=body)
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
        self,
        response: httpx.Response,
        requested_model: str,
        *,
        prompt_tokens: int = 0,
        data_category: DataCategory = DataCategory.SYNTHETIC,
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
        details = usage.get("completion_tokens_details")
        reasoning_tokens = 0
        if isinstance(details, dict) and isinstance(details.get("reasoning_tokens"), int):
            reasoning_tokens = details["reasoning_tokens"]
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
            requested_model=requested_model,
            returned_model=model,
            reasoning_tokens=reasoning_tokens,
            data_category=data_category.value,
        )
