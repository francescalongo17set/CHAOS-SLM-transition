"""Hosts the backend API (api/app.py) on Modal: one CPU container running the whole pipeline in-process (safety guard included),
calling the router, embedder and answer writer on their own Modal apps. The tau tuner is served at <url>/tuner.

Deploy (from the repo root; DATA_KB_REPO / DATA_KB_REV come from .env, falling back to the pins in .env.example):
    MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_backend.py

Clients: every request needs `Authorization: Bearer <NAVISIO_API_KEY>` (the UI server sends it; the /tuner page asks for it).
Secrets on Modal: `navisio-backend` (ORCH_URL, ORCH_API_KEY, EMBED_URL, EMBED_API_KEY, LIGHTWEIGHT_URL, LIGHTWEIGHT_API_KEY,
NAVISIO_API_KEY) and `huggingface` (HF_TOKEN, read at image build only: the knowledge base repo is private).
State: the store (seeded knowledge base + users' PDFs) is on the Volume `navisio-store`; the answer cache and tau are in memory.
"""
import os
import shutil
import sys
from pathlib import Path

import modal

if modal.is_local():  # the deploying machine: read the knowledge-base pin the same way `make data` does
    sys.path.insert(0, str(Path(__file__).parent))
    import transfer_data

    transfer_data.load_env()
KB_REPO, KB_REV = os.environ.get("DATA_KB_REPO", ""), os.environ.get("DATA_KB_REV", "")
SRC = "/srv/src"  # same layout as the repo root: api/tuner.py and lightweight/src/run.py find their files by relative path
KB_IMAGE = "/srv/kb"  # the pinned knowledge base, part of the image
STORE = "/data/store"  # RAG_STORE_DIR: base/ (copied from the image at start) and attachments/ (users' PDFs)


def fetch_kb():
    from huggingface_hub import snapshot_download

    snapshot_download(os.environ["DATA_KB_REPO"], repo_type="dataset", revision=os.environ["DATA_KB_REV"], local_dir=KB_IMAGE,
                      ignore_patterns=[".cache/*"])


def fetch_safety():
    import stack

    stack.fetch_safety()


image = (
    modal.Image.debian_slim(python_version="3.11")
    .uv_pip_install("torch==2.15.0", "transformers==5.26.0", "huggingface_hub==2.6.0", "numpy==2.4.6", "pymupdf==2.2",
                    "fastapi==0.165.2", "pydantic==2.14.4", "python-multipart==0.0.34",
                    extra_index_url="https://download.pytorch.org/whl/cpu")  # same versions as the local .venv
    .env({"DATA_KB_REPO": KB_REPO, "DATA_KB_REV": KB_REV, "PYTHONPATH": f"{SRC}:{SRC}/orchestrator/src:{SRC}/mlops"})
    .run_function(fetch_kb, secrets=[modal.Secret.from_name("huggingface")])
    # The safety guard (about 560 MB) and the Qwen tokenizer: no download at cold start.
    .add_local_dir("safety", f"{SRC}/safety", copy=True, ignore=["**/*.pyc", "**/tests"])
    .add_local_dir("contracts", f"{SRC}/contracts", copy=True, ignore=["**/*.pyc", "**/tests"])  # safety imports it
    .add_local_file("mlops/stack.py", f"{SRC}/mlops/stack.py", copy=True)
    .run_function(fetch_safety)
    .env({
        "HF_HUB_OFFLINE": "1",
        "ORCH_BACKEND": "modal", "RAG_EMBEDDER": "modal", "LIGHTWEIGHT_BACKEND": "modal",
        "EMBED_BATCH": "32", "EMBED_TIMEOUT_S": "300",  # the .env.example values; rag/embedding/remote.py has no defaults
        "SAFETY_SCORER": "horizon_small", "SAFETY_DEVICE": "cpu", "SAFETY_TIMEOUT_MS": "2000",  # 2000 = the CPU value in the Makefile
        "RAG_STORE_DIR": STORE, "NAVISIO_TUNER": "1",
    })
)
for d in ["api", "pipeline", "rag", "quick_reply", "clarification", "agentic", "verification", "lightweight/src",
          "orchestrator/src/orch"]:
    image = image.add_local_dir(d, f"{SRC}/{d}", ignore=["**/*.pyc", "**/tests", "store_data"])
for f in ["lightweight/__init__.py", "lightweight/fine-tuning/common/prompt.py",
          "data-generation/data/final_v2/calibration/calibration_set.csv"]:
    image = image.add_local_file(f, f"{SRC}/{f}")

app = modal.App("navisio-backend", image=image)
store = modal.Volume.from_name("navisio-store", create_if_missing=True)


@app.cls(
    cpu=2, memory=4096,
    secrets=[modal.Secret.from_name("navisio-backend")],
    volumes={"/data": store},
    scaledown_window=5 * 60,
    timeout=10 * 60,  # a cold answer writer can take minutes
    max_containers=1,  # state is in memory and the store assumes one writer; Modal's default of one input at a time does the rest
)
class Backend:
    @modal.enter()
    def seed(self):
        # The base always matches the deployed pin; users' PDFs (attachments/) are left alone.
        shutil.rmtree(f"{STORE}/base", ignore_errors=True)
        shutil.copytree(KB_IMAGE, f"{STORE}/base")
        store.commit()

    @modal.asgi_app()
    def api(self):
        from api.app import app as web

        @web.middleware("http")
        async def persist(request, call_next):
            response = await call_next(request)
            if request.url.path.startswith("/library") and request.method in ("POST", "DELETE") and response.status_code < 300:
                store.commit()  # an upload or delete is on the Volume before the UI hears it worked
            return response

        return web
