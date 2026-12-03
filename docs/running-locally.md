# Running the backend and the UI locally

How to start the whole stack on one machine: the Python backend (router, RAG, API) and the Node UI. Written 3 Dec 2026 from a real run on a Mac. Safety, quick reply, the answer writer, agentic and verification are still stubs, so a lightweight question returns "[lightweight stub] ... (5 passages retrieved)" plus the real retrieved sources.

```
browser :3000  ->  Node UI server  ->  FastAPI backend :8000  ->  pipeline  ->  router (Laya) + RAG (bge-m3) + stubs
```

## What you need

- Python 3.11 (the router library `laya` was tested on 3.11), Node 20+.
- About 3 GB of RAM for the router plus the embedder, and several GB of disk for model caches (bge-m3 about 2.3 GB, torch).
- The router checkpoint `laya-ft-multilingual-a` (about 650 MB, not in git, see "Router checkpoint" below).
- The three policy PDFs under `data-generation/data/raw/` (not in git). Only the Zurich Salute and Generali Immagina Adesso PDFs are used for the knowledge base.

All commands run from the repository root unless a `cd` is shown.

## 1. Python environment (once)

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r rag/requirements.txt -r api/requirements.txt "laya==0.4.31" pytest
python -c "import laya, fastapi, uvicorn, sentence_transformers; print('ok', laya.__version__)"
```

The last line must print `ok 0.4.31`. Always start the server with `python -m uvicorn`, never the bare `uvicorn`: a global `uvicorn` on your PATH uses the global Python and will not see the packages installed in `.venv`.

## 2. Knowledge base (once)

The knowledge base is the search index over the seeded policies. It is built into `rag/store_data/` (git-ignored) and the server reads it from there.

Real embeddings (bge-m3, what you want for judging retrieval):

```bash
python -m rag.build_kb
```

It downloads bge-m3 on the first run (about 2.3 GB, cached in `~/.cache/huggingface`) and takes about 2.5 minutes on a laptop. Expected output: `zurich_salute: 164 chunks`, `generali_immagina_adesso: 319 chunks`. Rebuild only if the chunker or the embedder changes.

Toy embeddings (wiring tests only, retrieved passages are meaningless):

```bash
export RAG_EMBEDDER=fake RAG_STORE_DIR=/tmp/navisio-store
python -m rag.build_kb
```

If you use the toy store, the same two variables must be set in the terminal that starts the server. Run `unset RAG_EMBEDDER RAG_STORE_DIR` to go back to the real one.

## 3. Router checkpoint (once)

The router is the fine-tuned Laya. Its weights are not in git; on the owner's machine they sit in `orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/checkpoint/` (sha256 `d0f3f358...`, checked at load). Loading it makes `laya` rewrite `tokenizer/tokenizer_config.json` inside the folder, and that file is tracked in git. Serve from a copy of the small files instead:

```bash
SRC="$PWD/orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/checkpoint"
DST="$HOME/navisio-models/laya-ft-multilingual-a"
mkdir -p "$DST"
cp -r "$SRC/encoder" "$SRC/tokenizer" "$SRC/rl_agent_config.json" "$DST/"
ln -sf "$SRC/model.safetensors" "$DST/model.safetensors"
```

Put `export ORCH_MODEL_DIR="$HOME/navisio-models/laya-ft-multilingual-a"` in the terminal that starts the server. To run without the model, set `ORCH_BACKEND=stub`: the router then returns a fixed "simple lookup, confident" decision for every question.

## 4. Start the backend (terminal 1)

```bash
source .venv/bin/activate
export PYTHONPATH=.:orchestrator/src
export ORCH_MODEL_DIR="$HOME/navisio-models/laya-ft-multilingual-a"
python -m uvicorn api.app:app --port 8000
```

`PYTHONPATH` is needed because the router lives in `orchestrator/src` (pytest gets this from `pyproject.toml`, uvicorn does not). Start-up loads the router (about 10 s) and warms the embedder; wait for `Application startup complete`. The terminal stays busy.

Check it: `http://localhost:8000/policies` returns JSON with the two policies, and `http://localhost:8000/docs` is an interactive page for `POST /answers`. The root `http://localhost:8000/` answers `{"detail":"Not Found"}` on purpose: it serves no page.

## 5. Start the UI (terminal 2)

```bash
cd ui/navisio-policy-desk
npm ci                # first time only
npm run build         # first time, and after changing files in src/
NAVISIO_API_BASE=http://localhost:8000 NAVISIO_SESSION_COOKIE=dev npm start
```

Open `http://localhost:3000`. In live mode the UI refuses to call the backend without a credential, so on that page open the browser console (Cmd+Option+J in Chrome) and run:

```js
document.cookie = "dev=1; path=/"
```

Reload. The cookie name (`dev`) must match `NAVISIO_SESSION_COOKIE`. Without `NAVISIO_API_BASE` the UI runs in demo mode with canned answers about a fictional policy (`HP-2048`) and never calls the backend.

## 6. What to expect

| You ask | Route shown | Notes |
|---|---|---|
| "Ciao, grazie mille" | Quick reply | stub text |
| A question about one policy ("Qual è il periodo di carenza in Zurich Salute?") | Lightweight retrieval | stub text plus 5 cited passages |
| A comparison, a drafting request, or a low-confidence question | Complex question (agentic) | status "Broker review needed", stub text |
| Off-topic or an injection attempt | Scope redirect (refuse) | fixed Italian refusal |

Each router decision is logged by the backend (`orch route=... confidence=...`) when logging is at INFO level.

## 7. Tests

```bash
python -m pytest -q                              # 78 tests, no model needed (stub router, toy embedder)
python -m pytest -q -m slow orchestrator/tests   # also loads the real checkpoint and compares with the Kaggle log
```

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `ModuleNotFoundError: No module named 'laya'` at start-up | The server runs on the global Python. Activate `.venv` and use `python -m uvicorn`. |
| `router weights not found` | `ORCH_MODEL_DIR` is not set or points at a folder without `model.safetensors`. |
| `sha256 mismatch` | The weights are not `laya-ft-multilingual-a`. |
| `knowledge base not built` or lightweight returns an error | Run `python -m rag.build_kb`, and check that the server sees the same `RAG_STORE_DIR` and `RAG_EMBEDDER` as the build. |
| UI shows "Sign in through the Navisio host..." | Node was started without `NAVISIO_SESSION_COOKIE=dev`, or the `dev=1` cookie is not set on `localhost:3000`. |
| UI shows "The Navisio API is unavailable" | The backend is not running on port 8000, or `NAVISIO_API_BASE` is wrong. |
| `{"detail":"Not Found"}` in the browser | You opened the API root. Open `:3000` for the app, or `:8000/policies` to test the API. |
| Citations read "Source unavailable" | The UI resolves a citation only inside the active policy, and retrieval currently searches every seeded policy and ignores `selected_policy`. Narrowing retrieval to the selected policy is the open fix. |
| Retrieved passages look unrelated | The knowledge base was built with `RAG_EMBEDDER=fake`. Rebuild with the real embedder. |
