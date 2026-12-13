"""Versioned embedding model registry for legal passage retrieval.

This module is deliberately inert. It records which embedding models could be
used for semantic passage retrieval and refuses to run any of them until a
model is explicitly approved with a pinned dimension and revision.

pgvector is not available in the local PostgreSQL build, so no vector column,
no vector index and no external vector database exist. Semantic retrieval stays
deferred until the database extension is installed and reviewed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ModelStatus = Literal["unverified", "approved", "deprecated"]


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


# Candidate providers for later approval. Status stays "unverified" until the
# model is checked against official provider documentation and benchmarked.
REGISTRY: dict[str, EmbeddingModel] = {
    "nvidia/nv-embedqa-e5-v5": EmbeddingModel(
        key="nvidia/nv-embedqa-e5-v5",
        provider="nvidia_nim",
        revision="unpinned",
        dimension=1024,
        max_input_tokens=512,
        status="unverified",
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
    return False
