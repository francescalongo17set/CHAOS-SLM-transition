# Known issues and weaknesses

Everything we know is wrong, missing or fragile, **ranked by how much it blocks a real broker using the system**. Written 4 Dec 2026. When you fix or discover something, edit this file in the same change. "Owner" is a suggestion, not an assignment.

Severity: **P0** the product cannot be used without it; **P1** results cannot be trusted or the system is unsafe to deploy; **P2** quality or maintainability; **P3** cleanup.

## P0: no route produces a real answer

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 1 | **Answer writer is a stub** | `lightweight/src/run.py` returns `[lightweight stub] answer writer not implemented yet (N passages retrieved)`. This text is what the broker sees. Retrieval is real, so the sources are real. The stage-2 `decide` (which would ask for extra retrieval) is a stub too. | Writer module with a swappable backend (stub for tests, an OpenAI-protocol endpoint, later the fine-tuned Qwen 4B behind a GPU server). Needs the prompt format of the Kaggle QA evaluation package. Do not send real broker questions to a third-party API while safety and anonymisation are stubs. API results are a plumbing baseline, not SLM results. |
| 2 | **Agentic is a stub** | Returns `[agentic stub] not implemented yet`, shown with status "Broker review needed". It receives every complex, sensitive (`ibip_screening`, `client_drafting`) and low-confidence request, which is most real traffic (see #8). With dataset v2 there is no `clarification` route: the agent is supposed to gather missing information itself, and nothing does. | Interim fallback: run the lightweight path with the full `gather` loop and mark the answer `review`. Then a real agent. |
| 3 | **Quick reply is a stub** | Returns `[quick_reply stub] not implemented yet` for greetings and "what can you do". | Italian templates: the cheapest item on the list. |

## P1: results cannot be trusted, or deployment is unsafe

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 4 | **Safety and anonymisation are stubs** | `safety/run.py` passes everything; `run_chunks` marks every chunk safe; `anonymize()` raises `NotImplementedError`. Prompt-injection and jailbreak defence today is only the router's `out_of_scope` class (refuse recall 0.853 on synthetic data; weakest on social engineering 0.67 with n=3, data extraction and fraud 0.80 with n=5). The pipeline ingests attachments **before** the safety check on the question. The unmerged `origin/feat/safety-check` drops `attachments` and `session_id` from the context it returns, has no `run_chunks`, and its policy allowlist holds placeholders (`POLICY_1`), so real policy ids would be blocked. | Merge safety after fixing those three points; ingest attachments after the question's check; decide whether the rewritten question needs its own check. |
| 5 | **Verification is a stub** | `verification/run.py` returns `passed=True` for everything. The API reports `verification: "unavailable"` on purpose (`VERIFICATION_LIVE = False`). | v1: figures and names in the answer must appear in the sources; then flip `VERIFICATION_LIVE`. |
| 6 | **tau and the confidence formula are provisional** | See [orchestrator.md](orchestrator.md) section 3. Fitted on synthetic out-of-fold data (no human gold set). Coverage fell from 68% (OOF) to 37% (test): about two of three simple lookups are escalated. The 10% unsafe bound is 10.2% on test (not certified). Weights 5:1:5 sit on a flat plateau and are not identified. The temperatures were fitted on 80%-data fold models but applied to the shipped model (likely too soft). 5% tolerance not reachable; 7.5% does not hold for D. | Build a human-verified gold set; refit temperatures on the shipped model; refit weights and tau; certify on enough rows (more than 82 sent). Keep `test_result.json` rule: do not tune on the test split again. |
| 7 | **No refuse gate** | 66 false refusals on test; 31 are gold-lightweight with median confidence 0.93, so confidence cannot catch them. Confidence never escalates `quick_reply` or `refuse`. | Better labels or retraining of the scope head; then reconsider a gate (owner decision pending the gold set). |
| 8 | **Escalation load vs empty agentic** | Consequence of #2 and #6: most questions the router calls "simple" but with confidence at or below tau end in the empty agent. Until the agent exists, consider a lower tau or routing low-confidence cases to lightweight with `review` status. | Decide with the team; document the choice here. |
| 9 | **All metrics are on synthetic data** | Router and QA datasets are Italian, LLM-written from three PDFs, every record `verified: false`, 4,473 of 4,500 built. Test = same distribution plus one held-out document. No real broker questions anywhere. Router accuracy 0.916 and retrieval hit@5 98.7% are consistency numbers, not field performance. | Collect and label a real set (even 200 rows); report it separately. |
| 10 | **No end-to-end evaluation** | Nothing replays the router test (593) and QA test (493) through the whole pipeline. | Script that runs the API on both and scores route, sources and (later) answers. |
| 11 | **Privacy** | The question text is logged in clear in the backend terminal. Any external answer-writer API would receive broker questions and policy text. | Redact or hash in logs when logs leave the machine; keep an on-prem or self-hosted backend as the default. |

## P1: retrieval quality

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 12 | **Follow-up questions are not rewritten** | The router sees the history; retrieval and the future writer see only the raw question. "E per l'altra polizza?" retrieves nothing useful. | Add `rewritten_question` to `OrchestratorOut`; `pipeline/run.py` passes `rewritten_question or question` to the branches (verification keeps the original). `rag/` needs no change. |
| 13 | **`selected_policy` is ignored** | Round 2 searches all seeded policies. 11 of 792 evaluated questions had the top-1 hit in the wrong policy. The UI resolved citations only inside the active policy (now there is no picker). | Add `policy` to `Scope`; narrow round 2 to it, fall back to all when none is selected or the best score is low. Needs the picker back in the UI, or inference from the question. |
| 14 | **No relevance threshold** | Both rounds always return 5 hits, so out-of-corpus questions still get 5 unrelated passages as "sources". | Score threshold or "no answer found" signal once the writer exists. |
| 15 | **Retrieval figure is optimistic** | hit@5 98.7% is measured on questions kept because the same retriever found their gold chunk. | Evaluate on human-written questions (see #9). |
| 16 | **Only two policies are seeded** | Allianz and Italiana R&I+ have no chunker config. The router's `available_docs` lists only the two seeded ids. Documents outside that list were not in the router's training data. | Add chunker configs when more policies are needed; retrain or re-prompt the router if `available_docs` changes. |
| 17 | **Generic chunker is untested on real documents** | The heading heuristics of the policy chunker do not carry over; no quality measurement on arbitrary PDFs. | Test on a small set of real broker documents. |

## P2: product and API gaps

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 18 | **Attachments and the private library are not wired** | `POST /library` returns 501; `GET /library` is always empty; the API ignores `attachmentIds`. The pipeline side (parse, chunk, safety, embed, store, owner scoping) is real and tested. **The UI accepts TXT and Markdown but the parser is PDF-only**, so those would be refused with an "unsupported" note. | Define the API contract (upload, list, delete, attach by id); decide on file types; connect to `pipeline/attachments.py`; enforce a lifetime for attachments (none today: they persist until deleted). |
| 19 | **Citations show chunk ids** | `Source` has only `id` and `text`; the UI chips read like `§ zurich_salute_p012_c03` and each document carries one page number. | Richer `Source` (document title, page, section title); UI display. |
| 20 | **API has no authentication, rate limit or timeout** | Trusts the Node proxy. A slow request blocks all others (global lock). | Authentication at the host or the API; per-request timeout; consider a worker pool if concurrency matters. |
| 21 | **Single process, in-memory state** | One request at a time; idempotency cache (256 entries) is lost on restart; the numpy store assumes one writer. | Acceptable for a demo; plan a real vector store and shared cache before multi-user use. |
| 22 | **No prediction log** | `head_probs` are returned but never stored, so recalibration on real traffic is impossible. | Append `(time, request id, question hash, head_probs, route, reason)` to a file or table. |
| 23 | **`tau` cannot be set at runtime** | Only `OrchestratorIn.tau`; the API never passes it. | Environment variable or request-level admin override. |
| 24 | **Dead and mismatched UI/API surface** | `GET /policies` is no longer called by the UI; the UI knows statuses `clarification` and `unanswered` the backend never sends; `selected_policy` and `library` fields of `ContextWindow` are unused; `edition` is accepted and unused. | Remove or implement. |
| 25 | **Language mix** | Router prompts are English, inputs are Italian; fixed messages Italian; UI labels English. | Decide the product language; the router questions cannot be changed without retraining. |
| 26 | **Cold start** | About 10 s to load the router and embedder at start; the first retrieval in a process that skipped warm-up took about 13 s (tests). | Keep warm-up in the lifespan; do not run the API without it. |

## P3: repository and process

| # | Issue | Detail |
|---|---|---|
| 27 | **Model weights, PDFs and the KB are not in git** | A new machine needs the checkpoint, the PDFs and a 2.5-minute KB build. Hugging Face upload of the checkpoint is planned. Loading the checkpoint rewrites a tracked tokenizer file (workaround: serve from a copy, `make model`). |
| 28 | **Generated UI bundle is committed** | `dist/server/index.js` changes on every UI change and conflicts in merges. Decide: build in CI, or keep and document. |
| 29 | **CI covers little** | No UI tests, no UI build, no slow tests, no experiment folders, no real model (see [operations.md](operations.md)). |
| 30 | **Stale material** | `orchestrator/fine-tuning` plans and code are partly on dataset v1 and its HANDOFF says Laya fine-tuning had not started; Kev-0.8B and Kev-4B fine-tuning never ran in full. `orchestrator-jev` and `safety-check` branches are superseded. `lightweight/baselines/` and `lightweight/fine-tuning/` are empty. `ui/app.py` and `mlops/*` are stubs. `ui/navisio-policy-desk/README.md` is three lines. |
| 31 | **Library versions** | `laya==0.4.31` is pinned only in docs, not in a requirements file for serving; the confidence study ran on Python 3.14, serving and CI on 3.11. Results were reproduced (within 0.008) but a version bump needs a recheck. |
| 32 | **rag retrieval trace not printed** | The `rag` logger has no handler (see [operations.md](operations.md)). |

## Suggested order of work

1. Quick reply templates (#3), interim agentic fallback (#2, #8), writer behind a swappable backend (#1): the product starts answering.
2. Rewritten question (#12) and `selected_policy` narrowing (#13): retrieval quality in conversation.
3. Safety merge (#4) and verification v1 (#5): before any real data or external API.
4. Prediction log (#22) and gold set (#9): prerequisites for everything below.
5. Recalibrate confidence and tau on the gold set and the shipped model (#6, #7); end-to-end evaluation (#10).
6. Attachments and library (#18), citations (#19), auth and concurrency (#20, #21).
7. Repository hygiene (#27 to #32).
