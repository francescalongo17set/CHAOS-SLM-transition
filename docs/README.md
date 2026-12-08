# Documentation index

State of the application on **4 Dec 2026** (`main` at the time of writing). Written for people and for coding agents: if a statement here disagrees with the code, the code wins, and the doc should be fixed in the same change.

## What the application is

Navisio is an assistant for Italian insurance brokers. A broker asks a question about insurance policies; the system decides how to handle it (answer from the policy text, escalate to a multi-step agent, answer a greeting, or refuse) and returns an answer with its sources. The decision is made by a small fine-tuned model (the router), not by a large LLM. The goal of the project is to show that small language models can do this job.

## What is real and what is not (read this first)

| Part | State | Doc |
|---|---|---|
| Router (fine-tuned Laya) + confidence + dispatcher | **Real**, confidence and tau are **provisional** | [orchestrator.md](orchestrator.md) |
| Retrieval (RAG): parse, chunk, embed, store, search | **Real** | [retrieval-and-knowledge-base.md](retrieval-and-knowledge-base.md) |
| HTTP API (FastAPI) and the broker UI (React + Node proxy) | **Real**, including the private library (upload, list, delete) and the public library. The backend is hosted on Modal (7 Dec 2026, `mlops/serve_backend.py`, tuner included) behind an API key; the UI is hosted on Modal too (7 Dec 2026, `mlops/serve_ui.py`), with the shared dev login (known-issues #38) | [api-and-ui.md](api-and-ui.md) |
| Answer writer (the model that writes the lightweight answer) | **Wired** (6 Dec 2026): Qwen3.5-4B + LoRA (run B, 78.9% on test) hosted on Modal, called by `lightweight/src/run.py`; `LIGHTWEIGHT_BACKEND=stub` gives placeholder text. The stage-2 `decide` step is still a stub | [lightweight/README.md](../lightweight/README.md), [known-issues.md](known-issues.md) |
| Quick reply, agentic | **Stubs**: placeholder text shown to the broker | [known-issues.md](known-issues.md) |
| Safety | **Real** (6 Dec 2026): guards, limits, rate limits, chunk screening for uploads. The semantic injection classifier is **stubbed by default** (`safety/config.yaml`); the Modal-hosted backend runs it (on CPU) |
| Anonymisation | **Stub**: `anonymize()` is not implemented | [known-issues.md](known-issues.md) |
| Verification | **Stub**: every answer "passes" | [known-issues.md](known-issues.md) |

So today the system routes every question correctly (as far as the router is accurate) and retrieves the right passages, but only the **lightweight route produces a real answer text** (when the hosted writer is configured). Quick reply answers with fixed Italian templates and refusals give a reason and suggestions; the agentic route stays a stub (`[agentic stub] not implemented yet`) by design.

## Reading order

1. [architecture.md](architecture.md): how a request travels, the folder rules, the contracts. Read this before touching code.
2. [running-locally.md](running-locally.md): set up and start the stack (`make dev`), read the backend logs, run the tests.
3. The document of the part you work on: [orchestrator.md](orchestrator.md), [retrieval-and-knowledge-base.md](retrieval-and-knowledge-base.md), [api-and-ui.md](api-and-ui.md).
4. [known-issues.md](known-issues.md): every weakness we know of, ranked, with a suggested fix. Check it before starting new work; update it when you fix or find something.
5. [operations.md](operations.md): environment variables, logging, tests, CI/CD (how a change reaches Modal, what stays manual), repository hygiene.

## Other documents

| Document | What it is |
|---|---|
| [pipeline.md](pipeline.md) | Per-system briefs: what each owner receives and must return |
| [integration-plan.md](integration-plan.md) | Decisions taken on 3 Dec 2026 and the contract changes so far (history; the live list of problems is in known-issues.md) |
| [rag-implementation-plan.md](rag-implementation-plan.md) | Design decisions of the RAG module and deviations found while building it (history) |
| `../README.md` | Repository layout, the data build and the model experiments |
| `../CONTRIBUTING.md` | The four rules |
| `../data-generation/data/HANDOFF.md` | Full history of the synthetic data build |
| `../orchestrator/baselines/plans/HANDOFF.md`, `../orchestrator/fine-tuning/plans/HANDOFF.md`, `../orchestrator/confidence/HANDOFF.md` | Handoffs of the router experiments, fine-tuning and confidence work |

## Glossary

| Term | Meaning |
|---|---|
| Route | The path a question takes: `quick_reply`, `refuse`, `lightweight`, `agentic`. The API adds the pseudo-route `safety` when the safety check blocks. |
| Router / decision model | The fine-tuned Laya model. It reads the question and answers three multiple-choice questions (heads). |
| Head | One of the router's three questions: `scope_check`, `feature_classification`, `complexity_estimation`. |
| Dispatcher | Deterministic rule table that turns the three head labels (and the confidence) into a route. |
| Confidence (D) | One number in [0, 1] summarising how sure the router is. A weighted geometric mean of the calibrated top probabilities of the three heads. |
| tau | Threshold on the confidence. A `lightweight` prediction with confidence at or below tau is sent to `agentic` instead. Currently 0.68 (hand-tuned), provisional. |
| Unsafe (confidence work) | The router sends a row to lightweight but the gold route is not lightweight. |
| Lightweight | RAG plus a small answer-writer model, for single-lookup questions. |
| Agentic | Multi-step path for complex, sensitive or low-confidence questions. Empty today. |
| KB / knowledge base | The vector store built from the seeded policy PDFs (`rag/store_data/`, not in git). |
| Seeded policies | The two policies in the KB: `zurich_salute`, `generali_immagina_adesso`. |
| Attachment | A document a broker attaches to a question. Ingested into a per-session layer of the store. Not reachable from the API yet. |
| Stub | A placeholder implementation with the final contract. |
| Gold set | Human-verified labelled data. Does not exist yet; all synthetic records are `verified: false`. |
