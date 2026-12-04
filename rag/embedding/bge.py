"""bge-m3 through sentence-transformers (optional dependency, imported on first use)."""
import numpy as np

from rag import config


class BgeEmbedder:
    def __init__(self, cfg: dict = config.EMBEDDER):
        self.cfg = cfg
        self.meta = {"name": cfg["name"], "revision": cfg["revision"], "dim": cfg["dim"]}
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # several GB of RAM: loaded once per process
            m = SentenceTransformer(self.cfg["model"], revision=self.cfg["revision"])
            m.max_seq_length = self.cfg["max_seq_length"]
            self._model = m
        return self._model

    def embed_passages(self, texts):
        if not texts:
            return np.zeros((0, self.cfg["dim"]), dtype=np.float32)
        texts = [self.cfg["passage_prefix"] + t for t in texts]
        order = np.argsort([len(t) for t in texts])  # batch similar lengths, restore order after
        emb = self._load().encode([texts[i] for i in order], batch_size=16, normalize_embeddings=True,
                                  show_progress_bar=False, convert_to_numpy=True)
        out = np.zeros_like(emb)
        out[order] = emb
        return out.astype(np.float32)

    def embed_query(self, text):
        q = self._load().encode([self.cfg["query_prefix"] + text], normalize_embeddings=True, convert_to_numpy=True)[0]
        return q.astype(np.float32)
