"""One question through the hosted UI (mlops/serve_ui.py), the way the browser asks it.

    python mlops/ui_check.py "Entro quanti giorni posso recedere dalla polizza?"      (or: make ui-check Q="...")
    python mlops/ui_check.py                          no question: page, key and GET /api/v1/policies only (deploy.yml)

Checks that neither the page nor its script contains NAVISIO_API_KEY, that the UI is in live mode, that GET /api/v1/policies
answers through the proxy, then sends the question to POST /api/v1/answers. Exits 1 on any failure. UI_URL and NAVISIO_API_KEY
come from .env. The first question after idle waits for the backend to start; past the proxy's 140 s it fails (502): run it again.
"""
import sys
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import transfer_data as data  # noqa: E402
from backend_check import call  # noqa: E402


def main(question: str = None) -> int:
    data.load_env()
    base, key = data.need("UI_URL").rstrip("/"), data.need("NAVISIO_API_KEY")
    print(f"ui: {base}")
    page = "".join(urllib.request.urlopen(base + p, timeout=60).read().decode() for p in ("/", "/desk.js"))
    print(f"API key in the page or its script: {'YES' if key in page else 'no'}")
    if key in page:
        return 1
    status, config, s = call("GET", base + "/api/config")
    print(f"GET /api/config -> {status} ({s:.1f}s): mode {config.get('mode')}")
    if status != 200 or config.get("mode") != "live":
        return 1
    status, body, s = call("GET", base + "/api/v1/policies")
    print(f"GET /api/v1/policies -> {status} ({s:.1f}s): {len(body.get('policies', []))} policies")
    if status != 200:
        return 1
    if question is None:
        return 0
    ask = {"conversationId": "ui-check", "requestId": str(uuid.uuid4()), "question": question, "history": []}
    status, a, s = call("POST", base + "/api/v1/answers", body=ask)
    print(f"POST /api/v1/answers -> {status} ({s:.1f}s)")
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
