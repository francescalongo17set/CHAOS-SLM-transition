"""Hosts the broker UI (ui/navisio-policy-desk) on Modal: its Node server (server/local.mjs) serves the page and proxies
/api/* to the backend hosted by mlops/serve_backend.py, adding the backend's API key (never sent to the browser).

Deploy (from the repo root; BACKEND_URL and NAVISIO_API_KEY come from .env):
    MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_ui.py

There is no real login yet: NAVISIO_DEV_LOGIN=1 signs every visitor in as the same dev user, so anyone with the URL can use the
backend and all visitors share one private library (known-issues #38).
"""
import subprocess
import sys
from pathlib import Path

import modal

UI = "/srv/ui"
backend = {}
if modal.is_local():  # the deploying machine: the backend's URL and key, read from .env
    sys.path.insert(0, str(Path(__file__).parent))
    import transfer_data

    transfer_data.load_env()
    backend = {"NAVISIO_API_BASE": transfer_data.need("BACKEND_URL"), "NAVISIO_API_KEY": transfer_data.need("NAVISIO_API_KEY")}

image = (
    modal.Image.from_registry("node:22-slim", add_python="3.11")
    .add_local_dir("ui/navisio-policy-desk", UI, copy=True, ignore=["node_modules/**", "dist/**"])
    .run_commands(f"cd {UI} && npm ci && npm run build")  # dist/ is not in git: built here
    .env({"HOST": "0.0.0.0", "PORT": "3000", "NAVISIO_SESSION_COOKIE": "dev", "NAVISIO_DEV_LOGIN": "1"})
)
app = modal.App("navisio-ui", image=image)


@app.function(secrets=[modal.Secret.from_dict(backend)], scaledown_window=5 * 60)
@modal.concurrent(max_inputs=100)  # Node serves many requests at once; one slow answer must not hold up page loads
@modal.web_server(3000, startup_timeout=60)
def ui():
    subprocess.Popen(["node", "server/local.mjs"], cwd=UI)
