from typing import Callable, Optional, Protocol

import numpy as np

from contracts.rag import Chunk

Where = Optional[Callable[[Chunk], bool]]


class VectorStore(Protocol):
    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> None:
        """Insert chunks with their L2-normalised vectors; a chunk_id already present is replaced."""

    def search(self, query_vec: np.ndarray, k: int, where: Where = None) -> list[tuple[Chunk, float]]:
        """Top k by cosine (dot product of normalised vectors), restricted to chunks where(chunk) is true."""

    def delete(self, doc_id: str) -> int:
        """Remove every chunk of the document; returns how many were removed."""

    def doc_ids(self) -> set[str]: ...
