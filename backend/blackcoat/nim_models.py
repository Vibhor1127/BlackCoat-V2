"""Small registry of NVIDIA NIM models that exist in the official catalog.

Every entry was checked against the official NVIDIA NIM model pages
(``build.nvidia.com`` and ``docs.api.nvidia.com/nim/reference``) on 2026-12-13.
The registry records the catalog identity, not a promise of quality or legal
fitness.

Live inference stays disabled. ``require_enabled`` refuses every model until the
deployment has credentials, data authorization and a measured evaluation for
that exact model. A catalogue entry is not an approval to answer legal
questions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ModelKind = Literal["answer", "embedding", "rerank"]
ModelStatus = Literal["catalog_verified", "benchmarked", "approved", "deprecated"]

CATALOG_CHECKED_ON = "2026-12-13"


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

    @property
    def gateway_model_id(self) -> str:
        """Model id used by the OpenAI-compatible NIM gateway."""
        return self.key


# Only models that were present in the official catalog. Nothing is enabled.
REGISTRY: dict[str, NimModel] = {
    "nvidia/nemotron-nano-9b-v2": NimModel(
        key="nvidia/nemotron-nano-9b-v2",
        kind="answer",
        owner="nvidia",
        description="Small general instruction and reasoning model for bounded drafting.",
        max_input_tokens=128_000,
    ),
    "microsoft/phi-4-mini-flash-reasoning": NimModel(
        key="microsoft/phi-4-mini-flash-reasoning",
        kind="answer",
        owner="microsoft",
        description="Compact reasoning model, candidate only for structured extraction.",
        max_input_tokens=32_000,
    ),
    "nvidia/nv-embedqa-e5-v5": NimModel(
        key="nvidia/nv-embedqa-e5-v5",
        kind="embedding",
        owner="nvidia",
        description="English question-answering retrieval embedding, 1024 dimensions.",
        max_input_tokens=512,
        embedding_dimension=1024,
    ),
    "nvidia/llama-3.2-nv-embedqa-1b-v2": NimModel(
        key="nvidia/llama-3.2-nv-embedqa-1b-v2",
        kind="embedding",
        owner="nvidia",
        description="Multilingual retrieval embedding with configurable dimension.",
        max_input_tokens=8192,
        embedding_dimension=1024,
    ),
    "nvidia/llama-3.2-nv-rerankqa-1b-v2": NimModel(
        key="nvidia/llama-3.2-nv-rerankqa-1b-v2",
        kind="rerank",
        owner="nvidia",
        description="Multilingual question-answering passage reranker.",
        max_input_tokens=8192,
    ),
    "nvidia/llama-3.2-nemoretriever-500m-rerank-v2": NimModel(
        key="nvidia/llama-3.2-nemoretriever-500m-rerank-v2",
        kind="rerank",
        owner="nvidia",
        description="Retrieval passage reranker used by NeMo Retriever.",
        max_input_tokens=8192,
    ),
}


def get_model(key: str) -> NimModel:
    model = REGISTRY.get(key)
    if model is None:
        raise ModelUnavailableError(f"unknown NVIDIA NIM model: {key}")
    return model


def require_enabled(key: str) -> NimModel:
    """Return the model only when it is approved and enabled for live calls."""
    model = get_model(key)
    if model.status != "approved" or not model.enabled:
        raise ModelUnavailableError(
            f"NVIDIA NIM model {key} is catalog-verified but not approved for live inference"
        )
    return model


def models_for(kind: ModelKind) -> list[NimModel]:
    return [model for model in REGISTRY.values() if model.kind == kind]


def any_enabled() -> bool:
    return any(model.enabled for model in REGISTRY.values())
