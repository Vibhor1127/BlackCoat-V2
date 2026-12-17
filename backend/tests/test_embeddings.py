"""Versioned embedding registry tests."""

import pytest
from blackcoat.embeddings import (
    REGISTRY,
    EmbeddingError,
    build_embedding_text,
    require_model,
    semantic_retrieval_ready,
)


def test_legacy_models_are_unapproved_while_live_model_is_approved() -> None:
    assert REGISTRY["nvidia/nv-embedqa-e5-v5"].status == "catalog_verified"
    with pytest.raises(EmbeddingError, match="not approved"):
        require_model("nvidia/nv-embedqa-e5-v5")
    with pytest.raises(EmbeddingError, match="unknown"):
        require_model("local/offline-model")
    approved = require_model("nvidia/nemotron-3.5-embed-1b")
    assert approved.dimension == 2048
    assert approved.fingerprint().endswith(":2048")


def test_semantic_path_is_ready_only_for_approved_model() -> None:
    assert semantic_retrieval_ready() is True


def test_embedding_text_carries_citation_and_rejects_empty_text() -> None:
    value = build_embedding_text("CGST Act, 2017, s. 9", "Levy and   collection.")
    assert value == "CGST Act, 2017, s. 9\nLevy and collection."
    with pytest.raises(EmbeddingError):
        build_embedding_text("CGST Act, 2017, s. 9", "   ")
