"""NVIDIA NIM provider adapter with an explicit disabled state."""

from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings


class ProviderDisabledError(RuntimeError):
    pass


class ProviderContractError(RuntimeError):
    pass


@dataclass(frozen=True)
class Generation:
    text: str
    model: str


class NvidiaNimProvider:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self._settings.ai_enabled

    def generate(self, prompt: str) -> Generation:
        if not self.enabled:
            raise ProviderDisabledError(
                "NVIDIA NIM is disabled until model and credentials are set"
            )
        if not prompt.strip():
            raise ValueError("prompt must not be empty")
        key = self._settings.nim_api_key
        model = self._settings.nim_model
        if key is None or model is None:
            raise ProviderDisabledError("NVIDIA NIM configuration is incomplete")
        with httpx.Client(
            base_url=self._settings.nim_base_url,
            timeout=self._settings.nim_timeout_seconds,
            transport=self._transport,
            headers={"Authorization": f"Bearer {key.get_secret_value()}"},
        ) as client:
            response = client.post(
                "/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                },
            )
        response.raise_for_status()
        return self._parse_response(response.json(), model)

    @staticmethod
    def _parse_response(payload: dict[str, Any], requested_model: str) -> Generation:
        try:
            content = payload["choices"][0]["message"]["content"]
            model = payload.get("model", requested_model)
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderContractError("NIM response did not match the expected contract") from exc
        if not isinstance(content, str) or not content.strip() or not isinstance(model, str):
            raise ProviderContractError("NIM response contained invalid generation fields")
        return Generation(content, model)
