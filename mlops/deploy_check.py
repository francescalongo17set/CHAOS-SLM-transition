"""Checks one model app on Modal right after `modal deploy`, without a full question (that would cold-start the whole chain).

    python mlops/deploy_check.py router           one prediction                               ORCH_URL, ORCH_API_KEY
    python mlops/deploy_check.py embedder         embeds one word with the model in rag/config.py   EMBED_URL, EMBED_API_KEY
    python mlops/deploy_check.py writer           waits until vLLM serves the adapter          LIGHTWEIGHT_URL, LIGHTWEIGHT_API_KEY
    python mlops/deploy_check.py embedder-model   before an embedder deploy: stops if the live embedder runs another model

The backend and the UI have their own checks: backend_check.py and ui_check.py with no question.
Values come from the environment, else .env. A cold start is slow, so a check retries network errors until its deadline.
Exit 1 on failure.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "orchestrator" / "src"), str(ROOT / "mlops")]
import transfer_data  # noqa: E402

def router() -> str:
    from orch.model import RemoteModel, build_state
    heads = RemoteModel().predict(build_state("Entro quanti giorni posso recedere dalla polizza?", [], []))
    return "answered the heads " + ", ".join(heads)


def remote_embedder():
    os.environ.setdefault("EMBED_BATCH", "32")  # the .env.example values, as in serve_backend.py
    os.environ.setdefault("EMBED_TIMEOUT_S", "300")
    from rag.embedding.remote import RemoteEmbedder
    return RemoteEmbedder()


def embedder() -> str:
    e = remote_embedder()
    v = e.embed_query("polizza")  # raises if the server runs another model than rag/config.py
    return f"runs {e.meta['name']}@{e.meta['revision'][:8]}, {len(v)} dimensions"


def writer() -> str:
    url, key = transfer_data.need("LIGHTWEIGHT_URL").rstrip("/"), transfer_data.need("LIGHTWEIGHT_API_KEY")
    model = os.environ.get("LIGHTWEIGHT_MODEL", "lightweight-writer")
    req = urllib.request.Request(url + "/v1/models", headers={"Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=120) as r:
        served = [m["id"] for m in json.load(r)["data"]]
    if model not in served:
        raise RuntimeError(f"{model} is not served (served: {served})")
    return "serves " + ", ".join(served)


def embedder_model() -> int:
    """The knowledge base and users' PDFs are embedded with the live model: a new model needs a migration, not a deploy."""
    try:
        remote_embedder().embed_query("polizza")
    except RuntimeError as e:  # the live server runs another model than rag/config.py (or the env is missing)
        print(f"STOP: {e}\nAn embedder model change needs a knowledge base migration; this workflow does not deploy it.")
        return 1
    except OSError as e:  # unreachable: nothing to compare with, the deploy and its check go on
        print(f"could not reach the live embedder ({e}); deploying anyway")
        return 0
    print("the live embedder runs the model in rag/config.py")
    return 0


def is_permanent(e: Exception) -> bool:
    """Wrong key, bad request, wrong model: retrying will not help. Network errors and 5xx are a cold start still going."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code < 500
    return not isinstance(e, OSError)


CHECKS = {"router": (router, 10), "embedder": (embedder, 10), "writer": (writer, 15)}  # minutes: the writer's GPU may take 10 to start


def check(app: str) -> int:
    transfer_data.load_env()
    run, minutes = CHECKS[app]
    deadline = time.monotonic() + minutes * 60
    attempt = 0
    while True:
        attempt += 1
        t = time.monotonic()
        try:
            print(f"{app}: ok, {run()} ({time.monotonic() - t:.0f}s)")
            return 0
        except Exception as e:
            print(f"{app}: attempt {attempt} failed after {time.monotonic() - t:.0f}s: {e}")
            if is_permanent(e) or time.monotonic() > deadline:
                return 1
            time.sleep(15)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in (*CHECKS, "embedder-model"):
        sys.exit(__doc__)
    if sys.argv[1] == "embedder-model":
        transfer_data.load_env()
        sys.exit(embedder_model())
    sys.exit(check(sys.argv[1]))
