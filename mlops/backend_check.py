"""One question through the hosted backend (mlops/serve_backend.py), the way the UI asks it.

    python mlops/backend_check.py "Entro quanti giorni posso recedere dalla polizza?"      (or: make backend-check Q="...")
    python mlops/backend_check.py                     no question: only the key and GET /policies (deploy.yml), no model is woken

Checks that a request without the key is refused (401), that GET /policies answers, then sends the question to POST /answers and
prints route, status, answer and sources. Exits 1 on any unexpected status. BACKEND_URL and NAVISIO_API_KEY come from .env.
The first call after idle waits for the backend and the services it calls to start (minutes, not seconds).
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import transfer_data as data  # noqa: E402

TIMEOUT_S = 600


def call(method: str, url: str, key: str = "", body: dict = None) -> tuple[int, dict, float]:
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    req = urllib.request.Request(url, method=method, headers=headers, data=json.dumps(body).encode() if body else None)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return r.status, json.load(r), time.perf_counter() - t
    except urllib.error.HTTPError as e:
        return e.code, {}, time.perf_counter() - t


def main(question: str = None) -> int:
    data.load_env()
    base, key = data.need("BACKEND_URL").rstrip("/"), data.need("NAVISIO_API_KEY")
    print(f"backend: {base}")
    status, _, s = call("GET", base + "/policies")
    print(f"GET /policies without the key -> {status} ({s:.1f}s)")
    if status != 401:
        return 1
    status, body, s = call("GET", base + "/policies", key)
    print(f"GET /policies -> {status} ({s:.1f}s): {len(body.get('policies', []))} policies")
    if status != 200:
        return 1
    if question is None:
        return 0
    ask = {"conversationId": "backend-check", "requestId": str(uuid.uuid4()), "question": question, "history": []}
    status, a, s = call("POST", base + "/answers", key, ask)
    print(f"POST /answers -> {status} ({s:.1f}s)")
    if status != 200:
        return 1
    print(f"route: {a['route']}  status: {a['status']}  verification: {a['verification']}\n\n{a['answer']}\n")
    for src in a.get("sources", []):
        print(f"  - {src.get('title') or src['documentId']}  p. {src.get('page', '?')}  {src.get('section') or ''}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
