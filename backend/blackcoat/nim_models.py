"""Governed registry of NVIDIA NIM models with live endpoint verification.

Model cards and endpoint behaviour were checked on 2026-12-17 against
docs.api.nvidia.com and a bounded synthetic probe. Live verification proves
connectivity and request compatibility only; it does not prove legal accuracy.
A single task router chooses the model for each task. Models are not activated
together for one request.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ModelKind = Literal["answer", "vision", "embedding", "rerank", "pii", "safety", "translation"]
ModelStatus = Literal[
    "catalog_verified",
    "live_verified",
    "benchmarked",
    "approved",
    "endpoint_unsupported",
    "deprecated",
]

CATALOG_CHECKED_ON = "2026-12-17"


class ModelUnavailableError(RuntimeError):
    """The model is not approved for live use."""


@dataclass(frozen=True)
class NimModel:
    key: str
    kind: ModelKind
    owner: str
    description: str
    max_input_tokens: int
    embedding_dimension: int | None = None
    status: ModelStatus = "catalog_verified"
    enabled: bool = False
    endpoint: str = "/chat/completions"
    capabilities: tuple[str, ...] = ()
    reasoning_modes: tuple[str, ...] = ()
    returned_model_alias: str | None = None
    notes: str = ""

    @property
    def gateway_model_id(self) -> str:
        return self.key


# Live-verified entries are usable only in the guarded development trial with
# public or synthetic data. Production still requires status "approved" and
# enabled=True after benchmark review.
REGISTRY: dict[str, NimModel] = {
    "nvidia/nemotron-3.5-super-vl-120b-a12b": NimModel(
        key="nvidia/nemotron-3.5-super-vl-120b-a12b",
        kind="vision",
        owner="nvidia",
        description="Primary legal document reasoning and vision-language model.",
        max_input_tokens=1_000_000,
        status="live_verified",
        enabled=False,
        capabilities=("text", "structured_json", "image_url", "document_understanding"),
        reasoning_modes=("none", "low", "high"),
        returned_model_alias="private/nvidia/nemotron-3.5-super-120b-a12b",
        notes=(
            "Live probe: text, JSON schema, synthetic OCR image and reasoning on/off passed. "
            "Endpoint response model differs from the requested alias."
        ),
    ),
    "nvidia/nemotron-3-ultra-550b-a55b": NimModel(
        key="nvidia/nemotron-3-ultra-550b-a55b",
        kind="answer",
        owner="nvidia",
        description="Complex legal reasoning candidate for difficult, long-context issues.",
        max_input_tokens=1_000_000,
        status="live_verified",
        enabled=False,
        capabilities=("text", "reasoning", "long_context"),
        reasoning_modes=("none", "low", "medium", "high"),
        notes="Live probe with reasoning disabled passed. Not the default routine model.",
    ),
    "nvidia/nemotron-3.5-lightning-30b-a3b": NimModel(
        key="nvidia/nemotron-3.5-lightning-30b-a3b",
        kind="answer",
        owner="nvidia",
        description="Efficient routine extraction, classification and drafting checks.",
        max_input_tokens=1_000_000,
        status="live_verified",
        enabled=False,
        capabilities=("text", "structured_json", "routine_reasoning"),
        reasoning_modes=("none", "low", "high"),
        notes="Live probe passed; lower latency than Super in the bounded probe.",
    ),
    "nvidia/nemotron-3.5-embed-1b": NimModel(
        key="nvidia/nemotron-3.5-embed-1b",
        kind="embedding",
        owner="nvidia",
        description="Multilingual/multimodal embedding model with native 2048 dimensions.",
        max_input_tokens=10_240,
        embedding_dimension=2048,
        status="live_verified",
        enabled=False,
        endpoint="/embeddings",
        capabilities=("text_embedding", "image_embedding", "query_passage_modes"),
        notes="Live probe: 2048 dimensions, L2-normalized; input_type is required.",
    ),
    "nvidia/nemotron-3.5-embed-8b": NimModel(
        key="nvidia/nemotron-3.5-embed-8b",
        kind="embedding",
        owner="nvidia",
        description="Higher-capacity multimodal embedding candidate with native 4096 dimensions.",
        max_input_tokens=10_240,
        embedding_dimension=4096,
        status="live_verified",
        enabled=False,
        endpoint="/embeddings",
        capabilities=("text_embedding", "image_embedding", "query_passage_modes"),
        notes="Live probe: 4096 dimensions. Not selected because of size and latency.",
    ),
    "nvidia/llama-3.2-nv-embedqa-1b-v1": NimModel(
        key="nvidia/llama-3.2-nv-embedqa-1b-v1",
        kind="embedding",
        owner="nvidia",
        description="Candidate listed in the model list but rejected by the embeddings endpoint.",
        max_input_tokens=512,
        embedding_dimension=2048,
        status="endpoint_unsupported",
        endpoint="/embeddings",
        notes="Listed by GET /models; POST /embeddings returned HTTP 404 in the live probe.",
    ),
    "nvidia/llama-3.1-nemotron-safety-guard-8b-v3": NimModel(
        key="nvidia/llama-3.1-nemotron-safety-guard-8b-v3",
        kind="safety",
        owner="nvidia",
        description="Supplementary safety classifier candidate; never replaces Guard.",
        max_input_tokens=128_000,
        status="endpoint_unsupported",
        capabilities=("safety_classification",),
        notes="Listed by GET /models; chat endpoint returned HTTP 404 in the live probe.",
    ),
    "nvidia/riva-translate-4b-instruct-v2": NimModel(
        key="nvidia/riva-translate-4b-instruct-v2",
        kind="translation",
        owner="nvidia",
        description="Translation candidate for public or synthetic text only in the trial.",
        max_input_tokens=128_000,
        status="live_verified",
        capabilities=("translation",),
        notes="Live probe translated a synthetic sentence to Hindi.",
    ),
    "fastino/gliner2-pii": NimModel(
        key="fastino/gliner2-pii",
        kind="pii",
        owner="fastino",
        description="Local PII model candidate listed in the catalog.",
        max_input_tokens=8_192,
        status="catalog_verified",
        endpoint="",
        capabilities=("pii_detection",),
        notes=(
            "Listed by GET /models but endpoint compatibility is not verified. "
            "Not used for external PII detection; deterministic local gateway is primary."
        ),
    ),
    # Older entries are retained for provenance only.
    "nvidia/nemotron-nano-9b-v2": NimModel(
        key="nvidia/nemotron-nano-9b-v2",
        kind="answer",
        owner="nvidia",
        description="Legacy catalog entry; superseded by Nemotron 3.5 Lightning.",
        max_input_tokens=128_000,
        status="catalog_verified",
    ),
    "microsoft/phi-4-mini-flash-reasoning": NimModel(
        key="microsoft/phi-4-mini-flash-reasoning",
        kind="answer",
        owner="microsoft",
        description="Legacy reasoning candidate; not selected.",
        max_input_tokens=32_000,
        status="catalog_verified",
    ),
    "nvidia/nv-embedqa-e5-v5": NimModel(
        key="nvidia/nv-embedqa-e5-v5",
        kind="embedding",
        owner="nvidia",
        description="Legacy 1024-dimension embedding entry.",
        max_input_tokens=512,
        embedding_dimension=1024,
        status="catalog_verified",
        endpoint="/embeddings",
    ),
    "nvidia/llama-3.2-nv-embedqa-1b-v2": NimModel(
        key="nvidia/llama-3.2-nv-embedqa-1b-v2",
        kind="embedding",
        owner="nvidia",
        description="Legacy configurable-dimension embedding entry.",
        max_input_tokens=8192,
        embedding_dimension=2048,
        status="catalog_verified",
        endpoint="/embeddings",
    ),
    "nvidia/llama-3.2-nv-rerankqa-1b-v2": NimModel(
        key="nvidia/llama-3.2-nv-rerankqa-1b-v2",
        kind="rerank",
        owner="nvidia",
        description="Legacy reranker entry; not enabled in the trial.",
        max_input_tokens=8192,
        status="catalog_verified",
        endpoint="",
    ),
    "nvidia/llama-3.2-nemoretriever-500m-rerank-v2": NimModel(
        key="nvidia/llama-3.2-nemoretriever-500m-rerank-v2",
        kind="rerank",
        owner="nvidia",
        description="Legacy retriever reranker entry; not enabled in the trial.",
        max_input_tokens=8192,
        status="catalog_verified",
        endpoint="",
    ),
}

TASK_ROUTES: dict[str, tuple[str, ...]] = {
    "legal_document_intelligence": ("nvidia/nemotron-3.5-super-vl-120b-a12b",),
    "vision": ("nvidia/nemotron-3.5-super-vl-120b-a12b",),
    "complex_reasoning": (
        "nvidia/nemotron-3-ultra-550b-a55b",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
    ),
    "routine_reasoning": (
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
    ),
    "embedding": ("nvidia/nemotron-3.5-embed-1b",),
    "translation": ("nvidia/riva-translate-4b-instruct-v2",),
}


def get_model(key: str) -> NimModel:
    model = REGISTRY.get(key)
    if model is None:
        raise ModelUnavailableError(f"unknown NVIDIA NIM model: {key}")
    return model


def require_enabled(key: str) -> NimModel:
    """Return the model only when it is approved and enabled for production."""
    model = get_model(key)
    if model.status != "approved" or not model.enabled:
        raise ModelUnavailableError(
            f"NVIDIA NIM model {key} is catalog-verified but not approved for live inference"
        )
    return model


def require_trial_usable(key: str) -> NimModel:
    """Allow a live-verified model only in the guarded public/synthetic trial."""
    model = get_model(key)
    if model.status not in {"live_verified", "benchmarked", "approved"}:
        raise ModelUnavailableError(
            f"NVIDIA NIM model {key} is not live-verified in this environment"
        )
    return model


def route_for(task: str) -> str:
    candidates = TASK_ROUTES.get(task)
    if not candidates:
        raise ModelUnavailableError(f"unknown model task route: {task}")
    return candidates[0]


def fallback_routes(task: str) -> tuple[str, ...]:
    return TASK_ROUTES.get(task, ())


def is_usable_for_trial_route(key: str, task: str) -> bool:
    return key in TASK_ROUTES.get(task, ())


def models_for(kind: ModelKind) -> list[NimModel]:
    return [model for model in REGISTRY.values() if model.kind == kind]


def any_enabled() -> bool:
    return any(model.enabled for model in REGISTRY.values())
