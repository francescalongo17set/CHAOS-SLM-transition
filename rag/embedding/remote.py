"""The embedder hosted on Modal (mlops/serve_embedder.py), used with RAG_EMBEDDER=modal.

Env (all required, see .env.example): EMBED_URL, EMBED_API_KEY, EMBED_BATCH (texts per request), EMBED_TIMEOUT_S (the first call
after idle waits for a cold start). Raises on any HTTP or network error, and if the server runs another model than rag/config.py."""
import json
import os
import urllib.request

import numpy as np

from rag import config


def _env(key: str) -> str:
    value = os.environ.get(key)
    if not value:
        raise RuntimeError(f"RAG_EMBEDDER=modal needs {key} (see .env.example; the URL is printed by `modal deploy mlops/serve_embedder.py`)")
    return value


class RemoteEmbedder:
    def __init__(self, cfg: dict = config.EMBEDDER):
        self.cfg = cfg
        self.meta = {"name": cfg["name"], "revision": cfg["revision"], "dim": cfg["dim"]}
        self.url, self.key = _env("EMBED_URL").rstrip("/"), _env("EMBED_API_KEY")
        self.batch, self.timeout = int(_env("EMBED_BATCH")), float(_env("EMBED_TIMEOUT_S"))

    def _post(self, path: str, body: dict) -> np.ndarray:
        req = urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            out = json.load(r)
        if out["meta"] != self.meta:
            raise RuntimeError(f"the embedder server runs {out['meta']}, expected {self.meta}: redeploy mlops/serve_embedder.py")
        return np.asarray(out["vectors"], dtype=np.float32)

    def embed_passages(self, texts):
        if not texts:
            return np.zeros((0, self.cfg["dim"]), dtype=np.float32)
        # the server's BgeEmbedder adds the prefixes
        return np.concatenate([self._post("/passages", {"texts": texts[i:i + self.batch]}) for i in range(0, len(texts), self.batch)])

    def embed_query(self, text):
        return self._post("/query", {"text": text})[0]
