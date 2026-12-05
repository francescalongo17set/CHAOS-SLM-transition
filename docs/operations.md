# Operations: commands, configuration, logs, tests, CI

Step-by-step setup is in [running-locally.md](running-locally.md). This page is the reference.

## Make targets (repository root)

| Command | What it does |
|---|---|
| `make dev` | Backend (real router) on :8000 and UI on :3000. Ctrl-C stops both. Stops early if the router weights are missing. |
| `make stub` | Same with `ORCH_BACKEND=stub` (every question routes to lightweight; no checkpoint needed). |
| `make backend`, `make backend-stub` | Only the API. They set `NAVISIO_TUNER=1`, so the tau tuner is served at `/tuner`. |
| `make frontend` | Only the UI: `npm ci` if `node_modules` is missing, `npm run build`, then start with `NAVISIO_API_BASE=http://localhost:8000 NAVISIO_SESSION_COOKIE=dev NAVISIO_DEV_LOGIN=1`. |
| `make model` | One-off: copy the router checkpoint to `~/navisio-models/laya-ft-multilingual-a` (symlink for the 644 MB weights). `MODEL=...` overrides the folder. |
| `make install` | `npm ci` in the UI. |
| `make test` | `pytest -q api` and the UI tests. (The full Python suite is plain `pytest -q`.) |

The Makefile uses `.venv/bin/python` and exports `PYTHONPATH=.:orchestrator/src`.

## Environment variables

| Variable | Used by | Meaning |
|---|---|---|
| `ORCH_BACKEND` | `orch/model.py` | `laya` (default), `modal` (router hosted by `mlops/serve_router.py`; needs `ORCH_URL` and `ORCH_API_KEY`) or `stub` |
| `ORCH_MODEL_DIR` | `orch/model.py` | Checkpoint folder (default: the local training run) |
| `NAVISIO_TAU` | `orch/confidence.py` | tau at start-up, a number in [0, 1] (`0` = confidence override off). Unset = `confidence.json` (0.68) |
| `NAVISIO_TUNER` | `api/app.py` | `1` = serve the tau tuner (`/tuner`, `/tuner/*`), which can also change tau live. No authentication: dev only |
| `RAG_EMBEDDER` | `rag/embedding` | `bge` (default) or `fake` |
| `RAG_STORE_DIR` | `rag/config.py`, `rag/kb.py` | Store folder (default `rag/store_data`). `base/` holds the seeded policies; `attachments/` holds every user's private library (PDF passages and vectors, no original files). Back it up and delete it with the same care as user data. |
| `LOG_LEVEL` | `api/logs.py` | `INFO` (default), `WARNING` silences request blocks |
| `PYTHONPATH` | uvicorn | Must contain `.` and `orchestrator/src` |
| `NAVISIO_API_BASE` | UI proxy | Backend URL; unset = demo mode |
| `NAVISIO_SESSION_COOKIE` | UI proxy | Name of the session cookie forwarded to the backend |
| `NAVISIO_DEV_LOGIN` | `server/local.mjs` | `1` = add the dev cookie automatically (local development only) |
| `PORT` | `server/local.mjs` | UI port (default 3000) |
| `USE_TF=0` | set by `orch/model.py` if unset | `laya` imports can hang with TensorFlow installed |

There is no variable for the confidence weights, k, or the answer-writer backend (constants in code or `confidence.json`). tau can be changed live from the tuner (not persisted).

## Backend logs

One block per `POST /answers`, printed to the backend terminal (format and a full example: [running-locally.md](running-locally.md)). Per request: the question (first 200 characters), safety result, the router's probabilities per head (raw top 3 and the calibrated top), the confidence D and tau, the dispatcher rule (R1 to R6, see [orchestrator.md](orchestrator.md)) and the route with its reason, the branch result (answer length, sources) with its time, verification, and the total time. Warnings and errors are prefixed with `!!` and include tracebacks (`log.exception`). Loggers: `api`, `pipeline`, `orch` (set up in `api/logs.py`). The `rag` logger writes the stage-2 retrieval trace at INFO but has no handler, so that trace is **not printed** today (add `"rag"` to the list in `api/logs.py` to see it).

Limits: logs go to stdout only, nothing is stored, and the **question text is logged in clear**. There is no prediction log for recalibration.

## Tests

| Where | Run | What |
|---|---|---|
| `pipeline/tests`, `rag/tests`, `orchestrator/tests`, `api/tests` | `pytest -q` from the root | About 125 tests, with the stub router and the fake embedder, no model needed. `pyproject.toml` sets `pythonpath` and deselects `slow`. |
| `-m slow` | `pytest -m slow` | 6 tests: the real router and embedder, the chunker parity check against the data build (needs the PDFs). |
| `ui/navisio-policy-desk` | `npm test` | 6 Node tests for the proxy |
| `orchestrator/baselines`, `orchestrator/fine-tuning`, `orchestrator/confidence` | their own folders | Own environments; not run by the root `pytest` |

The architecture test (`pipeline/tests/test_pipeline.py`) fails if a system imports another system or `pipeline/`.

## CI (`.github/workflows/tests.yml`)

On every push and pull request: Python 3.11, `pip install pytest numpy pymupdf fastapi httpx python-multipart` (a subset of `requirements.txt`: no `laya`, torch or sentence-transformers), `pytest -q`. It does **not** run: the UI tests, the UI build, the slow tests, the experiment folders, or anything with the real model or the real knowledge base. A broken UI or a regression visible only with the real router passes CI.

## Repository hygiene

- The weights and the knowledge base are not in git; a new machine runs `make model` (downloads the checkpoint from Hugging Face) and `python -m rag.build_kb`. The two seeded PDFs are in git.
- `ui/navisio-policy-desk/dist/` is committed (generated). Rebuild before committing UI changes.
- Branches: feature branches merge into `main` through pull requests (`feature/...`). Old experiment branches remain on origin (`orchestrator-jev` and `safety-check` are superseded by `feat/safety-check`, which is unmerged).
- User-facing fixed messages (refusal, service unavailable, upload not available) are Italian; the UI's own labels are English.
