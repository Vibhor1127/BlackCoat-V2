"""Versioned embedding model registry for legal passage retrieval.

This module stays fail-closed. It records embedding model identities that were
verified against the official NVIDIA NIM catalog, but no model is approved for
retrieval until its revision and dimension are pinned and it has been measured
on the fixture benchmark.

pgvector is now verified on PostgreSQL 17 (separate instance). A vector column
still requires an approved embedding model, so no production vector store is
opened by this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ModelStatus = Literal["unverified", "catalog_verified", "approved", "deprecated"]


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

    def fingerprint(self) -> str:
        return f"{self.key}@{self.revision}:{self.dimension}"


# Verified against build.nvidia.com on 2026-12-13. Status stays
# "catalog_verified" until a revision is pinned and the model is benchmarked.
REGISTRY: dict[str, EmbeddingModel] = {
    "nvidia/nv-embedqa-e5-v5": EmbeddingModel(
        key="nvidia/nv-embedqa-e5-v5",
        provider="nvidia_nim",
        revision="unpinned",
        dimension=1024,
        max_input_tokens=512,
        status="catalog_verified",
    ),
    "nvidia/llama-3.2-nv-embedqa-1b-v2": EmbeddingModel(
        key="nvidia/llama-3.2-nv-embedqa-1b-v2",
        provider="nvidia_nim",
        revision="unpinned",
        dimension=1024,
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
    """Report whether any semantic path can run. It cannot, until approval."""
    return any(model.status == "approved" for model in REGISTRY.values())
