import os

_cache = {}


def get_embedder():
    """Process-wide embedder: bge-m3, or the fake one when RAG_EMBEDDER=fake (tests, CI)."""
    key = os.environ.get("RAG_EMBEDDER", "bge")
    if key not in _cache:
        if key == "fake":
            from rag.embedding.fake import FakeEmbedder
            _cache[key] = FakeEmbedder()
        else:
            from rag.embedding.bge import BgeEmbedder
            _cache[key] = BgeEmbedder()
    return _cache[key]
