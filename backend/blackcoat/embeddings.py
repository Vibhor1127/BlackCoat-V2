"""Versioned embedding model registry for legal passage retrieval.

Model identity includes provider, revision, native dimension and input strategy.
A changed vector space invalidates every stored vector. The live-verified
nvidia/nemotron-3.5-embed-1b model returns 2048 dimensions. Its smaller sibling
returns 4096. The existing 1024-dimension table is preserved; new vectors use the
native 2048-dimension versioned table.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ModelStatus = Literal["unverified", "catalog_verified", "live_verified", "approved", "deprecated"]


class EmbeddingError(ValueError):
    """The embedding model cannot be used for governed retrieval."""


@dataclass(frozen=True)
class EmbeddingModel:
    """One immutable embedding model identity.

    ``dimension`` and ``revision`` are part of the identity because a changed
    vector space invalidates every stored passage embedding.
    """

    key: str
    provider: str
    revision: str
    dimension: int
    max_input_tokens: int
    status: ModelStatus
    strategy: str = "canonical_citation_text_v1"
    endpoint: str = "/embeddings"
    trial_enabled: bool = False

    def fingerprint(self) -> str:
        return f"{self.key}@{self.revision}:{self.dimension}"


# Checked against docs.api.nvidia.com on 2026-12-17 and the live bounded probe in
# data/evaluation/nim_live_probe.json. Only embed-1b returns a native dimension
# supported by the versioned storage and has passed the trial benchmark.
REGISTRY: dict[str, EmbeddingModel] = {
    "nvidia/nemotron-3.5-embed-1b": EmbeddingModel(
        key="nvidia/nemotron-3.5-embed-1b",
        provider="nvidia_nim",
        revision="preview-api-2026-10-20",
        dimension=2048,
        max_input_tokens=10240,
        status="approved",
        trial_enabled=True,
    ),
    "nvidia/nemotron-3.5-embed-8b": EmbeddingModel(
        key="nvidia/nemotron-3.5-embed-8b",
        provider="nvidia_nim",
        revision="preview-api-2026-10-20",
        dimension=4096,
        max_input_tokens=10240,
        status="live_verified",
    ),
    "nvidia/llama-3.2-nv-embedqa-1b-v1": EmbeddingModel(
        key="nvidia/llama-3.2-nv-embedqa-1b-v1",
        provider="nvidia_nim",
        revision="catalog-listed-endpoint-404",
        dimension=0,
        max_input_tokens=512,
        status="deprecated",
    ),
    # Legacy entries stay for migration history. They are not active.
    "nvidia/nv-embedqa-e5-v5": EmbeddingModel(
        key="nvidia/nv-embedqa-e5-v5",
        provider="nvidia_nim",
        revision="legacy-2026-12-13",
        dimension=1024,
        max_input_tokens=512,
        status="catalog_verified",
    ),
    "nvidia/llama-3.2-nv-embedqa-1b-v2": EmbeddingModel(
        key="nvidia/llama-3.2-nv-embedqa-1b-v2",
        provider="nvidia_nim",
        revision="legacy-2026-12-13",
        dimension=2048,
        max_input_tokens=8192,
        status="catalog_verified",
    ),
}


def require_model(key: str) -> EmbeddingModel:
    """Return an approved model, or fail closed with a clear reason."""
    model = REGISTRY.get(key)
    if model is None:
        raise EmbeddingError(f"unknown embedding model: {key}")
    if model.status != "approved":
        raise EmbeddingError(f"embedding model {key} is not approved for retrieval")
    if model.revision == "unpinned" or model.dimension <= 0:
        raise EmbeddingError(f"embedding model {key} is not pinned to a revision")
    return model


def build_embedding_text(citation: str, text: str) -> str:
    """One canonical input string for a passage.

    The citation is prepended so a vector carries the statutory identity, not
    only the body text. The caller must store the returned text hash with the
    vector so stale vectors are detectable.
    """
    cleaned = " ".join(text.split())
    if not cleaned:
        raise EmbeddingError("cannot embed an empty passage")
    return f"{citation.strip()}\n{cleaned}"


def semantic_retrieval_ready() -> bool:
    return any(model.status == "approved" for model in REGISTRY.values())
