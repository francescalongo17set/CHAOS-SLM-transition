import os

_cache = {}


def backend() -> str:
    return os.environ.get("RAG_EMBEDDER", "modal")


def get_embedder():
    """Process-wide embedder. RAG_EMBEDDER: modal (default, the same bge-m3 hosted by mlops/serve_embedder.py), bge (in this process), fake (tests, CI)."""
    key = backend()
    if key not in _cache:
        if key == "fake":
            from rag.embedding.fake import FakeEmbedder
            _cache[key] = FakeEmbedder()
        elif key == "modal":
            from rag.embedding.remote import RemoteEmbedder
            _cache[key] = RemoteEmbedder()
        else:
            from rag.embedding.bge import BgeEmbedder
            _cache[key] = BgeEmbedder()
    return _cache[key]
