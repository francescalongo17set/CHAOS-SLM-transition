# CHAOS-SLM-transition

Small language models (SLMs) for an Italian insurance assistant. The repo covers three parts:

1. **Synthetic data**: Italian records built from three insurance PDFs.
2. **Orchestrator**: a model that reads a user request and decides how to handle it (the router).
3. **Answer writer**: a model that answers questions from retrieved policy text (QA).

Last updated: 4 Dec 2026. Documentation index: [docs/README.md](docs/README.md).

## Pipeline

Each system has its own folder and one entry point `run(XIn) -> XOut`, typed in `contracts/`. See [docs/pipeline.md](docs/pipeline.md) and [CONTRIBUTING.md](CONTRIBUTING.md). The orchestrator (fine-tuned Laya router, confidence and dispatcher) and the RAG retrieval are real; quick reply, the answer writer, agentic and verification are stubs. Safety is real except its semantic injection classifier, which is a stub until `safety/config.yaml` sets a real `scorer.provider` ([known issue 35](docs/known-issues.md)). Each block can be real or stubbed independently (`make dev PRESET=hosted|offline|ui`, or `ROUTER= EMBEDDER= WRITER= SAFETY=`; `make stack` shows the result, see [docs/running-locally.md](docs/running-locally.md)). To run everything locally: `make setup && make kb && make model && make dev`, details in [docs/running-locally.md](docs/running-locally.md).

## Repository layout

