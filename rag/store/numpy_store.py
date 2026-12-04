"""One store layer on disk: chunks.jsonl + vectors.npy + meta.json. Exact cosine, in memory.

Single process assumed. Every write goes to temp files, then os.replace (atomic per file)."""
import dataclasses
import json
import os
from pathlib import Path

import numpy as np

from contracts.rag import Chunk
from rag.store.base import Where


class StoreMismatch(RuntimeError):
    """The layer on disk was built with another embedder or schema."""


class NumpyStore:
    def __init__(self, directory, meta: dict):
        """meta: embedder name, revision, dim and schema version. Loading refuses a layer built with other values."""
        self.dir = Path(directory)
        self.meta = meta
        self.chunks: list[Chunk] = []
        self.vectors = np.zeros((0, meta["dim"]), dtype=np.float32)
        if (self.dir / "meta.json").exists():
            self._load()

    def _load(self):
        on_disk = json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
        if on_disk != self.meta:
            raise StoreMismatch(f"{self.dir}: built with {on_disk}, expected {self.meta}; rebuild it")
        self.chunks = [Chunk(**json.loads(l)) for l in (self.dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if l]
        self.vectors = np.load(self.dir / "vectors.npy")
        if len(self.chunks) != len(self.vectors):
            raise StoreMismatch(f"{self.dir}: {len(self.chunks)} chunks but {len(self.vectors)} vectors")

    def _save(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = {n: self.dir / (n + ".tmp") for n in ("chunks.jsonl", "vectors.npy", "meta.json")}
        tmp["chunks.jsonl"].write_text("".join(json.dumps(dataclasses.asdict(c), ensure_ascii=False) + "\n" for c in self.chunks), encoding="utf-8")
        with open(tmp["vectors.npy"], "wb") as f:
            np.save(f, self.vectors)
        tmp["meta.json"].write_text(json.dumps(self.meta, indent=1), encoding="utf-8")
        for name, t in tmp.items():  # meta last: its presence marks a complete layer
            os.replace(t, self.dir / name)

    def add(self, chunks, vectors):
        vectors = np.asarray(vectors, dtype=np.float32).reshape(len(chunks), self.meta["dim"])
        ids = {c.chunk_id for c in chunks}
        keep = [i for i, c in enumerate(self.chunks) if c.chunk_id not in ids]
        self.chunks = [self.chunks[i] for i in keep] + list(chunks)
        self.vectors = np.vstack([self.vectors[keep], vectors])
        self._save()

    def search(self, query_vec, k, where: Where = None):
        if not self.chunks:
            return []
        idx = np.array([i for i, c in enumerate(self.chunks) if where is None or where(c)], dtype=int)
        if idx.size == 0:
            return []
        scores = self.vectors[idx] @ np.asarray(query_vec, dtype=np.float32)
        order = np.lexsort((idx, -np.round(scores, 6)))[:k]  # ties broken by insertion order
        return [(self.chunks[idx[o]], float(scores[o])) for o in order]

    def delete(self, doc_id):
        keep = [i for i, c in enumerate(self.chunks) if c.doc_id != doc_id]
        removed = len(self.chunks) - len(keep)
        if removed:
            self.chunks = [self.chunks[i] for i in keep]
            self.vectors = self.vectors[keep]
            self._save()
        return removed

    def doc_ids(self):
        return {c.doc_id for c in self.chunks}
