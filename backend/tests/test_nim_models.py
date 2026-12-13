"""Catalogue verification for NVIDIA NIM models; live inference stays disabled."""

import pytest
from blackcoat import nim_models
from blackcoat.embeddings import REGISTRY, EmbeddingError, require_model, semantic_retrieval_ready
from blackcoat.nim_models import ModelUnavailableError, any_enabled, models_for, require_enabled


def test_catalog_covers_answer_embedding_and_rerank_models() -> None:
    assert nim_models.CATALOG_CHECKED_ON == "2026-12-13"
    assert len(models_for("answer")) == 2
    assert len(models_for("embedding")) == 2
    assert len(models_for("rerank")) == 2
    assert any_enabled() is False
    assert all(model.status == "catalog_verified" for model in nim_models.REGISTRY.values())


def test_no_model_can_run_live_inference() -> None:
    with pytest.raises(ModelUnavailableError):
        require_enabled("nvidia/nv-embedqa-e5-v5")
    with pytest.raises(ModelUnavailableError):
        require_enabled("nvidia/nemotron-nano-9b-v2")
    with pytest.raises(ModelUnavailableError):
        require_enabled("nvidia/not-a-real-model")


def test_embedding_registry_never_opens_semantic_retrieval() -> None:
    assert REGISTRY["nvidia/nv-embedqa-e5-v5"].dimension == 1024
    assert REGISTRY["nvidia/llama-3.2-nv-embedqa-1b-v2"].max_input_tokens == 8192
    assert semantic_retrieval_ready() is False
    with pytest.raises(EmbeddingError):
        require_model("nvidia/nv-embedqa-e5-v5")
