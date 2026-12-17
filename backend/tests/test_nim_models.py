"""Model registry facts verified against official pages and the bounded probe."""

import pytest
from blackcoat import nim_models
from blackcoat.embeddings import REGISTRY, EmbeddingError, require_model, semantic_retrieval_ready
from blackcoat.nim_models import (
    ModelUnavailableError,
    any_enabled,
    models_for,
    require_enabled,
    require_trial_usable,
    route_for,
)


def test_registry_separates_task_models_and_keeps_production_activation_off() -> None:
    assert nim_models.CATALOG_CHECKED_ON == "2026-12-17"
    assert route_for("legal_document_intelligence") == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert route_for("complex_reasoning") == "nvidia/nemotron-3-ultra-550b-a55b"
    assert route_for("routine_reasoning") == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert route_for("embedding") == "nvidia/nemotron-3.5-embed-1b"
    assert any_enabled() is False
    assert all(not model.enabled for model in nim_models.REGISTRY.values())
    assert models_for("embedding")
    assert models_for("rerank")


def test_production_requires_explicit_approval_but_trial_accepts_verified_models() -> None:
    with pytest.raises(ModelUnavailableError):
        require_enabled("nvidia/nemotron-3.5-super-vl-120b-a12b")
    model = require_trial_usable("nvidia/nemotron-3.5-super-vl-120b-a12b")
    assert model.status == "live_verified"
    with pytest.raises(ModelUnavailableError):
        require_trial_usable("nvidia/llama-3.1-nemotron-safety-guard-8b-v3")
    with pytest.raises(ModelUnavailableError):
        require_trial_usable("nvidia/not-a-real-model")


def test_embedding_registry_pins_live_dimensions() -> None:
    assert REGISTRY["nvidia/nv-embedqa-e5-v5"].dimension == 1024
    assert REGISTRY["nvidia/nemotron-3.5-embed-1b"].dimension == 2048
    assert REGISTRY["nvidia/nemotron-3.5-embed-8b"].dimension == 4096
    assert REGISTRY["nvidia/llama-3.2-nv-embedqa-1b-v1"].status == "deprecated"
    assert semantic_retrieval_ready() is True
    assert require_model("nvidia/nemotron-3.5-embed-1b").dimension == 2048
    with pytest.raises(EmbeddingError):
        require_model("nvidia/nv-embedqa-e5-v5")
    with pytest.raises(EmbeddingError):
        require_model("nvidia/llama-3.2-nv-embedqa-1b-v1")
