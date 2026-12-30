"""Hybrid fusion math and the fail-closed embedding store."""

import pytest
from blackcoat.embeddings import EmbeddingError
from blackcoat.vector_store import reciprocal_rank_fusion, save_embedding, vector_storage_available
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

engine = create_engine("sqlite://")
TestingSession = sessionmaker(bind=engine)


def test_reciprocal_rank_fusion_rewards_agreement() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["c", "a", "d"]])
    ids = [passage_id for passage_id, _ in fused]
    assert ids[0] == "a"
    assert ids[1] == "c"
    assert set(ids) == {"a", "b", "c", "d"}
    scores = dict(fused)
    assert scores["a"] > scores["c"] > scores["b"]


def test_reciprocal_rank_fusion_validates_arguments() -> None:
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([["a"]], k=0)
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([["a"], ["b"]], weights=[1.0])


def test_store_is_unavailable_on_sqlite_and_refuses_unapproved_models() -> None:
    with TestingSession() as db:
        assert vector_storage_available(db) is False
        with pytest.raises(EmbeddingError):
            save_embedding(
                db,
                passage_id="p1",
                model_key="nvidia/nv-embedqa-e5-v5",
                text_sha256="a" * 64,
                vector=[0.0] * 1024,
            )
