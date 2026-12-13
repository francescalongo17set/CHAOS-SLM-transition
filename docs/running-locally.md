# Running the backend and the UI locally

How to start the whole stack on one machine: the Python backend (router, RAG, API) and the Node UI. Written 3 Dec 2026 from a real run on a Mac. Quick reply, the answer writer, agentic and verification are still stubs, so a lightweight question returns "[lightweight stub] ... (5 passages retrieved)" plus the real retrieved sources.

```
browser :3000  ->  Node UI server  ->  FastAPI backend :8000  ->  pipeline  ->  router (Laya) + RAG (bge-m3) + stubs
```

## What you need

- Python 3.11 (the router library `laya` was tested on 3.11), Node 20+.
- About 3 GB of RAM for the router plus the embedder, and several GB of disk for model caches (bge-m3 about 2.3 GB, torch).
- The router checkpoint `laya-ft-multilingual-a` (about 650 MB, not in git, see "Router checkpoint" below).
- The policy PDFs under `data-generation/data/raw/`. They are in git, so there is nothing to copy: Zurich Salute and Generali Immagina Adesso build the knowledge base, and Zurich Impresa is there to try the PDF upload with (see "Try the PDF upload").

All commands run from the repository root unless a `cd` is shown.

## Quick start (the four commands)

```bash
make setup   # .venv + exact Python packages (requirements-lock.txt) + npm ci for the UI
make kb      # knowledge base from the tracked PDFs (downloads bge-m3, about 2.5 min)
make model   # router weights from Hugging Face (650 MB, sha256 checked)
make dev     # backend :8000 + UI :3000, then open http://localhost:3000
```

Each of the first three is once per machine. `make dev` and the backend targets stop with the fix if the weights or the knowledge base are missing. Without the weights, `make stub` runs the same stack with a fixed fake router.

The embedder and the answer writer default to the copies hosted on Modal, so before `make kb` or `make dev` copy `.env.example` to `.env` and fill `EMBED_URL`, `EMBED_API_KEY`, `LIGHTWEIGHT_URL` and `LIGHTWEIGHT_API_KEY` (everything in `.env` reaches every `make` command; `make data` then fetches the knowledge base and datasets pinned on Hugging Face, with `HF_TOKEN`). To stay fully local, set `RAG_EMBEDDER=bge` (bge-m3 in the process) and `LIGHTWEIGHT_BACKEND=stub`. All variables: [operations.md](operations.md). The comments at the top of the `Makefile` say the same in short. Sections 1 to 4 below explain each step and the manual equivalents.

## 1. Python environment (once): `make setup`

