# Integration plan: connecting the parts

> **Update, 6 Dec 2026.** Safety is merged (PR #40; `run_chunks` is real and `user_id` is kept; the semantic scorer is stubbed by default, see known-issues #35) and the answer writer is wired to a hosted Qwen3.5-4B + LoRA (PR #39). Statements below about them being stubs, unmerged or not wired are historical.
>
> **Update, 4 Dec 2026.** Open issue 1 (`selected_policy`) is done for a policy picked in the public library, and the private library, attachments and the public library view are built; see [known-issues.md](known-issues.md) (#13, #18, #33 to #36).
>
> **History.** This page records the decisions of 3 Dec 2026 and the contract changes. The current state is in [architecture.md](architecture.md) and the live list of problems and next steps is in [known-issues.md](known-issues.md); where they disagree, those win.

Audit of `main` at `3414be8` (3 Dec 2026), updated after the work on `feature/orchestrator-serving`. How to run the stack: [running-locally.md](running-locally.md).

## Decisions taken (owner, 3 Dec 2026)

- The router is the fine-tuned **Laya**. Confidence and dispatcher are separate modules from the model serving.
- **Safety, quick reply, refuse, agentic stay stubbed** for now. The answer writer (lightweight) is next: the model is now fine-tuned (Qwen3.5-4B LoRA, run B, see `lightweight/README.md`); wiring it into `lightweight/src/run.py` is still to do.
- Fixed messages are in Italian.
- The Laya checkpoint stays local for now; uploading it to Hugging Face comes later.

## Decisions taken (owner, 7 Dec 2026)

- The backend API is hosted on Modal as its own app (`navisio-backend`, `mlops/serve_backend.py`), next to the router, embedder and writer. It runs the whole pipeline in-process, safety guard included (CPU), and serves the tau tuner.
- One container, one request at a time: the state stays in memory, as locally.
- The store (seeded knowledge base and users' PDFs) is on a Modal Volume and survives restarts; the seeded base is the pinned `DATA_KB_REV`, built into the image.
- The API requires `Authorization: Bearer <NAVISIO_API_KEY>` when that key is set (a key of its own, not the models' shared key). The UI server sends it; the `/tuner` page asks for it. Without the key set (local dev) nothing changes.
- The UI is hosted on Modal as its own app (`navisio-ui`, `mlops/serve_ui.py`): its Node server proxies to the hosted backend with the key, which never reaches the browser. The image runs `npm ci && npm run build`. Nothing needs to run locally.
- Until there is a real login, the hosted UI keeps the dev login (`NAVISIO_DEV_LOGIN=1`): every visitor is the same user and shares one private library, and anyone with the URL can use the backend (known-issues #38).
- The proxy timeout is 140 s (was 45 s), so the first question after idle can wait for the hosted services to start; Modal cuts web requests at 150 s.

## State

| Part | State | Where |
|---|---|---|
| UI | Works, live mode needs the API | `ui/navisio-policy-desk` |
| API | **Done on this branch**: `GET /policies`, `POST /answers`, retries, error handling | `api/` |
| Orchestrator | **Done on this branch**: Laya served in process, confidence D (provisional), v2 dispatcher with the tau override | `orchestrator/src/orch/` |
| RAG | Real. Real knowledge base built and checked (hit@5 98.7% on the QA train+validation sets, optimistic, see the RAG plan) | `rag/` |
| Lightweight | Real retrieval; writer and stage-2 `decide` are stubs in `run.py`. The writer model exists (run B, 78.9% test accuracy vs 67.1% zero-shot) but is not wired | `lightweight/src/run.py`, `lightweight/fine-tuning/` |
| Safety | Stub (question and chunks) | `safety/`; real work on unmerged `origin/feat/safety-check` |
| Quick reply, agentic, verification | Stubs | |

## Done on this branch

- Laya serving: local checkpoint, sha256 check, `ORCH_BACKEND=laya|stub`, `ORCH_MODEL_DIR`. Reproduces the Kaggle log (labels identical, probabilities within 0.008) at about 150 ms (Apple GPU) to 310 ms (CPU) per request.
- `OrchestratorOut.head_probs` added to the contract (for the prediction log and later recalibration).
- Dispatcher oracle test: gold labels give the expected route on every train, validation and test row.
- `pipeline.run_detailed()` and `warmup()`; the refusal text is Italian.
- API with the UI's answer shape, validated requests, idempotent retries, safe errors.

## Open issues

1. **`selected_policy` is ignored by retrieval.** Round 2 searches every seeded policy. The UI resolves a citation only inside the active policy, so cross-policy hits show "Source unavailable". Fix: narrow round 2 to the selected policy (`Scope` gets a `policy` field), fall back to all when none is selected.
2. **Citations display.** Clause ids are chunk ids, so chips read like `§ zurich_salute_p012_c03`, and each document carries a single page number. Needs a UI tweak or a richer source type.
3. **Rewritten question.** The router should also return a standalone question for the writer and the retrieval (`rewritten_question` on `OrchestratorOut`, `pipeline/run.py` passes it on). Not built.
4. **Tau and confidence are provisional.** Formula D and weights 5:1:5 were fitted on synthetic data. The fitted tau (0.9205) sent too much to agentic, so tau is now set by hand to 0.68 on the calibration set (`NAVISIO_TAU`, tuner at `/tuner`). Refit the formula on the human-verified gold set. No refuse gate: 31 of 66 false refusals are high-confidence gold-lightweight rows.
5. **`available_docs`.** The router sees the two seeded policies. Attachments were not in its training data.
6. **Agentic is empty** and receives every sensitive, complex or low-confidence request. An interim fallback (lightweight with the full `gather` loop, status `review`) is proposed.
7. **Safety, when it lands.** The unmerged `feat/safety-check` branch drops `attachments` and `session_id` from the context it returns, has no `run_chunks`, and its policy allowlist holds placeholders (`POLICY_1`), so real policy ids would be blocked. Attachments are also ingested before the question's safety check; they should be ingested after it. The UI has no attachment upload and the API no `/attachments` yet.
8. **Stale branches.** `orchestrator-jev` and `safety-check` (10 Nov) are superseded. The fine-tuning handoff says Laya had not started, but the Laya runs and the confidence work exist: update it.
9. **Local-only pieces.** The Laya weights (public on Hugging Face, `make model`) and the built knowledge base are not in git. The two seeded PDFs are in git. Anyone else runs `make model` and `python -m rag.build_kb`.

## Next steps

1. **Answer writer (lightweight).** A writer module with a swappable backend that speaks the OpenAI chat protocol: a stub for tests, the HF router (`Qwen/Qwen3.5-9B` is served there; the 4B and the LoRA adapter are not), later a GPU server running the fine-tuned Qwen 4B (a Kaggle notebook behind a tunnel, or a paid HF Inference Endpoint). Use the prompt in `lightweight/fine-tuning/common/prompt.py` (the one the adapter was trained with). The adapter is on Kaggle (`francescalongo17set/qwen-lora-b-adapter`, steps in `lightweight/README.md`); it is not in git. Do not send real broker questions to a third-party API while anonymisation and safety are stubs. API results are a plumbing baseline, not SLM results.
2. **`selected_policy` narrowing** (issue 1) and the citation display (issue 2).
3. **Quick reply** (Italian templates), interim **agentic**, **verification v1** (figures in the answer must appear in the sources).
4. **Safety**: merge after the fixes in issue 7.
5. **End-to-end evaluation**: replay the router test (593) and QA test (493) through the pipeline; recalibrate tau when the gold set arrives.

## Contract changes so far (CONTRIBUTING rule 2: tell the owners)

| Contract | Change |
|---|---|
| `OrchestratorOut` | new `head_probs`; `confidence` is now formula D (provisional) |
| `OrchestratorIn.tau` | `None` = the serving tau (`NAVISIO_TAU`, else `confidence.json`, 0.68; changeable live from the tuner), 0 or below = no override |

Planned: `rewritten_question` on `OrchestratorOut`; a `policy` field on the RAG `Scope`; a richer `Source` (document id, page, section title).
