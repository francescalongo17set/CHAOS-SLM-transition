from typing import Protocol

import numpy as np


class Embedder(Protocol):
    meta: dict  # name, revision, dim: stored with every store layer

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        """(n, dim) float32, L2-normalised."""

    def embed_query(self, text: str) -> np.ndarray:
        """(dim,) float32, L2-normalised."""