`make setup` creates `.venv` (with `python3.11`, override with `PYTHON=...`), installs the exact versions in `requirements-lock.txt`, runs `npm ci` for the UI and checks the imports. By hand:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -c "import laya, fastapi, uvicorn, sentence_transformers; print('ok', laya.__version__)"
```

The last line must print `ok 0.4.31`. `requirements.txt` lists what the stack needs (with `laya` pinned); `requirements-lock.txt` is the frozen result of installing it on 5 Dec 2026 and is what everyone should use, because unpinned installs already drifted (a newer FastAPI broke the tests once). To change a dependency, edit `requirements.txt`, install it in a clean venv, run the tests and refresh the lock with `pip freeze`. Always start the server with `python -m uvicorn`, never the bare `uvicorn`: a global `uvicorn` on your PATH uses the global Python and will not see the packages installed in `.venv`.

## 2. Knowledge base (once): `make kb`

The knowledge base is the search index over the seeded policies. It is built into `rag/store_data/` (git-ignored) and the server reads it from there.

Real embeddings (bge-m3, what you want for judging retrieval): `make kb`, or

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

## 3. Router checkpoint (once): `make model`

The router is the fine-tuned Laya. Its weights (644 MB) are not in git. They are public on Hugging Face: [`antoniop-dev/laya-ft-multilingual-a`](https://huggingface.co/antoniop-dev/laya-ft-multilingual-a), pinned in the Makefile (`HF_REV`). No account or token is needed. Run:

```bash
make model
```

It downloads the checkpoint to `~/navisio-models/laya-ft-multilingual-a` and checks its sha256 (`d0f3f358...`, also checked at load). If the training run is on your machine (`orchestrator/fine-tuning/runs/laya/.../checkpoint/`), `make model` copies from there instead. Loading the checkpoint makes `laya` rewrite `tokenizer/tokenizer_config.json` inside the folder, which is tracked in git for the training run, so never serve from the tracked folder. By hand, from a local training run:

```bash
SRC="$PWD/orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/checkpoint"
DST="$HOME/navisio-models/laya-ft-multilingual-a"
mkdir -p "$DST"
cp -r "$SRC/encoder" "$SRC/tokenizer" "$SRC/rl_agent_config.json" "$DST/"
ln -sf "$SRC/model.safetensors" "$DST/model.safetensors"
```

Put `export ORCH_MODEL_DIR="$HOME/navisio-models/laya-ft-multilingual-a"` in the terminal that starts the server. To run without the model, set `ORCH_BACKEND=stub`: the router then returns a fixed "simple lookup, confident" decision for every question.

## 4. Start everything with make

From the repository root:

```bash
make dev     # backend (real router) on :8000 + UI on :3000, Ctrl-C stops both
make stub    # same, with the stub router: no checkpoint needed
```

`make dev` stops early if the router weights are missing (run `make model`) or the knowledge base is not built (run `make kb`); `make stub` and `make backend` check the knowledge base too. The first `make frontend` also runs `npm ci` and builds the UI. Then open `http://localhost:3000`: there is nothing else to set up. `make setup` already ran `npm ci`. `make help` lists the other targets (`backend`, `frontend`, `install`, `test`).

The UI refuses to call the backend without a credential, because in production the Navisio host signs the user in. Locally there is no host, so `make` starts the UI with `NAVISIO_DEV_LOGIN=1`, which makes the local Node server add the session cookie (`NAVISIO_SESSION_COOKIE=dev`) to each request. This lives only in `ui/navisio-policy-desk/server/local.mjs`; the production code path is unchanged.

The private library works: PDFs uploaded from the UI go to `rag/store_data/attachments/` (git-ignored), per user. In local dev the user is the fixed dev login, so everyone on that machine shares one library. To try it without touching your store, set `RAG_STORE_DIR` to a copy of `rag/store_data`.

### Choose what is real and what is stubbed

Every block can run for real or as a stub. Pick per block on the command line; whatever you leave out keeps the value from `.env`, then the default:

```bash
make dev ROUTER=modal EMBEDDER=bge WRITER=stub SAFETY=local
make dev PRESET=hosted      # router, embedder and writer on Modal, safety guard in this process
make dev PRESET=offline     # router, embedder and safety guard in this process, stub writer: no credentials, no network after the downloads
make dev PRESET=ui          # stub router, writer and safety (embedder as in .env): UI work and a first look
make dev PRESET=offline WRITER=modal   # a preset, with one block overridden
make stack                  # print the result without starting anything
```

| Block | Variable | Values | Needs |
|---|---|---|---|
| Router | `ROUTER` (`ORCH_BACKEND`) | `laya` (in process), `modal`, `stub` | `laya`: `make model`; `modal`: `ORCH_URL`, `ORCH_API_KEY` |
| Embedder | `EMBEDDER` (`RAG_EMBEDDER`) | `modal`, `bge` (in process), `fake` | `modal`: `EMBED_URL`, `EMBED_API_KEY`; `fake` gives toy vectors, never use it with the real knowledge base |
| Answer writer | `WRITER` (`LIGHTWEIGHT_BACKEND`) | `modal`, `stub` | `modal`: `LIGHTWEIGHT_URL`, `LIGHTWEIGHT_API_KEY` |
| Safety guard | `SAFETY` (`SAFETY_SCORER`) | `stub`, `local` (= `horizon_small`), `prompt_guard_2` | `make safety-model` (560 MB, once); runs in the backend process, on CPU about 25 ms per question and 350 ms for 3,000 characters |
| Quick reply, agentic, verification | none | stub only | no real implementation yet |

