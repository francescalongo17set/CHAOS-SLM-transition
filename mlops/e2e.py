"""One question through the whole hosted flow: question -> safety -> orchestrator (Modal) -> knowledge base (Hugging Face)
+ embedder (Modal) -> answer writer (Modal) -> answer with citations.

    python mlops/e2e.py "Entro quanti giorni posso recedere dalla polizza?"      (or: make e2e Q="...")

Nothing is assumed: the dataset is downloaded at the pinned revision and compared with the hashes the Hub reports, and every
HTTP call the pipeline makes is recorded, so each link below is one that was really called. All values come from .env (.env.example).
Safety, quick reply, agentic and verification are still stubs; the report says so when they run.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "orchestrator" / "src"), str(ROOT / "mlops")]  # the Makefile's PYTHONPATH, plus transfer_data.py

import transfer_data as data  # noqa: E402

data.load_env()
os.environ.update(ORCH_BACKEND="modal", RAG_EMBEDDER="modal", LIGHTWEIGHT_BACKEND="modal")  # this test is always the hosted flow
for key in ("ORCH_URL", "ORCH_API_KEY", "EMBED_URL", "EMBED_API_KEY", "EMBED_BATCH", "EMBED_TIMEOUT_S",
            "LIGHTWEIGHT_URL", "LIGHTWEIGHT_API_KEY", "DATA_KB_REPO", "DATA_KB_REV", "HF_TOKEN",
            "MODAL_DASHBOARD_URL", "MODAL_APP_ORCHESTRATOR", "MODAL_APP_EMBEDDER", "MODAL_APP_SLM", "E2E_LOG"):
    data.need(key)

HOSTS = {"orchestrator": os.environ["ORCH_URL"], "embedder": os.environ["EMBED_URL"], "slm (answer writer)": os.environ["LIGHTWEIGHT_URL"]}
APPS = {"orchestrator": "MODAL_APP_ORCHESTRATOR", "embedder": "MODAL_APP_EMBEDDER", "slm (answer writer)": "MODAL_APP_SLM"}
calls = []  # (url, http status, ms): filled by the wrapper below
_urlopen = urllib.request.urlopen


def traced(req, *args, **kwargs):
    url, t = req.full_url if hasattr(req, "full_url") else req, time.perf_counter()
    try:
        r = _urlopen(req, *args, **kwargs)
    except urllib.error.HTTPError as e:
        calls.append((url, e.code, (time.perf_counter() - t) * 1000))
        raise
    calls.append((url, r.status, (time.perf_counter() - t) * 1000))
    return r


urllib.request.urlopen = traced


def dataset() -> str:
    """Download the knowledge base at the pinned revision, then check every file against the hash the Hub reports for it."""
    from huggingface_hub import HfApi
    repo, rev = os.environ["DATA_KB_REPO"], os.environ["DATA_KB_REV"]
    store = Path(os.environ.get("RAG_STORE_DIR") or ROOT / "rag" / "store_data") / "base"  # where KnowledgeBase reads it
    os.environ["DATA_KB_DIR"] = str(store)
    data.pull("kb")
    for f in HfApi().dataset_info(repo, revision=rev, files_metadata=True).siblings:
        body = (store / f.rfilename).read_bytes()
        git_blob = hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()  # what the Hub calls blob_id for non-LFS files
        if (f.lfs.sha256 if f.lfs else f.blob_id) not in (hashlib.sha256(body).hexdigest(), git_blob):
            sys.exit(f"{store / f.rfilename} does not match {repo}@{rev}")
    return f"https://huggingface.co/datasets/{repo}/tree/{rev}"


def monitoring(repo: str) -> dict:
    """Dashboard page of each Modal app (only if Modal says it is deployed) and of the dataset repo."""
    out = subprocess.run([sys.executable, "-m", "modal", "app", "list", "--json"], capture_output=True, text=True, check=True).stdout
    deployed = {a["description"] for a in json.loads(out) if a["state"] == "deployed"}
    links = {}
    for part, var in APPS.items():
        app = os.environ[var]
        links[part] = f"{os.environ['MODAL_DASHBOARD_URL'].rstrip('/')}/{app}" if app in deployed else f"{app}: NOT DEPLOYED"
    links["dataset"] = f"https://huggingface.co/datasets/{repo}"
    return links


def main(question: str) -> None:
    link = dataset()
    import pipeline.run  # after the env is set: the backends are chosen on first use
    t = time.perf_counter()
    r = pipeline.run.run_detailed(question)
    total = time.perf_counter() - t

    print(f"\nQUESTION  {question}\n\nANSWER    {r.answer.text}\n\nCITATIONS")
    for s in r.answer.sources:
        print(f"  [{s.id}] {' '.join(s.text.split())[:140]}...")
    if not r.answer.sources:
        print("  (none)")
    print(f"\nROUTE     {r.route}  confidence={r.confidence}  safety={r.safety_code}  verification={r.passed}  status={r.status or '-'}  total={total:.1f}s")
    print("STUBS     safety and verification always pass; quick_reply and agentic return placeholder text" + (" (this question hit one)" if r.route in ("quick_reply", "agentic") else ""))

    print("\nLINKS (called for this question)")
    print(f"  dataset            {link}   (files verified against the Hub hashes)")
    for name, base in HOSTS.items():
        hits = [c for c in calls if c[0].startswith(base.rstrip("/"))]
        print(f"  {name:<18} " + (f"{hits[0][0]}   ({len(hits)} call{'s' * (len(hits) > 1)}, last HTTP {hits[-1][1]}, {sum(h[2] for h in hits) / 1000:.1f}s)" if hits else "NOT CALLED"))
    mon = monitoring(os.environ["DATA_KB_REPO"])
    print("\nMONITORING (dashboards: logs, requests, containers)")
    for name, url in mon.items():
        print(f"  {name:<18} {url}")
    log = ROOT / os.environ["E2E_LOG"]
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as f:  # one JSON line per run
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "question": question, "route": r.route, "seconds": round(total, 1),
                            "sources": [s.id for s in r.answer.sources], "dataset": link,
                            "calls": [{"url": u, "http": c, "ms": round(ms)} for u, c, ms in calls], "monitoring": mon}, ensure_ascii=False) + "\n")
    print(f"\nLogged to {log.relative_to(ROOT)}")
    other = [c for c in calls if not any(c[0].startswith(b.rstrip("/")) for b in HOSTS.values())]
    if other:
        sys.exit(f"unexpected calls: {[c[0] for c in other]}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(" ".join(sys.argv[1:]))
