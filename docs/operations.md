# Operations: commands, configuration, logs, tests, CI/CD

Step-by-step setup is in [running-locally.md](running-locally.md). This page is the reference.

## Make targets (repository root)

| Command | What it does |
|---|---|
| `make setup` | One-off: `.venv`, the pinned Python packages (`requirements-lock.txt`) and the UI's npm packages. |
| `make kb` | One-off: build the knowledge base from the tracked PDFs into `rag/store_data/` (embeds with the configured `RAG_EMBEDDER`; with `bge` it downloads bge-m3, about 2.5 min). |
| `make dev` | Backend (real router) on :8000 and UI on :3000. Ctrl-C stops both. Stops early if the router weights are missing. |
| `make stub` | Same with `ORCH_BACKEND=stub` (every question routes to lightweight; no checkpoint needed). |
| `make backend`, `make backend-stub` | Only the API. They set `NAVISIO_TUNER=1`, so the tau tuner is served at `/tuner`. |
| `make frontend` | Only the UI: `npm ci` if `node_modules` is missing, `npm run build`, then start with `NAVISIO_API_BASE=http://localhost:8000 NAVISIO_SESSION_COOKIE=dev NAVISIO_DEV_LOGIN=1`. |
| `make model` | One-off: copy the router checkpoint to `~/navisio-models/laya-ft-multilingual-a` (symlink for the 644 MB weights). `MODEL=...` overrides the folder. |
| `make data`, `make data-push` | Fetch the datasets and the built knowledge base from private Hugging Face repos at the pinned revisions (`mlops/transfer_data.py pull`), or upload them and pin the new revision in `.env` (`push`, needs a write token). |
| `make e2e Q="..."` | One question through the whole hosted flow (router, embedder and answer writer on Modal, knowledge base from Hugging Face). Needs the URLs and keys in `.env`. |
| `make backend-check Q="..."` | One question through the backend hosted on Modal, with the key: checks 401 without it, `/policies`, then `/answers`. Needs `BACKEND_URL` and `NAVISIO_API_KEY` in `.env`. |
| `make ui-check Q="..."` | The same through the UI hosted on Modal, as the browser asks it: checks the key is not in the page or its script, live mode, `/api/v1/policies`, then `/api/v1/answers`. Needs `UI_URL` and `NAVISIO_API_KEY` in `.env`. |
| `make update-check`, `make update` | Compare every pinned Hugging Face asset with its latest revision. `update-check` only reports; `update` also rewrites every reference. See [Pinned Hugging Face assets](#pinned-hugging-face-assets). |
| `MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_backend.py` | Deploy the backend API to Modal (`navisio-backend`, tuner included). Needs the Modal secrets `navisio-backend` (the service URLs and keys, `NAVISIO_API_KEY`) and `huggingface`. No make target. Normally the `deploy` workflow does it on merge; by hand only for a first deploy or an emergency. |
| `MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_ui.py` | Deploy the UI to Modal (`navisio-ui`): builds `dist/` in the image and proxies to the hosted backend. Reads `BACKEND_URL` and `NAVISIO_API_KEY` from `.env` at deploy time (no Modal secret to create); the dev login is on (known-issues #38). No make target. Normally the `deploy` workflow does it on merge. |
| `make install` | `npm ci` in the UI. |
| `make test` | The full Python suite (`pytest -q`) and the UI tests. |

The Makefile uses `.venv/bin/python` and exports `PYTHONPATH=.:orchestrator/src`. Everything in `.env` (git-ignored, template `.env.example`) becomes an environment variable of every `make` command.

## Environment variables

| Variable | Used by | Meaning |
|---|---|---|
| `ORCH_BACKEND` | `orch/model.py` | `laya` (default), `modal` (router hosted by `mlops/serve_router.py`; needs `ORCH_URL` and `ORCH_API_KEY`) or `stub` |
| `ORCH_MODEL_DIR` | `orch/model.py` | Checkpoint folder (default: the local training run) |
| `NAVISIO_TAU` | `orch/confidence.py` | tau at start-up, a number in [0, 1] (`0` = confidence override off). Unset = `confidence.json` (0.68) |
| `NAVISIO_TUNER` | `api/app.py` | `1` = serve the tau tuner (`/tuner`, `/tuner/*`), which can also change tau live. Protected only by `NAVISIO_API_KEY` |
| `NAVISIO_API_KEY` | `api/app.py`, UI proxy | When set, the API requires `Authorization: Bearer <key>` and the UI proxy sends it. Unset = no authentication (local dev; `make backend` and `make dev` clear it for the local API). On Modal it comes from the secret `navisio-backend` |
| `RAG_EMBEDDER` | `rag/embedding` | `modal` (default: bge-m3 hosted by `mlops/serve_embedder.py`; needs `EMBED_URL` and `EMBED_API_KEY`), `bge` (bge-m3 in the backend process) or `fake` (tests) |
| `EMBED_URL`, `EMBED_API_KEY`, `EMBED_BATCH`, `EMBED_TIMEOUT_S` | `rag/embedding/remote.py` | The hosted embedder: URL printed by `modal deploy`, the `VLLM_API_KEY` secret, texts per request (32), seconds to wait (300; the first call after idle is a cold start) |
| `LIGHTWEIGHT_BACKEND`, `LIGHTWEIGHT_URL`, `LIGHTWEIGHT_API_KEY`, `LIGHTWEIGHT_MODEL` | `lightweight/src/run.py` | The answer writer: `modal` (default; hosted by `mlops/serve_modal.py`, needs the URL and the key) or `stub` (placeholder text, no network). Model name defaults to `lightweight-writer` |
| `RAG_STORE_DIR` | `rag/config.py`, `rag/kb.py` | Store folder (default `rag/store_data`). `base/` holds the seeded policies; `attachments/` holds every user's private library (PDF passages and vectors, no original files). Back it up and delete it with the same care as user data. |
| `HF_TOKEN` | `mlops/*.py` | Hugging Face token: read access to the private repos for `make data` and `make update`, write access for `make data-push` |
| `DATA_<NAME>_REPO`, `_DIR`, `_IGNORE`, `_REV` | `mlops/transfer_data.py` | Per dataset (`KB`, `ROUTER`, `WRITER`, `GOLDEN`): Hub repo, local folder, excluded globs, pinned commit. Template and committed pins: `.env.example`; `.env` (git-ignored) overrides it |
| `LOG_LEVEL` | `api/logs.py` | `INFO` (default), `WARNING` silences request blocks |
| `PYTHONPATH` | uvicorn | Must contain `.` and `orchestrator/src` |
| `NAVISIO_API_BASE` | UI proxy | Backend URL; unset = demo mode |
| `NAVISIO_SESSION_COOKIE` | UI proxy | Name of the session cookie forwarded to the backend |
| `NAVISIO_DEV_LOGIN` | `server/local.mjs` | `1` = add the dev cookie automatically (local development, and the hosted UI until there is a real login) |
| `PORT` | `server/local.mjs` | UI port (default 3000) |
| `HOST` | `server/local.mjs` | Address the UI listens on (default `127.0.0.1`; `0.0.0.0` on Modal) |
| `USE_TF=0` | set by `orch/model.py` if unset | `laya` imports can hang with TensorFlow installed |

There is no variable for the confidence weights, k, or the answer-writer backend (constants in code or `confidence.json`). tau can be changed live from the tuner (not persisted).

## Backend logs

One block per `POST /answers`, printed to the backend terminal (format and a full example: [running-locally.md](running-locally.md)). Per request: the question (first 200 characters), safety result, the router's probabilities per head (raw top 3 and the calibrated top), the confidence D and tau, the dispatcher rule (R1 to R6, see [orchestrator.md](orchestrator.md)) and the route with its reason, the branch result (answer length, sources) with its time, verification, and the total time. Warnings and errors are prefixed with `!!` and include tracebacks (`log.exception`). Loggers: `api`, `pipeline`, `orch` (set up in `api/logs.py`). The `rag` logger writes the stage-2 retrieval trace at INFO but has no handler, so that trace is **not printed** today (add `"rag"` to the list in `api/logs.py` to see it).

Limits: logs go to stdout only, nothing is stored, and the **question text is logged in clear**. There is no prediction log for recalibration.

## Tests

| Where | Run | What |
|---|---|---|
| The `testpaths` in `pyproject.toml` (pipeline, quick_reply, safety, mlops, rag, orchestrator, api, lightweight, golden set) | `pytest -q` from the root | About 315 tests, with the stub router and the fake embedder, no model needed. `pyproject.toml` sets `pythonpath` and deselects `slow` and `live`. |
| `-m slow` | `pytest -m slow` | 6 tests: the real router and embedder, the chunker parity check against the data build (needs the PDFs). |
| `ui/navisio-policy-desk` | `npm test` | Builds the UI, then 10 Node tests for its server and proxy |
| `orchestrator/baselines`, `orchestrator/fine-tuning`, `orchestrator/confidence` | their own folders | Own environments; not run by the root `pytest` |

The architecture test (`pipeline/tests/test_pipeline.py`) fails if a system imports another system or `pipeline/`. The `tests` workflow runs all of these on every pull request, except the experiment folders and `-m live`; each slow test only when its files change ([CI/CD](#cicd-githubworkflows)).

## CI/CD (`.github/workflows/`)

`main` is what runs on Modal. A change reaches Modal through a pull request: `tests` runs on it, a person merges it, `deploy` puts it live.

| Workflow | When | What |
|---|---|---|
| `tests` | every pull request | Python tests (`pytest`, the `testpaths` in `pyproject.toml`), UI build and tests (`npm test`), and each slow test only when the files it checks change (knowledge base build, chunk parity, real embedder, real router). Not run: the experiment folders and anything that calls Modal. Free: GitHub runners, no Modal. |
| `deploy` | merge into `main`, or Run on `main` with one app | Deploys only the Modal apps built from a file the merge changed (`mlops/deploy_plan.py`: tests never count; `.env.example` counts for the backend only on its `DATA_KB_*` lines), in the order router, embedder, writer, then backend, then UI. Checks each deployed app directly, without a full question (`mlops/deploy_check.py`; `backend_check.py` and `ui_check.py` with no question) and runs `modal app rollback` on an app that fails its check; the apps after it are not deployed. The embedder job stops if the embedder model changed. Started from any branch but `main`, it stops. |
| `update-assets` | daily 06:00 UTC, or Run | Moves the pins of the router, the writer adapter and the 4 datasets to their latest Hugging Face commit in one pull request (branch `update-assets`); you merge it and `deploy` follows. See [Pinned Hugging Face assets](#pinned-hugging-face-assets). |

How each kind of change goes live:

| Change | You do | Then automatically |
|---|---|---|
| Code of an app (backend, UI, router or embedder code, a `serve_*.py`) | Open a pull request, merge it | `tests`, then `deploy` of that app only |
| New router weights or writer adapter on Hugging Face | Merge the `update-assets` pull request. New router weights: first add their training run to it (below) | `deploy` of the router or the writer |
| New knowledge base | `make kb && make data-push` (needs a write token) | The next daily `update-assets` pull request; its merge redeploys the backend |
| New training or evaluation data on Hugging Face | Merge the `update-assets` pull request | Nothing is deployed (no app uses them) |

Manual steps (never automatic):

- **New router weights**: commit their training run in `orchestrator/fine-tuning/runs/laya/<run>/` (`run.json` with `weights_sha256`, and `test.jsonl`) on the `update-assets` branch; without it the slow router test fails.
- **New embedder model** (`rag/config.py`): a knowledge base migration (rebuild the base, re-embed users' uploaded PDFs from their stored chunk text, switch, keep the old index for rollback). Not built; `deploy` refuses it ([known-issues #43](known-issues.md)).
- **New writer base model**: retrain the adapter on Kaggle, then the adapter goes through `update-assets`.
- **A skipped or failed deploy**: Run `deploy` on `main` for the app ([known-issues #39](known-issues.md)).
- **A full question through the hosted stack**: `make backend-check Q="..."` or `make ui-check Q="..."` (wakes every app, the writer's GPU included).

Known limits: [known-issues](known-issues.md) #39 (a deploy can be skipped), #40 (rollback is per app), #41 (a README-only model commit redeploys), #42 (writer check not verified live), #44 (`main` is not protected), #45 (`update-assets` can stop silently).

Setup (repository settings; only the repository owner can change them):

- Secrets: `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`, `HF_TOKEN` (reads the private Hugging Face repos), `VLLM_API_KEY` (the key of the Modal secret `navisio-vllm-key`, shared by router, embedder and writer), `NAVISIO_API_KEY`, `ASSETS_PR_TOKEN`.
- `ASSETS_PR_TOKEN`: a fine-grained personal access token of the repository owner, for this repository only, with Contents, Pull requests and Workflows read and write. A collaborator cannot create one for this repository.
- Variables: `ORCH_URL`, `EMBED_URL`, `LIGHTWEIGHT_URL`, `BACKEND_URL`, `UI_URL` (the Modal URLs, as in `.env`).
- Rotating a key: change it in Modal and in the GitHub secret together, or the deploy checks fail.

## Pinned Hugging Face assets

Every model and dataset the hosted flow uses is pinned to a commit. `python mlops/update_assets.py` (`make update-check`) lists them against the latest commit on the Hub; with `--write` (`make update`) it also moves every reference. It reads each pin from one line, replaces the old value (the commit, its 8-character form and, for weights, the sha256) in every tracked text file by exact match, and exits with an error if an old value is left anywhere except `runs/` and `runs-local/` (records of finished runs). No model is involved: the new values come from the Hub's metadata.

| Asset | Pin lives in | Updated by the script |
|---|---|---|
| Router weights `antoniop-dev/laya-ft-multilingual-a` | `mlops/serve_router.py` (`REV`), `Makefile` (`HF_REV`), `tests.yml`; sha256 in `orchestrator/src/orch/model.py` | Yes. New weights need their training run committed in `orchestrator/fine-tuning/runs/laya/<run>/` (`run.json` with `weights_sha256`, and `test.jsonl`): the slow router test compares the model with the log of the run whose `weights_sha256` is the pinned one, and fails if there is none |
| Writer adapter `aexomir/qwen-3.5-4b-lora-b` | `mlops/serve_modal.py` (`ADAPTER_REV`) | Yes |
| Writer base `unsloth/Qwen3.5-4B` | `mlops/serve_modal.py` (`BASE_REV`) | Reported only: the adapter was trained on this base |
| Embedder `BAAI/bge-m3` | `rag/config.py` | Reported only: the knowledge-base vectors were built with it |
| Datasets `kb`, `router`, `writer`, `golden` | `.env.example` (`DATA_<NAME>_REV`) | Yes |

The GitHub workflow `update-assets` (`.github/workflows/update-assets.yml`) does this daily on `main`: it runs the script and, if a pin moved, pushes the branch `update-assets` and opens a pull request with the report (or updates the open one). `tests` runs on it; merging it runs `deploy`. It pushes with the secret `ASSETS_PR_TOKEN` (a personal access token: pushes made with the default token start no workflow, and the router pin is also in `tests.yml`, so the token needs the workflow permission) and reads the private repos with `HF_TOKEN`. It does not run `mlops/parity_check.py`.

## Repository hygiene

- The weights and the knowledge base are not in git; a new machine runs `make model` (downloads the checkpoint from Hugging Face) and `make data` (the knowledge base and datasets, pinned on Hugging Face) or `python -m rag.build_kb`. The two seeded PDFs are in git.
- `ui/navisio-policy-desk/dist/` is generated and not tracked; `npm start`, `npm test`, `make dev` and `make frontend` build it.
- Branches: feature branches merge into `main` through pull requests (`feature/...`); a direct push to `main` deploys without `tests` (`main` is not protected, known-issues #44). Old experiment branches remain on origin (`orchestrator-jev` and `safety-check` are superseded by `feat/safety-check`, merged in #40).
- User-facing fixed messages (refusal, service unavailable, upload not available) are Italian; the UI's own labels are English.