`make dev`, `make stub` and `make backend` print the same table (the output of `make stack`) first and stop, with what is missing, when a chosen backend lacks its URL, key or weights. `make stub` is `make dev ROUTER=stub`.

Safety has no Modal app of its own: it runs inside the backend (the Modal-hosted backend runs it too). `SAFETY=local` loads `Horizon-Labs/prompt-injection-guard-small` (141M parameters, about 0.7 GB of memory) inside the backend, at server start. It is a classifier for prompt injection; the syntactic guards, limits and rate limits are on whatever you choose, only the classifier is switched. With `SAFETY=local` the make file sets `SAFETY_TIMEOUT_MS=2000` (the committed 300 ms is meant for a GPU); `SAFETY_DEVICE=cpu|cuda|auto` and `SAFETY_TIMEOUT_MS` can be set in `.env` or the shell, and they override `safety/config.yaml`. For production set `scorer.provider`, `allow_stub: false` and a pinned `scorer.revision` in that file (or `SAFETY_ENV=production`), see [known-issues.md](known-issues.md) #35.

### Try the PDF upload

Zurich Impresa is tracked in git as the document to upload: `data-generation/data/raw/ZURICH-Zurich_Impresa-SET_INFORMATIVO-8435ac.pdf` (2.2 MB). In the UI open the private library, upload it, then ask something that only it answers (for example about "Zurich Impresa" coverage). It is **not** part of the knowledge base (`make kb` skips it): it is the held-out test document of the data build, so it only enters the store when someone uploads it. Uploads go to `rag/store_data/attachments/`, which is git-ignored; delete the document in the UI or remove that folder to start clean.

## 5. Start the pieces by hand

Use this to run one part alone or to see the exact commands. Terminal 1, backend:

```bash
source .venv/bin/activate
export PYTHONPATH=.:orchestrator/src
export ORCH_MODEL_DIR="$HOME/navisio-models/laya-ft-multilingual-a"
python -m uvicorn api.app:app --port 8000
```

`PYTHONPATH` is needed because the router lives in `orchestrator/src` (pytest gets this from `pyproject.toml`, uvicorn does not). Start-up loads the router (about 10 s) and warms the embedder; wait for `Application startup complete`. Check it: `http://localhost:8000/policies` returns the two policies, `http://localhost:8000/docs` is an interactive page for `POST /answers`. The root answers `{"detail":"Not Found"}` on purpose.

Terminal 2, UI:

```bash
cd ui/navisio-policy-desk
npm ci                # first time only
npm run build         # first time, and after changing files in src/
NAVISIO_API_BASE=http://localhost:8000 NAVISIO_SESSION_COOKIE=dev NAVISIO_DEV_LOGIN=1 npm start
```

Without `NAVISIO_DEV_LOGIN=1` you must set the cookie yourself: open the browser console on `http://localhost:3000`, run `document.cookie = "dev=1; path=/"` and reload (the name `dev` must match `NAVISIO_SESSION_COOKIE`). Without `NAVISIO_API_BASE` the UI runs in demo mode with canned answers about a fictional policy (`HP-2048`) and never calls the backend.

The UI is also hosted on Modal (`mlops/serve_ui.py`, talking to the hosted backend), so nothing needs to run locally. The `deploy` workflow redeploys it when a change to the UI is merged into `main`; by hand: `MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_ui.py`, then open the URL it prints. To run the UI locally against the backend hosted on Modal (`mlops/serve_backend.py`), point it at its URL; the proxy sends `NAVISIO_API_KEY` from `.env`. From the repository root:

```bash
set -a; source .env; set +a; cd ui/navisio-policy-desk && npm run build && NAVISIO_API_BASE=<backend URL> NAVISIO_SESSION_COOKIE=dev NAVISIO_DEV_LOGIN=1 npm start
```

The first question after an idle period can exceed the proxy's 140 s while the hosted services start; ask again after a minute.

## Backend logs

