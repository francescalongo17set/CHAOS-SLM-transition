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


def _remote(monkeypatch, meta=None):
    """RemoteEmbedder against a fake server: answers each text with its length as a 1024-dim one-hot-ish vector."""
    import io
    import json

    from rag import config
    from rag.embedding.remote import RemoteEmbedder
    for k, v in {"EMBED_URL": "http://x/", "EMBED_API_KEY": "k", "EMBED_BATCH": "2", "EMBED_TIMEOUT_S": "5"}.items():
        monkeypatch.setenv(k, v)
    calls = []

    def urlopen(req, timeout):
        body = json.loads(req.data)
        assert req.headers["Authorization"] == "Bearer k" and timeout == 5
        texts = body.get("texts") or [body["text"]]
        calls.append((req.full_url, texts))
        vecs = [[float(len(t))] + [0.0] * (config.EMBEDDER["dim"] - 1) for t in texts]
        return io.BytesIO(json.dumps({"meta": meta or RemoteEmbedder().meta, "vectors": vecs}).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return RemoteEmbedder(), calls


def test_remote_batches_and_keeps_order(monkeypatch):
    e, calls = _remote(monkeypatch)
    out = e.embed_passages(["a", "bb", "ccc", "dddd", "eeeee"])
    assert out.shape == (5, 1024) and out.dtype == np.float32 and list(out[:, 0]) == [1, 2, 3, 4, 5]
    assert [c[0] for c in calls] == ["http://x/passages"] * 3
    assert e.embed_query("xy").shape == (1024,) and calls[-1][0] == "http://x/query"
    assert e.embed_passages([]).shape == (0, 1024)


def test_remote_refuses_other_model_and_missing_env(monkeypatch):
    e, _ = _remote(monkeypatch, meta={"name": "bge-m3", "revision": "other", "dim": 1024})
    with pytest.raises(RuntimeError, match="expected"):
        e.embed_query("x")
    monkeypatch.delenv("EMBED_URL")
    with pytest.raises(RuntimeError, match="EMBED_URL"):
        e.__class__()
