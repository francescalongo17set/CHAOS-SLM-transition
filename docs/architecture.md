# Architecture

How the application is put together and the rules that keep the parts independent. Setup and commands: [running-locally.md](running-locally.md).

## Components

```
Browser ──► UI (React) ──► Node proxy (ui/navisio-policy-desk/server) ──► FastAPI (api/) ──► pipeline/ ──► systems
 :3000            same origin /api/v1/*   forwards the session credential   :8000        composes them
```

| Component | Folder | Language | Job |
|---|---|---|---|
| UI | `ui/navisio-policy-desk/src` | React 19, built with esbuild | Chat, private library, public library, request trace |
| Node proxy | `ui/navisio-policy-desk/server`, `dist/server/index.js` | Node 20+ | Serves the UI, validates requests, forwards to the API with the user's credential, or answers with canned data in demo mode |
| API | `api/` | FastAPI | Translates HTTP to `pipeline.run_detailed` and back. No system code. |
| Pipeline | `pipeline/` | Python | The only code that composes systems |
| Systems | `safety/`, `orchestrator/src/orch/`, `quick_reply/`, `lightweight/src/`, `agentic/`, `verification/` | Python | One `run(XIn) -> XOut` each |
| Shared library | `rag/` | Python | Parse, chunk, embed, store, retrieve. Imports no system. |
| Contracts | `contracts/` | Python dataclasses | The typed In/Out of every system, with examples in `contracts/examples/` |

## Request flow (`pipeline/run.py`, `run_detailed`)

1. **Safety** (`safety.run.run`): may the question continue? If not, the result has route `safety` and a fixed message; nothing else runs. Real: byte/token limits, Unicode and syntactic guards, per-user rate limits, multi-turn accumulation; the neural injection scorer is a stub unless `safety/config.yaml` sets a real `scorer.provider`.
2. **Orchestrator** (`orch.run.run`): the router predicts the three heads, the confidence is computed, the dispatcher chooses the route and a reason. Details: [orchestrator.md](orchestrator.md).
3. **Branch**:
   - `refuse`: fixed Italian message built by `quick_reply.templates.refusal()`: a short reason (generic, or an off-topic one when the question has no insurance vocabulary) and a plain-text list of abstract things the assistant can do. No system runs. Safety blocks keep their own message (`REFUSAL` in `pipeline/run.py` is only their terse fallback).
   - `quick_reply`, `lightweight`, `agentic`: the system's `run` returns an `Answer(text, sources)`. `quick_reply` is real but rule-based (fixed Italian templates, no model, no sources); `agentic` is a stub that will stay one (placeholder text). `lightweight` does real retrieval and calls the hosted answer writer (`LIGHTWEIGHT_BACKEND=stub` returns placeholder text instead; the stage-2 `decide` is a stub).
4. **Verification** (`verification.run.run`): checks the answer. **Stub: passes everything.** Not run for `refuse` and `safety`.
5. The pipeline returns a `Result(answer, route, safety_code, confidence, passed)`. The API maps it to the UI's answer shape.

The question that safety returns (sanitised) and the context it returns are the only ones used downstream. `pipeline.run(question, context)` keeps the old signature and returns the `Answer` alone.

## Routes

| Route | Chosen when | Produces |
|---|---|---|
| `quick_reply` | scope head says `quick_reply` (greeting, thanks, "what can you do") | Fixed Italian template from `quick_reply/run.py`: greeting, capabilities, thanks/goodbye or a fallback (keyword rules, no model) |
| `refuse` | scope head says `out_of_scope` | Fixed refusal text |
| `lightweight` | in scope, simple, non-sensitive feature, and confidence above tau | RAG + answer writer |
| `agentic` | complex, or a sensitive feature (`ibip_screening`, `client_drafting`), or a lightweight prediction with confidence at or below tau | Multi-step agent (stub) |
| `safety` (pseudo-route) | the safety check blocked the question | Fixed message from safety |

