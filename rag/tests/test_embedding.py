import numpy as np
import pytest

from rag.embedding import get_embedder
from rag.embedding.fake import FakeEmbedder


def test_fake_is_deterministic_normalised_and_word_based():
    e = FakeEmbedder()
    a, b = e.embed_passages(["preavviso due giorni", "preavviso due giorni"])
    assert np.allclose(a, b) and np.linalg.norm(a) == pytest.approx(1.0)
    q = e.embed_query("preavviso")
    assert q @ a > q @ e.embed_passages(["esclusioni furto"])[0]
    assert e.embed_passages([]).shape == (0, e.meta["dim"])


def test_factory_honours_env(monkeypatch):
    monkeypatch.setenv("RAG_EMBEDDER", "fake")
    assert get_embedder().meta["name"] == "fake"


@pytest.mark.slow
def test_bge_real_model():
    from rag.embedding.bge import BgeEmbedder
    e = BgeEmbedder()
    v = e.embed_passages(["Il preavviso è di due giorni."])
    assert v.shape == (1, 1024) and np.linalg.norm(v[0]) == pytest.approx(1.0, abs=1e-4)
