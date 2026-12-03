"""The knowledge base: an embedder plus two store layers (base = seeded policies, attachments = user documents)."""
import os
from pathlib import Path

from rag import config
from rag.embedding import get_embedder
from rag.store.numpy_store import NumpyStore


class KnowledgeBaseMissing(RuntimeError):
    pass


class KnowledgeBase:
    def __init__(self, store_dir=None, embedder=None):
        self.embedder = embedder or get_embedder()
        self.dir = Path(store_dir or os.environ.get("RAG_STORE_DIR") or config.STORE_DIR)
        meta = {**self.embedder.meta, "schema": config.SCHEMA_VERSION}
        self.base = NumpyStore(self.dir / "base", meta)
        self.attachments = NumpyStore(self.dir / "attachments", meta)

    def require_base(self):
        if not self.base.chunks:
            raise KnowledgeBaseMissing(f"knowledge base not built ({self.dir / 'base'}): run  python -m rag.build_kb")


_default = {}


def default_kb() -> KnowledgeBase:
    """Process-wide knowledge base for the current RAG_STORE_DIR / RAG_EMBEDDER settings."""
    key = (os.environ.get("RAG_STORE_DIR") or str(config.STORE_DIR), os.environ.get("RAG_EMBEDDER", "bge"))
    if key not in _default:
        _default[key] = KnowledgeBase()
    return _default[key]
