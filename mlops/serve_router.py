"""Hosts the router (fine-tuned Laya, `laya-ft-multilingual-a`) on Modal: CPU container, weights baked into the image.

Deploy (from the repo root, like serve_modal.py):
    MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_router.py

Clients: ORCH_BACKEND=modal ORCH_URL=<url printed by deploy> ORCH_API_KEY=<VLLM_API_KEY>. POST <url>/predict {"state": ...}
with `Authorization: Bearer <key>` returns what `orch.model.LayaModel.predict` returns. The server runs that same class,
so the weights sha256 is checked at start-up. Secret on Modal: `navisio-vllm-key` (shared with the writer).
"""
import hmac
import os

import modal

REPO = "antoniop-dev/laya-ft-multilingual-a"  # public
REV = "e144dc592b3cffc653104599ae452eb59aeaf2d3"  # same pin as HF_REV in the Makefile
MODEL_DIR = "/model"


def fetch():
    from huggingface_hub import snapshot_download

    snapshot_download(REPO, revision=REV, local_dir=MODEL_DIR)


image = (
    modal.Image.debian_slim(python_version="3.11")
    .uv_pip_install("laya==0.4.31", "fastapi")  # laya pulls torch and transformers
    .env({"USE_TF": "0", "PYTHONPATH": "/srv/src"})
    .run_function(fetch)  # the 650 MB are part of the image: no download at cold start
    # orch.model and orch.questions: one source of truth. Depth matters: model.py climbs 3 parents to find the repo root.
    .add_local_dir("orchestrator/src/orch", "/srv/src/orch")
)
app = modal.App("navisio-router", image=image)


@app.cls(
    cpu=2, memory=4096,
    secrets=[modal.Secret.from_name("navisio-vllm-key")],
    scaledown_window=5 * 60,
    max_containers=1,  # the backend answers one request at a time anyway
)
class Router:
    @modal.enter()
    def load(self):
        from orch.model import LayaModel

        self.model = LayaModel(MODEL_DIR)

    @modal.asgi_app()
    def api(self):
        from fastapi import FastAPI, Header, HTTPException
        from pydantic import BaseModel

        class Body(BaseModel):
            state: str

        web = FastAPI()

        @web.post("/predict")
        def predict(body: Body, authorization: str = Header("")):
            if not hmac.compare_digest(authorization, "Bearer " + os.environ["VLLM_API_KEY"]):
                raise HTTPException(401)
            return self.model.predict(body.state)

        return web