| Path | What it holds |
|---|---|
| [`data-generation/`](data-generation/) | Specs (`instructions/`) and the data build (`data/`): code, chunks, plan, final datasets, data card |
| [`orchestrator/baselines/`](orchestrator/baselines/) | Zero-shot baselines for the orchestrator: shared package, Kev and Laya pipelines, run logs and reports |
| [`orchestrator/fine-tuning/`](orchestrator/fine-tuning/) | Fine-tuning of the best baseline (Kev-0.8B): shared data step, training and calibration code, plans |
| [`lightweight/`](lightweight/) | RAG + answer writer. Retrieval is real (through `rag/`); the answer writer is a stub in `src/run.py`. The model to plug in is Qwen3.5-4B LoRA run B (78.9% on the test set): shared data step and scoring (`fine-tuning/common/`), Kaggle notebooks, zero-shot baselines (Qwen, Llama) and run logs |
| [`rag/`](rag/) | Shared RAG module (parse, chunk, embed, store, retrieve) used by `lightweight` and `agentic`. Build the seeded store with `python -m rag.build_kb`. Plan and deviations: [docs/rag-implementation-plan.md](docs/rag-implementation-plan.md) |
| [`contracts/`](contracts/) | Typed In/Out of every system, with examples |
| [`pipeline/`](pipeline/) | The only code that composes systems |
| [`orchestrator/src/`](orchestrator/src/) | The orchestrator: Laya router (`model.py`), confidence (`confidence.py`), dispatcher (`dispatcher.py`), composed in `run.py`. Real |
| [`api/`](api/) | FastAPI service the UI calls (`GET /policies`, `POST /answers`); translates between the UI and `pipeline` |
| [`quick_reply/`](quick_reply/), [`agentic/`](agentic/), [`verification/`](verification/) | One system each (stubs) |
| [`safety/`](safety/) | Input/history guards, limits, rate limits, RAG chunk screening; semantic scorer stubbed by default |
| [`ui/`](ui/) | `navisio-policy-desk`: the React broker UI with its Node proxy. `app.py` (Gradio) is a stub |
| [`.github/workflows/`](.github/workflows/) | CI/CD: `tests` on every pull request, `deploy` to Modal on merge into `main` (only the apps a change touches, checked, rolled back on failure), `update-assets` daily pull request for new Hugging Face versions ([operations](docs/operations.md#cicd-githubworkflows)) |
| [`mlops/`](mlops/) | Modal hosting of the router, embedder, answer writer, backend API and UI; dataset push/pull on Hugging Face (`transfer_data.py`); the end-to-end hosted check (`e2e.py`); `update_assets.py` moves every pinned Hugging Face revision to the latest ([operations](docs/operations.md#pinned-hugging-face-assets)) |

## 1. Data (`data-generation/`)

- **Goal:** 4,500 synthetic Italian records: Dataset 1 (3,000 router examples) and Dataset 2 (1,500 question-answer examples), written by sub-agents from three insurance PDFs (Zurich Salute, Generali Immagina Adesso, Zurich Impresa). Zurich Impresa is kept for the test split only.
- **Spec:** `instructions/Guideline_book_v0.2_...md`. It wins over the older files in `instructions/`.
- **Status:** the build is finished (stages 0 to 10) with 4,473 of 4,500 records. All records are draft: `verified: false`.
- **Datasets:**
  - `data/final/` is v1: 5 routes (`lightweight`, `agentic`, `clarification`, `refuse`, `quick_reply`).
  - `data/final_v2/` is v2: 4 routes. The `clarification` route is gone and the agent gathers missing information itself. v2 is built from v1 by `data/code/make_v2.py`.

| v2 split | router | QA |
|---|---|---|
| train | 2,092 | 842 |
| validation | 298 | 150 |
| test | 593 | 493 |

- **Docs:** `data/HANDOFF.md` (full build history, read first), `data/final/data_card.md` (labels, risks, deviations), `data/quality_report.md`.
- **Not in git:** the source PDFs (`data/raw/`), extracted text and the embedding matrices. Put the PDFs back under `data/raw/` to rebuild.

## 2. Orchestrator baselines (`orchestrator/baselines/`)

The orchestrator reads one request, the conversation history and the available documents. It outputs `scope_check`, `feature_classification` and `complexity_estimation`, each with a confidence. A deterministic dispatcher turns these into a route.

Round 1 asks how ready-made decision models behave on our data with no training. v2 is the current setup: 4 routes and 3 questions answered in one call per row.

Test set, 593 rows, one run each (v2):

| | Kev-0.8B | Laya |
|---|---|---|
| route accuracy / macro-F1 | **0.654** / 0.550 | 0.415 / 0.421 |
| scope / feature / complexity accuracy | 0.788 / 0.663 / 0.727 | 0.649 / 0.337 / 0.523 |
| refuse recall | 0.126 | 0.411 |
| mean latency | 286 ms | 32.5 ms |

- The scope, feature and complexity labels are identical to v1. The route rise comes from dropping the weak clarification question, not from a better model. v1 and v2 route metrics are not comparable.
- Kev-4B and Kev-9B were run on v1 only (zero-shot). Nimble was dropped (decision C-34).
- Details: `runs/RUNS_REPORT_v2.md` and `runs/RUNS_REPORT.md`.
- Start from `plans/HANDOFF.md`, then `handbook/README.md`. The decisions log (`handbook/01-decisions-log.md`) is the source of truth.

## 3. Fine-tuning (`orchestrator/fine-tuning/`)

- Shared data step, Kev-0.8B training and calibration code, and the Kaggle notebook are written and tested locally.
- **No full fine-tuning run exists yet.** Only the smoke stages have run.
- The code and plans are still on dataset v1. Decide whether to rebuild the data step for v2 before running more.
- Laya and Kev-4B fine-tuning have not started.
- Start from `plans/HANDOFF.md`.

## 4. Answer writer (`lightweight/`)

- Qwen3.5-4B with a LoRA adapter writes a JSON answer (`risposta`, `fonte`, `chunk_ids`) from the 5 passages retrieved by bge-m3, or `Non indicato nei documenti.`.
- Run B trained on 753 rows of the v2 train split, evaluated once on the 493 test questions (Zurich Impresa). Llama-3.2-3B is kept as a zero-shot benchmark only.

| test, 493 questions | Llama-3.2-3B zero-shot | Qwen3.5-4B zero-shot | Qwen3.5-4B + LoRA run A | **Qwen3.5-4B + LoRA run B** |
|---|---|---|---|---|
| accuracy (automatic estimate) | 16.6% | 67.1% | 74.4% | **78.9%** |
| right fact in the answer (of 396) | 145 | 284 | 287 | **304** |
| mean latency per answer (T4) | 6.7 s | 7.5 s | 5.9 s | **5.0 s** |
| valid JSON | 250 | 458 | 489 | **493** |
| correct abstention (of 97) | 2 | 83 | 90 | **93** |
| answer with aligned citation (of 396) | 108 | 306 | 349 | **361** |

- Run B (5 retrieved chunks in the training prompt, 3 epochs, best epoch kept) is the chosen answer writer. It beats zero-shot Qwen and run A on accuracy (paired McNemar p < 0.001 and p = 0.001) and, unlike run A, also finds the right fact more often.
- The weak spot is multi-fact questions where retrieval misses part of the evidence: the next step is in retrieval, not training.
- The data step is rebuilt in code and checked byte for byte against the files used on Kaggle; every summary is recomputed from the committed predictions by `pytest`.
- `lightweight/src/run.py`: retrieval is wired in (`rag/`, same chunks as the data build, checked by `rag/tests/test_parity.py`); the answer writer is still a stub, run B is not plugged in yet.
- Start from [`lightweight/README.md`](lightweight/README.md).

## Working rules

- Read the `HANDOFF.md` of the part you touch first. Where sections of a document disagree, the highest-numbered section wins.
- Stop and ask when a handbook item is marked `PENDING`. Keep the docs in sync with the code.
- Changes reach Modal only through a pull request into `main`: `tests` runs on it, its merge runs `deploy`.
- Test data is used once per model. Zurich Impresa chunks stay in test only.
- Training runs on free Kaggle T4 GPUs. Run logs live in `runs/` and are tracked. Model weights, caches, `dist/` bundles and virtual environments are git-ignored.
- Each of `orchestrator/baselines/` and `orchestrator/fine-tuning/` has its own Python environment and tests (`pytest`).
