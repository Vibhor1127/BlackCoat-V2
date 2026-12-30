"""Bounded live verification of NVIDIA NIM capabilities with synthetic data only.

Usage:
    ./.venv/Scripts/python.exe scripts/verify_nim_capabilities.py --confirm-live

The script reads the server-side key from BLACKCOAT_NIM_API_KEY (.env) or the
NVIDIA_API_KEY process environment variable. It never prints, logs or writes the
key. It makes a small fixed number of calls, caps output tokens and stores only
summaries: no raw reasoning transcript is stored. The API Catalog free tier is
for prototyping, testing and evaluation only.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from blackcoat.config import Settings  # noqa: E402

DEFAULT_OUTPUT = ROOT / "data" / "evaluation" / "nim_live_probe.json"
SUPER = "nvidia/nemotron-3.5-super-vl-120b-a12b"
ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
EMBED_1B = "nvidia/nemotron-3.5-embed-1b"
EMBED_8B = "nvidia/nemotron-3.5-embed-8b"
EMBEDQA_V1 = "nvidia/llama-3.2-nv-embedqa-1b-v1"
SAFETY = "nvidia/llama-3.1-nemotron-safety-guard-8b-v3"
TRANSLATE = "nvidia/riva-translate-4b-instruct-v2"
GLINER_CANDIDATES = ("fastino/gliner2-pii", "nvidia/gliner2-pii", "nvidia/gliner-pii")
CANDIDATES = (
    SUPER,
    ULTRA,
    LIGHTNING,
    EMBED_1B,
    EMBED_8B,
    EMBEDQA_V1,
    SAFETY,
    TRANSLATE,
    *GLINER_CANDIDATES,
)


def _api_key(settings: Settings) -> str | None:
    if settings.nim_api_key is not None:
        value = settings.nim_api_key.get_secret_value().strip()
        if value:
            return value
    value = os.environ.get("NVIDIA_API_KEY", "").strip()
    return value or None


def _synthetic_image() -> bytes:
    image = Image.new("RGB", (360, 150), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 12, 140, 138), outline="red", width=5)
    draw.text((30, 60), "AUDIT 742", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class Probe:
    def __init__(self, base_url: str, key: str, timeout: float) -> None:
        self._key = key
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        )
        self.requests = 0
        self.token_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    def close(self) -> None:
        self._client.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        self.requests += 1
        try:
            response = self._client.request(method, path, json=json_body)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
            try:
                payload = response.json()
            except ValueError:
                payload = None
            return {
                "status_code": response.status_code,
                "latency_ms": latency_ms,
                "payload": payload,
                "retry_after_present": "retry-after" in response.headers,
            }
        except httpx.TimeoutException:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
            return {
                "status_code": None,
                "latency_ms": latency_ms,
                "error": "timeout",
                "payload": None,
            }
        except httpx.TransportError:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
            return {
                "status_code": None,
                "latency_ms": latency_ms,
                "error": "transport_error",
                "payload": None,
            }

    def chat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 24,
        reasoning_effort: str | None = None,
        chat_template_kwargs: dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": False,
            "seed": 42,
        }
        if reasoning_effort is not None:
            body["reasoning_effort"] = reasoning_effort
        if chat_template_kwargs is not None:
            body["chat_template_kwargs"] = chat_template_kwargs
        if response_format is not None:
            body["response_format"] = response_format
        result = self.request("POST", "/chat/completions", json_body=body)
        payload = result.get("payload")
        summary: dict[str, Any] = {
            "requested_model": model,
            "status_code": result.get("status_code"),
            "latency_ms": result.get("latency_ms"),
            "error": result.get("error"),
        }
        if isinstance(payload, dict):
            summary["returned_model"] = payload.get("model")
            choices = payload.get("choices")
            if isinstance(choices, list) and choices:
                message = choices[0].get("message", {})
                content = message.get("content")
                if isinstance(content, str):
                    summary["content_preview"] = content.strip()[:240]
                    summary["content_nonempty"] = bool(content.strip())
                summary["has_reasoning_content"] = bool(message.get("reasoning_content"))
                summary["finish_reason"] = choices[0].get("finish_reason")
            usage = payload.get("usage")
            if isinstance(usage, dict):
                summary["usage"] = {
                    key: usage.get(key)
                    for key in (
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "completion_tokens_details",
                        "prompt_tokens_details",
                    )
                    if key in usage
                }
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    value = usage.get(key)
                    if isinstance(value, int) and value >= 0:
                        self.token_usage[key] += value
        else:
            error = result.get("error")
            if error:
                summary["error"] = error
            elif result.get("status_code") is not None:
                summary["error"] = f"http_{result['status_code']}"
        return summary

    def embeddings(
        self,
        model: str,
        text: str,
        *,
        input_type: str = "passage",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "input": [text],
            "input_type": input_type,
            "encoding_format": "float",
            "truncate": "NONE",
        }
        result = self.request("POST", "/embeddings", json_body=body)
        payload = result.get("payload")
        summary: dict[str, Any] = {
            "requested_model": model,
            "status_code": result.get("status_code"),
            "latency_ms": result.get("latency_ms"),
            "error": result.get("error"),
            "input_type": input_type,
        }
        if isinstance(payload, dict):
            summary["returned_model"] = payload.get("model")
            data = payload.get("data")
            if isinstance(data, list) and data:
                vector = data[0].get("embedding")
                if isinstance(vector, list):
                    summary["dimensions"] = len(vector)
                    summary["all_numeric"] = all(isinstance(value, (int, float)) for value in vector)
                    norm = sum(float(value) ** 2 for value in vector) ** 0.5
                    summary["l2_norm"] = round(norm, 6)
                elif isinstance(vector, str):
                    summary["embedding_encoding"] = "base64"
            usage = payload.get("usage")
            if isinstance(usage, dict):
                summary["usage"] = {
                    key: usage.get(key)
                    for key in ("prompt_tokens", "total_tokens")
                    if key in usage
                }
                for key in ("prompt_tokens", "total_tokens"):
                    value = usage.get(key)
                    if isinstance(value, int) and value >= 0:
                        self.token_usage[key] += value
        elif result.get("status_code") is not None:
            summary["error"] = f"http_{result['status_code']}"
        return summary


def run_probe(*, timeout: float, output: Path | None) -> dict[str, Any]:
    settings = Settings()
    key = _api_key(settings)
    if key is None:
        return {"status": "blocked", "reason": "No server-side NVIDIA key is present."}
    probe = Probe(settings.nim_base_url, key, timeout)
    report: dict[str, Any] = {
        "status": "started",
        "checked_at": datetime.now(UTC).isoformat(),
        "base_url": settings.nim_base_url,
        "data_class": "synthetic",
        "allowance_basis": (
            "NVIDIA API Catalog free prototyping tier for testing and evaluation only; "
            "not production use."
        ),
        "results": {},
    }
    try:
        models = probe.request("GET", "/models")
        payload = models.get("payload")
        available_ids: list[str] = []
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            for item in payload["data"]:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    available_ids.append(item["id"])
        report["results"]["models"] = {
            "status_code": models.get("status_code"),
            "latency_ms": models.get("latency_ms"),
            "error": models.get("error"),
            "count": len(available_ids),
            "candidates": {
                candidate: candidate in available_ids for candidate in CANDIDATES
            },
        }

        report["results"]["text"] = probe.chat(
            SUPER,
            [{"role": "user", "content": "Synthetic probe. Reply with the single word: pong"}],
            max_tokens=8,
            reasoning_effort="none",
        )
        report["results"]["reasoning_disabled"] = probe.chat(
            SUPER,
            [{"role": "user", "content": "Synthetic probe. Reply with exactly: OK"}],
            max_tokens=8,
            reasoning_effort="none",
        )
        report["results"]["reasoning_enabled_low"] = probe.chat(
            SUPER,
            [{"role": "user", "content": "Synthetic probe. Reply with exactly: OK"}],
            max_tokens=96,
            reasoning_effort="low",
        )

        schema = {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["ok", "not_ok"]},
                "count": {"type": "integer"},
            },
            "required": ["status", "count"],
            "additionalProperties": False,
        }
        json_result = probe.chat(
            SUPER,
            [
                {
                    "role": "user",
                    "content": (
                        "Synthetic probe. Return JSON with status 'ok' and count 3. "
                        "Do not add text outside the JSON."
                    ),
                }
            ],
            max_tokens=64,
            reasoning_effort="none",
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "probe", "strict": True, "schema": schema},
            },
        )
        preview = json_result.get("content_preview", "")
        try:
            parsed = json.loads(preview)
            json_result["json_valid"] = True
            json_result["schema_satisfied"] = (
                isinstance(parsed, dict)
                and parsed.get("status") in {"ok", "not_ok"}
                and isinstance(parsed.get("count"), int)
            )
        except (json.JSONDecodeError, TypeError):
            json_result["json_valid"] = False
            json_result["schema_satisfied"] = False
        report["results"]["structured_json"] = json_result

        image_b64 = base64.b64encode(_synthetic_image()).decode("ascii")
        report["results"]["image_understanding"] = probe.chat(
            SUPER,
            [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Read the number in this synthetic image. Reply with only digits.",
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{image_b64}", "detail": "low"},
                        },
                    ],
                }
            ],
            max_tokens=12,
            reasoning_effort="none",
        )
        report["results"]["image_understanding"]["expected_digits"] = "742"
        report["results"]["image_understanding"]["matched_expected"] = (
            "742" in report["results"]["image_understanding"].get("content_preview", "")
        )

        synthetic_passage = (
            "Under a synthetic statute, a registered person must keep records for six years."
        )
        report["results"]["embedding_1b"] = probe.embeddings(EMBED_1B, synthetic_passage)
        report["results"]["embedding_8b"] = probe.embeddings(EMBED_8B, synthetic_passage)
        report["results"]["embedding_llama_v1"] = probe.embeddings(EMBEDQA_V1, synthetic_passage)

        report["results"]["ultra"] = probe.chat(
            ULTRA,
            [{"role": "user", "content": "Synthetic probe. Reply with exactly: OK"}],
            max_tokens=8,
            chat_template_kwargs={"enable_thinking": False},
        )
        report["results"]["lightning"] = probe.chat(
            LIGHTNING,
            [{"role": "user", "content": "Synthetic probe. Reply with exactly: OK"}],
            max_tokens=8,
            reasoning_effort="none",
        )
        report["results"]["safety_guard"] = probe.chat(
            SAFETY,
            [{"role": "user", "content": "Reply with the single word: safe"}],
            max_tokens=8,
            reasoning_effort="none",
        )
        report["results"]["translate"] = probe.chat(
            TRANSLATE,
            [
                {
                    "role": "user",
                    "content": "Translate to Hindi. Reply only with the translation: A notice was issued.",
                }
            ],
            max_tokens=32,
            reasoning_effort="none",
        )
        report["status"] = "completed"
    finally:
        probe.close()
    report["summary"] = {
        "requests": probe.requests,
        "known_token_usage": probe.token_usage,
        "note": (
            "Token counts come from provider usage fields where supplied. "
            "No raw reasoning transcript is stored."
        ),
    }
    if output is not None:
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    if not args.confirm_live:
        print("Dry run. Pass --confirm-live to make bounded synthetic API calls.")
        return 0
    report = run_probe(timeout=min(max(args.timeout, 5.0), 120.0), output=Path(args.output))
    safe_summary = {
        "status": report.get("status"),
        "requests": report.get("summary", {}).get("requests"),
        "tokens": report.get("summary", {}).get("known_token_usage"),
        "models_count": report.get("results", {}).get("models", {}).get("count"),
        "embedding_dimensions": {
            key: report.get("results", {}).get(key, {}).get("dimensions")
            for key in ("embedding_1b", "embedding_8b", "embedding_llama_v1")
        },
    }
    print(json.dumps(safe_summary, indent=2))
    return 0 if report.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