`clarification` existed in dataset v1 and was removed in v2 (the agent is expected to gather missing information itself). The ask-for-clarification **tool** (`clarification/`) is not a route: any system can set `abstained=True` on its output (`LightweightOut`, `AgenticOut`). The pipeline then skips verification and answers with a fixed Italian message that asks for a PDF and/or more detail (status `clarification`). The user's reply arrives as a normal question; the pipeline reads the history (assistant turns with status `clarification`) and rewrites the question as the original plus `Contesto aggiuntivo: <replies>`. After 2 requests (`clarification.run.MAX_ROUNDS`) a further abstention ends the turn as `unanswered`. The lightweight stub abstains when retrieval returns nothing; the real writer's abstention is detected by `lightweight/src/abstain.py` (`is_abstention`: the "Non indicato nei documenti." JSON of run B, checked against its saved test predictions). Every abstention asks, including questions the documents simply do not answer: the SLM cannot tell the two apart.

## Contracts (`contracts/`)

All are frozen dataclasses. The shared ones are in `contracts/common.py`:

| Type | Fields |
|---|---|
| `Turn` | `role` (`user`/`assistant`), `content` |
| `Attachment` | `filename`, `data` (bytes) |
| `ContextWindow` | `history: list[Turn]`, `selected_policy`, `library`, `user_id` |
| `Source` | `id`, `text`. Ids look like `kb:zurich_salute_p012_c03` or `att:<doc>_p001_c00` |
| `Answer` | `text`, `sources` |

System contracts: `SafetyIn/Out` (+ `ChunkSafetyIn/Out`, `ChunkVerdict` for the private library), `OrchestratorIn/Out` (`route`, `reason`, `confidence`, `head_probs`; `tau` on the input), `QuickReplyIn/Out`, `LightweightIn/Out`, `AgenticIn/Out`, `VerificationIn/Out` (`passed`, `answer`). RAG types are in `contracts/rag.py` (`Chunk`, `Hit`, `Retrieval`, `Scope`, `Decision`, ...). Changing a contract means updating its example in `contracts/examples/` and telling the owners of the systems that use it.

Fields of `ContextWindow` that are present but **not used yet**: `library` (nothing reads it). `user_id` is the `X-User-Id` header set by the UI server; it scopes the private library. `selected_policy` limits the seeded search to that policy.

## The four rules (`CONTRIBUTING.md`, enforced by `pipeline/tests/test_pipeline.py`)

1. One entry point per system: `run(XIn) -> XOut`.
2. Schemas live only in `contracts/`.
3. Systems never import each other or `pipeline/`. Only `pipeline/` composes them. Exception: shared libraries (`rag/`) may be imported by any system and import no system. A test walks the AST to enforce this.
4. Never commit secrets or model weights.

## Process model

- One Python process (uvicorn), one request at a time: `api/app.py` holds a global lock because the stores and the models assume a single writer. Throughput is one question at a time.
- The router and the embedder are loaded at start-up (`pipeline.warmup()` in the FastAPI lifespan): about 10 s. If the router cannot load, the server refuses to start.
- Conversation state lives in the browser. The UI sends the last 40 messages with every question (`history`); the server keeps no sessions.
- Idempotency: the API remembers the last 256 answers keyed by `(conversationId, requestId)`, in memory. A retry with the same ids returns the stored answer without running the pipeline again. Lost on restart.
- Everything runs locally. No call leaves the machine today (the planned answer-writer API backends would change that; see [known-issues.md](known-issues.md)).

## Where the models and data come from

| Artifact | Where | In git? |
|---|---|---|
| Router weights (`laya-ft-multilingual-a`, 644 MB, sha256 `d0f3f358...`) | `orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/checkpoint/` | No. Public on Hugging Face (`antoniop-dev/laya-ft-multilingual-a`); `make model` downloads it to `~/navisio-models/` |
| Embedder `BAAI/bge-m3` (about 2.3 GB) | Hugging Face cache | No (downloaded on first use) |
| Knowledge base (vectors and chunks) | `rag/store_data/` | No. Build with `python -m rag.build_kb` |
| Source policy PDFs | `data-generation/data/raw/` | Only the two seeded ones (Zurich Salute, Generali Immagina Adesso); the other three stay local |
| Synthetic datasets (router 3,000, QA 1,500 target; 4,473 built) | `data-generation/data/final*/` | Yes |
| Confidence config | `orchestrator/src/orch/confidence.json` | Yes |
| UI bundle | `ui/navisio-policy-desk/dist/` | No (generated by `npm run build`; see [api-and-ui.md](api-and-ui.md)) |
