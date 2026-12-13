"""Versioned embedding registry tests."""

import pytest
from blackcoat.embeddings import (
    REGISTRY,
    EmbeddingError,
    build_embedding_text,
    require_model,
    semantic_retrieval_ready,
)


def test_models_are_registered_but_unapproved() -> None:
    assert REGISTRY["nvidia/nv-embedqa-e5-v5"].status == "catalog_verified"
    with pytest.raises(EmbeddingError, match="not approved"):
        require_model("nvidia/nv-embedqa-e5-v5")
    with pytest.raises(EmbeddingError, match="unknown"):
        require_model("local/offline-model")


def test_semantic_path_is_explicitly_disabled() -> None:
    assert semantic_retrieval_ready() is False


def test_embedding_text_carries_citation_and_rejects_empty_text() -> None:
    value = build_embedding_text("CGST Act, 2017, s. 9", "Levy and   collection.")
    assert value == "CGST Act, 2017, s. 9\nLevy and collection."
    with pytest.raises(EmbeddingError):
        build_embedding_text("CGST Act, 2017, s. 9", "   ")
