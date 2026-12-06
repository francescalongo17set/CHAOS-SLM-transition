# Who works where

Start at [README.md](README.md) (index) and [architecture.md](architecture.md). This page is the per-system brief.

Find your part below. It tells you which folder is yours, what you receive and what you must give back.

> State on 6 Dec 2026 (details and weaknesses: [known-issues.md](known-issues.md)): the **orchestrator** (Laya router, confidence, dispatcher), the **RAG retrieval**, **safety** (its semantic injection classifier is stubbed by default) and the **answer writer** (hosted) are real. Quick reply is real (rule-based Italian templates). Agentic (a permanent stub) and verification are placeholders: nothing is answered or checked for real on those paths yet. An HTTP API in `api/` lets the UI talk to the pipeline.

## How a question travels

1. A broker asks a question. We attach the **context**: the earlier messages, the selected policy and the user (whose private documents the retrieval also searches). Documents enter the library separately, through `POST /library` (see [retrieval-and-knowledge-base.md](retrieval-and-knowledge-base.md)), not with the question.
2. **Safety** decides whether the question may continue. If not, the broker gets a refusal and it stops here.
3. The **orchestrator** picks a path. Inside it:
   - the **decision model** reads the question and says how confident it is;
   - the **dispatcher** then applies its rules to that, including the confidence threshold (**tau**), and chooses the path.
4. One path runs: **quick reply**, **refuse**, **lightweight** or **agentic**.
5. **Verification** checks the answer.
6. The broker gets the answer and its sources.

## The same for everyone

- Your code goes in your folder. You fill in one function, `run`, in the file named below.
- Your input and output are fixed. They are written in `contracts/`, with a filled-in example in `contracts/examples/`.
- Do not use code from another person's folder.
- If you need a different input or output, talk to the team first, because others depend on it.
- To check you broke nothing, type `pytest -q` in the main folder of the project.

---

## Safety

**Your job:** stop questions that should not be processed.

- **Your file:** `safety/run.py` (hiding personal data goes in `safety/anonymize.py`)
- **You receive:** the question and the context
- **You give back:**
  - may it continue: yes or no
  - a short status code (`OK` when it may continue)
  - if yes: a cleaned copy of the question and context, which is all the later parts see
  - if no: a message for the broker
- **Contract and example:** `contracts/safety.py`, `contracts/examples/safety.json`

## Orchestrator (decision model and dispatcher)

**Your job:** choose the path. You do not write the answer.

- **Your file:** `orchestrator/src/orch/run.py`
- **You receive:** the question, the context and, optionally, tau
- **You give back:**
  - the path: `quick_reply`, `refuse`, `lightweight` or `agentic`
  - the reason for the choice
  - the confidence, from 0 to 1
- **Contract and example:** `contracts/orchestrator.py`, `contracts/examples/orchestrator.json`
- **Also yours:** `orchestrator/baselines/` and `orchestrator/fine-tuning/` (model experiments)

How it works (all in `orchestrator/src/orch/`):

| File | What it does |
|---|---|
| `model.py` | Loads the fine-tuned Laya (`laya-ft-multilingual-a`) in process and returns the probabilities of the three heads (scope, feature, complexity). The weights are checked against their sha256. `ORCH_BACKEND=stub` skips the model. `ORCH_MODEL_DIR` sets the checkpoint folder. |
| `questions.py` | The three questions the model was trained on. Wording and option order are part of the model. A test compares them with the baselines YAML. |
| `confidence.py` | Confidence = formula D (weighted geometric mean of the calibrated top probabilities, weights 5:1:5) with the frozen temperatures from `confidence.json`. **Provisional**: to be refit on a human-verified gold set. |
| `dispatcher.py` | The v2 rule table (4 routes), plus the override: a `lightweight` prediction with confidence at or below tau goes to `agentic`. `refuse` and `quick_reply` are never overridden. |
| `run.py` | Question and history -> probabilities -> labels -> confidence -> route. Tau comes from the input, or the configured 0.68 when `None`; 0 or below switches the override off. |

The model sees `{"available_docs": [...], "history": [...], "request": "..."}` as one JSON line, as in training. `available_docs` is the list of seeded policies. On a laptop a decision takes about 150 to 300 ms after a load of about 5 to 10 s. The output also carries `head_probs` for the prediction log.

For example, "How much notice is needed for direct payment?" is a single lookup, so the answer could be: path `lightweight`, confidence `0.91`.

## Quick reply

**Your job:** answer greetings, thanks and "what can you do?".

- **Your file:** `quick_reply/run.py`
- **You receive:** the question and the context
- **You give back:** the answer
- **Contract and example:** `contracts/quick_reply.py`, `contracts/examples/quick_reply.json`

## Lightweight

**Your job:** find the right passages in the documents (RAG) and write an answer from them.

- **Your file:** `lightweight/src/run.py`
- **You receive:** the question and the context
- **You give back:** the answer and the passages it is based on
- **Contract and example:** `contracts/lightweight.py`, `contracts/examples/lightweight.json`
- **Also yours:** `lightweight/baselines/` and `lightweight/fine-tuning/` (model experiments). The prompt the model was trained with is in `lightweight/fine-tuning/common/prompt.py`: use it as is. See `lightweight/README.md`

## Agentic

**Your job:** answer questions that need several steps, such as comparing two policies.

- **Your file:** `agentic/run.py`
- **You receive:** the question and the context
- **You give back:** the answer and its sources
- **Contract and example:** `contracts/agentic.py`, `contracts/examples/agentic.json`

## Verification

**Your job:** check the answer before the broker sees it.

- **Your file:** `verification/run.py`
- **You receive:** the question, the path that was taken, and the answer with its sources
- **You give back:** passed or not, and the answer to show. If it did not pass, give a safe replacement answer.
- **Contract and example:** `contracts/verification.py`, `contracts/examples/verification.json`

## Refuse

Nobody owns this one. It is a fixed message in `pipeline/run.py`.

## Shared libraries

`rag/` (parsing, chunking, embedding, vector store, retrieval) is shared by `lightweight` and `agentic`. It is the one folder systems may import, and it imports no system. Types are in `contracts/rag.py`. Plan: [`rag-implementation-plan.md`](rag-implementation-plan.md).

## API (for the UI)

`api/app.py` is the HTTP layer the UI talks to. It only translates: it builds the context from the request, calls `pipeline.run_detailed` and maps the result to the UI's answer shape (route, status, sources, verification). It holds no system code.

- `GET /policies`: the seeded policies, one clause per chunk, so every source an answer cites opens in the reader.
- `POST /answers`: one question. `conversationId` becomes the session id. A retry with the same `requestId` returns the first answer.
- The pipeline's `run_detailed()` returns the answer together with the route, safety code, confidence and verification verdict. The API maps these to the UI's route names, statuses and sources. Verification shows `unavailable` until the real check exists (`VERIFICATION_LIVE` in `api/mapping.py`).
- Policies come from the seeded knowledge base: one policy per document, one clause per chunk, so a cited source opens its passage in the reader.
- Requests run one at a time, and a retry with the same `requestId` returns the first answer without running again.
- Step-by-step setup, start-up commands for the backend and the UI, and troubleshooting: [`running-locally.md`](running-locally.md).

## Connecting the parts

Only `pipeline/` connects the parts, in the order above. You normally do not need to touch it.
