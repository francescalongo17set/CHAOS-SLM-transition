"""Hosts the embedder (bge-m3, the model the knowledge-base vectors were built with) on Modal: CPU container, weights baked into the image.

Deploy (from the repo root, like serve_router.py):
    MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_embedder.py

Clients: RAG_EMBEDDER=modal, EMBED_URL=<url printed by deploy>, EMBED_API_KEY=<VLLM_API_KEY> (see .env.example).
POST <url>/query {"text"} and <url>/passages {"texts": [...]} with `Authorization: Bearer <key>` return {"meta", "vectors"}.
The server runs rag.embedding.bge.BgeEmbedder, the class the backend runs locally; model and revision come from rag/config.py,
and the client refuses a server whose `meta` differs from its own. Secret on Modal: `navisio-vllm-key` (shared with the router and writer).
"""
import hmac
import os

import modal


def fetch():
    from huggingface_hub import snapshot_download

    from rag import config

    snapshot_download(config.EMBEDDER["model"], revision=config.EMBEDDER["revision"])


image = (
    modal.Image.debian_slim(python_version="3.11")
    .uv_pip_install("sentence-transformers==6.3.0", "fastapi", extra_index_url="https://download.pytorch.org/whl/cpu")
    .env({"PYTHONPATH": "/srv/src"})
    # Not the whole `rag` package: its __init__ imports the parser and the store. The embedder needs only config and embedding/.
    .run_commands("mkdir -p /srv/src/rag && touch /srv/src/rag/__init__.py")
    .add_local_file("rag/config.py", "/srv/src/rag/config.py", copy=True)
    .add_local_dir("rag/embedding", "/srv/src/rag/embedding", copy=True, ignore=["**/*.pyc"])
    .run_function(fetch)  # the ~2.2 GB are part of the image: no download at cold start
    .env({"HF_HUB_OFFLINE": "1"})
)
app = modal.App("navisio-embedder", image=image)


def make_app(embedder):
    from fastapi import FastAPI, Header, HTTPException
    from pydantic import BaseModel

    class Query(BaseModel):
        text: str

    class Passages(BaseModel):
        texts: list[str]

    web = FastAPI()

    def check(authorization: str) -> None:
        if not hmac.compare_digest(authorization, "Bearer " + os.environ["VLLM_API_KEY"]):
            raise HTTPException(401)

    @web.post("/query")
    def query(body: Query, authorization: str = Header("")):
        check(authorization)
        return {"meta": embedder.meta, "vectors": [embedder.embed_query(body.text).tolist()]}

    @web.post("/passages")
    def passages(body: Passages, authorization: str = Header("")):
        check(authorization)
        return {"meta": embedder.meta, "vectors": embedder.embed_passages(body.texts).tolist()}

    return web


@app.cls(
    cpu=4, memory=6144,
    secrets=[modal.Secret.from_name("navisio-vllm-key")],
    scaledown_window=5 * 60,
    max_containers=1,
)
class Embedder:
    @modal.enter()
    def load(self):
        from rag.embedding.bge import BgeEmbedder

        self.model = BgeEmbedder()
        self.model.embed_query("warmup")  # load the weights now, not on the first request

    @modal.asgi_app()
    def api(self):
        return make_app(self.model)
