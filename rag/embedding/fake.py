"""Deterministic hash-based embedder for tests: same words, same direction; no model needed."""
import hashlib

import numpy as np

DIM = 64


class FakeEmbedder:
    meta = {"name": "fake", "revision": "0", "dim": DIM}

    def _one(self, text: str) -> np.ndarray:
        v = np.zeros(DIM, dtype=np.float32)
        for w in text.lower().split():
            v[int.from_bytes(hashlib.sha1(w.encode()).digest()[:4], "big") % DIM] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_passages(self, texts):
        return np.stack([self._one(t) for t in texts]) if texts else np.zeros((0, DIM), dtype=np.float32)

    def embed_query(self, text):
        return self._one(text)