Every `POST /answers` prints one block in the backend terminal. Example:

```
14:58:11  abcdef12  'Qual è il periodo di carenza?'  (history 0)
  safety      ok  [0 ms]
  router      scope      in_scope 0.991 | out_of_scope 0.005 | quick_reply 0.004  =>  in_scope (calibrated 0.959)
              feature    product_policy_analysis 0.960 | ibip_screening 0.009 | client_drafting 0.009 | +3 more  =>  product_policy_analysis (calibrated 0.906)
              complexity simple 0.990 | complex 0.011  =>  simple (calibrated 0.913)
              confidence D=0.933  tau=0.680  [laya-ft-multilingual-a, 41 ms]
  dispatcher  R6 in scope, not sensitive, simple  =>  lightweight (simple_lookup)
  lightweight 75 chars, 5 sources: kb:zurich_salute_p005_c03, ...  [14868 ms]
  verification passed  [0 ms]
  => lightweight  [total 14877 ms]
```

The header line has the time, the first 8 characters of the `requestId` and the question (cut at 200 characters). The probabilities are the model's raw ones (top 3 per head); "calibrated" is the top probability after calibration, the input of the confidence D. The dispatcher line names the rule of the table that fired (R1 to R6, in `orchestrator/src/orch/dispatcher.py`). Requests are served one at a time, so blocks never interleave.

`LOG_LEVEL=WARNING make dev` silences the blocks; warnings and errors are prefixed with `!!`. The setup is in `api/logs.py`.

## Tuning tau by hand

`make backend` (or `make dev`) also serves a dev page at `http://localhost:8000/tuner`. It runs the calibration set (300 questions) through the router once, which takes about a minute the first time, then shows where the dispatcher sends the questions for any tau you set, and lets you open a single question to see the head probabilities, D and the rule that fired. "Apply to dispatcher" sets the tau the running backend uses (or tick "apply on every change"); the change is lost on restart. To start with another value: `NAVISIO_TAU=0.7 make backend`. Reference: [orchestrator.md](orchestrator.md), section "Manual tau". Locally the page has no authentication; do not enable it (`NAVISIO_TUNER=1`) on a shared machine. The Modal-hosted backend serves it at `<backend URL>/tuner` and asks for `NAVISIO_API_KEY`.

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
python -m pytest -q                              # about 125 tests, no model needed (stub router, toy embedder)
python -m pytest -q -m slow                      # real bge-m3 retrieval and the chunker parity test on the three PDFs
python -m pytest -q -m slow orchestrator/tests   # also reproduces the Kaggle log, but only where the training run is on disk (skipped otherwise)
```

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `ModuleNotFoundError: No module named 'laya'` at start-up | The server runs on the global Python. Activate `.venv` and use `python -m uvicorn`. |
| `make dev` says "Router weights missing", or `router weights not found` | `ORCH_MODEL_DIR` is not set or points at a folder without `model.safetensors`. |
| `sha256 mismatch` | The weights are not `laya-ft-multilingual-a`. |
| `make dev` says "Knowledge base not built", or lightweight returns an error | Run `make kb` (`python -m rag.build_kb`), and check that the server sees the same `RAG_STORE_DIR` and `RAG_EMBEDDER` as the build. |
| UI shows "Sign in through the Navisio host..." | Node was started without `NAVISIO_SESSION_COOKIE=dev` and `NAVISIO_DEV_LOGIN=1` (use `make dev`), or you set the cookie by hand and it is missing on `localhost:3000`. |
| UI shows "The Navisio API is unavailable" | The backend is not running on port 8000, or `NAVISIO_API_BASE` is wrong. |
| `{"detail":"Not Found"}` in the browser | You opened the API root. Open `:3000` for the app, or `:8000/policies` to test the API. |
| Citations read "Source unavailable" | Older builds only. The answer now carries the passage text (`excerpt`) and the UI shows it directly. If you still see it, rebuild the UI (`npm run build`). |
| Retrieved passages look unrelated | The knowledge base was built with `RAG_EMBEDDER=fake`. Rebuild with the real embedder. |
