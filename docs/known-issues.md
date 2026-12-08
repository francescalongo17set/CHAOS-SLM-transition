# Known issues and weaknesses

Everything we know is wrong, missing or fragile, **ranked by how much it blocks a real broker using the system**. Written 4 Dec 2026. When you fix or discover something, edit this file in the same change. "Owner" is a suggestion, not an assignment.

Severity: **P0** the product cannot be used without it; **P1** results cannot be trusted or the system is unsafe to deploy; **P2** quality or maintainability; **P3** cleanup.

## P0: no route produces a real answer

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 1 | **Answer writer: stage-2 `decide` is a stub** | The writer is wired (hosted on Modal, PR #39; #18 closed); `decide` never asks for extra retrieval. | Let the writer SLM request a second retrieval (`need_more`). |
| 2 | **Agentic is a stub** | → #19. Owner decision (Dec 2026): it stays a stub by design and will not be implemented in this project; escalated answers show "Broker review needed". | |
| 3 | ~~**Quick reply is a stub**~~ **Done** (Dec 2026, #20) | Rule-based Italian templates in `quick_reply/templates.py` (greeting, capabilities, thanks/goodbye, fallback); no model, no sources. Refusals from the router now state a reason and list abstract suggestions (`refusal()`); safety blocks are unchanged. Keyword rules are small: unusual phrasings fall to the fallback; a refused insurance question with words outside `INSURANCE_WORDS` gets the off-topic reason. | |

## P1: results cannot be trusted, or deployment is unsafe

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 4 | **Anonymisation is a stub** | `anonymize()` raises `NotImplementedError`. Safety itself is merged (see #35); beyond its semantic stage, prompt-injection defence also relies on the router's `out_of_scope` class (refuse recall 0.853 on synthetic data; weakest on social engineering 0.67 with n=3, data extraction and fraud 0.80 with n=5). | Anonymise before any external call (Presidio, as designed for the agentic route); decide whether the rewritten question needs its own check. |
| 5 | **Verification is a stub** | → #21 | |
| 6 | **tau and the confidence formula are provisional** | → #22 | tau is now 0.68, picked by hand on the calibration set (the OOF 0.9205 sent too much to agentic). Formula D, weights and temperatures are still the provisional ones. |
| 7 | **No refuse gate** | → #22 | Checked 4 Dec on the calibration set: D does not separate right from wrong refusals, so a gate would not help; left as is. |
| 8 | **Escalation load vs empty agentic** | → #19 | |
| 9 | **All metrics are on synthetic data** | Router and QA datasets are Italian, LLM-written from three PDFs, every record `verified: false`, 4,473 of 4,500 built. Test = same distribution plus one held-out document. No real broker questions anywhere. Router accuracy 0.916 and retrieval hit@5 98.7% are consistency numbers, not field performance. | Collect and label a real set (even 200 rows); report it separately. |
| 10 | **No end-to-end evaluation** | → #23 | |
| 11 | **Privacy** | The question text is logged in clear in the backend terminal. Any external answer-writer API would receive broker questions and policy text. | Redact or hash in logs when logs leave the machine; keep an on-prem or self-hosted backend as the default. |
| 38 | **The hosted UI is open to anyone with its URL** | The UI on Modal (7 Dec 2026) uses the dev login: no sign-in, every visitor is the same user, so all share one private library (anyone can see and delete anyone's PDFs) and anyone with the URL can spend the backend's Modal resources through the proxy, which holds the API key. | A real login at the host, so each user gets an identity; until then, keep the URL private. |

## P1: retrieval quality

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 12 | **Follow-up questions are not rewritten** | The router sees the history; retrieval and the future writer see only the raw question. "E per l'altra polizza?" retrieves nothing useful. | Add `rewritten_question` to `OrchestratorOut`; `pipeline/run.py` passes `rewritten_question or question` to the branches (verification keeps the original). `rag/` needs no change. |
| 13 | ~~**`selected_policy` is ignored**~~ **Done** for a policy the broker picks in the public library (`Scope.policy`); inference from the question and a low-score fallback are not built. Original note: | Round 2 searches all seeded policies. 11 of 792 evaluated questions had the top-1 hit in the wrong policy. The UI resolved citations only inside the active policy (now there is no picker). | Add `policy` to `Scope`; narrow round 2 to it, fall back to all when none is selected or the best score is low. Needs the picker back in the UI, or inference from the question. |
| 14 | **No relevance threshold** | → #24 | |
| 15 | **Retrieval figure is optimistic** | hit@5 98.7% is measured on questions kept because the same retriever found their gold chunk. | Evaluate on human-written questions (see #9). |
| 16 | **Only two policies are seeded** | Allianz and Italiana R&I+ have no chunker config. The router's `available_docs` lists only the two seeded ids. Documents outside that list were not in the router's training data. | Add chunker configs when more policies are needed; retrain or re-prompt the router if `available_docs` changes. |
| 17 | **Generic chunker is untested on real documents** | The heading heuristics of the policy chunker do not carry over; no quality measurement on arbitrary PDFs. | Test on a small set of real broker documents. |

## P2: product and API gaps

| # | Issue | Detail | Suggested fix |
|---|---|---|---|
| 18 | ~~**Attachments and the private library are not wired**~~ | **Done** (Dec 2026): `POST/GET/DELETE /library`, per-user retrieval, public library view. Remaining limits are #33 to #36. | |
| 19 | ~~**Citations show chunk ids**~~ **Done** (Dec 2026, #26) | `Source` has optional `title`, `page`, `section`; the chip shows `Title · p. N · Section`, falling back to the id. Uploaded documents have page and section but no title (the chunk keeps a hash, not the filename). | Store the filename at ingestion to title uploaded citations. |
| 20 | **API has no rate limit or timeout; authentication is a shared key** | Partly done (7 Dec 2026): with `NAVISIO_API_KEY` set (the Modal deployment) every request needs that key, which only the UI server holds. No per-user authentication at the API. A slow request blocks all others (global lock). | Authentication at the host or the API; per-request timeout; consider a worker pool if concurrency matters. |
| 21 | **Single process, in-memory state** | One request at a time; idempotency cache (256 entries) and a tau set from the tuner are lost on restart; the numpy store assumes one writer. On Modal the store is on a Volume and survives restarts (7 Dec 2026); the backend is kept to one container. | Acceptable for a demo; plan a real vector store and shared cache before multi-user use. |
| 22 | **No prediction log** | `head_probs` are returned but never stored, so recalibration on real traffic is impossible. | Append `(time, request id, question hash, head_probs, route, reason)` to a file or table. |
| 23 | **`tau` has no production control** | → #27 | Partly addressed: `NAVISIO_TAU` at start-up and live change from the tuner (`/tuner`, not persisted; on Modal behind the API key, 7 Dec 2026). Missing: a safe, authenticated way to change it in production. |
| 24 | **Dead and mismatched UI/API surface** | → #28 | |
| 25 | **Language mix** | Router prompts are English, inputs are Italian; fixed messages Italian; UI labels English. | Decide the product language; the router questions cannot be changed without retraining. |
| 26 | **Cold start** | About 10 s to load the router and embedder at start; the first retrieval in a process that skipped warm-up took about 13 s (tests). | Keep warm-up in the lifespan; do not run the API without it. |

## P3: repository and process

| # | Issue | Detail |
|---|---|---|
| 27 | **The knowledge base is not in git** | A new machine needs a 2.5-minute `python -m rag.build_kb` (downloads bge-m3, about 2.3 GB). The two seeded PDFs are in git and checked by sha256; the router checkpoint is public on Hugging Face (`antoniop-dev/laya-ft-multilingual-a`, `make model`). Loading a checkpoint rewrites a tracked tokenizer file in the training-run folder, so serve from `~/navisio-models/`. |
| 28 | ~~**Generated UI bundle is committed**~~ **Done** (Dec 2026, #29) | `dist/` is no longer tracked; `npm start` and `npm test` build it first. Decision: nothing deploys from a committed file; the Modal deploy (`mlops/serve_ui.py`, 7 Dec 2026) runs `npm ci && npm run build` in the image. |
| 29 | ~~**CI covers little**~~ **Done** (Dec 2026) | `tests`, `deploy` and `update-assets`: see [operations.md](operations.md#cicd-githubworkflows). |
| 30 | **Stale material** | `orchestrator/fine-tuning` plans and code are partly on dataset v1 and its HANDOFF says Laya fine-tuning had not started; Kev-0.8B and Kev-4B fine-tuning never ran in full. `orchestrator-jev` and `safety-check` branches are superseded. `lightweight/baselines/` and `lightweight/fine-tuning/` are empty. `ui/app.py` is a stub. `ui/navisio-policy-desk/README.md` is three lines. |
| 31 | **Library versions** | `laya==0.4.31` is pinned only in docs, not in a requirements file for serving; the confidence study ran on Python 3.14, serving and CI on 3.11. Results were reproduced (within 0.008) but a version bump needs a recheck. |
| 32 | **rag retrieval trace not printed** | The `rag` logger has no handler (see [operations.md](operations.md)). |
| 33 | **Library upload is synchronous and holds the global lock** | Parse, safety and embedding run inside `POST /library`; a large PDF delays every answer and can exceed the UI server's 140 s timeout. There is no page limit of ours (the parser still stops at 200 pages) and no limit on documents per user. | Background ingestion with a `processing` status and polling; a separate lock for the store. |
| 34 | **`X-User-Id` is trusted** | The private library is scoped by a header the UI server sets from a hash of the session cookie or token. Anyone who can reach the API directly can send any id; on Modal that means anyone holding `NAVISIO_API_KEY` (7 Dec 2026). In local dev every browser shares the fixed dev login, so one library. | Real authentication (#20); keep the API unreachable from outside the UI server. |
| 35 | **Safety's semantic stage is off by default** | `safety/` is merged (6 Dec 2026): guards, limits, rate limits and chunk screening are real, but `safety/config.yaml` ships `scorer.provider: stub` (CI has no torch), so the prompt-injection classifier returns 0.0 and plain-language injections pass. Assistant turns in client-supplied history are checked for tokens and tags only, not scored. A PDF with more than 2048 passages is rejected as a whole. | Locally: `make safety-model` once, then `make dev SAFETY=local` (CPU timeout handled). Where it matters: set `scorer.provider: horizon_small`, `allow_stub: false` and a pinned `scorer.revision` (or `SAFETY_ENV=production`); the guard runs inside the backend; the Modal-hosted backend (7 Dec 2026) runs it with `horizon_small` on CPU, revision not pinned. |
| 36 | **Scanned PDFs and non-PDF files are refused** | No OCR; TXT/Markdown are no longer accepted (the parser is PDF-only). Cited passages of an uploaded document show the excerpt, page and section but not the document title (no filename stored in the chunk). | OCR step; store the filename at ingestion. |
| 37 | **Clarification asks on every abstention** | The SLM cannot tell missing user context from a question the documents do not answer (run B also says "Non indicato" on 18 of 396 answerable test questions), so both open the clarification path. Real writer and agentic LLM are not wired: only the stub (empty retrieval) abstains. | Add a retrieval-score or classifier signal to separate the cases; wire `is_abstention` when the writer lands (#1). |
| 39 | **A deploy can be skipped** | `deploy.yml` picks the apps from the files the merge changed since the previous commit on `main` (`mlops/deploy_plan.py`). GitHub keeps one waiting run per concurrency group, so a merge that lands while an earlier deploy is still waiting cancels it: the earlier merge's apps are never deployed and nothing turns red. A failed deploy is not retried by the next merge either. Until fixed, `main` and what is live can differ: after two quick merges or a failed deploy, run `deploy` by hand for the apps involved. Fix: compare with the commit of the last successful deploy. |
| 40 | **Rollback is per app** | An app that fails its deploy check is rolled back alone (decision, Dec 2026). If two apps changed together and depend on each other (for example the router's output and the backend that reads it), the rolled-back one then runs against the new version of the other. Fix if it happens: roll back the apps of the same run together. |
| 41 | **A model repo commit that changes no weights still redeploys** | `update-assets` moves a pin on any new commit of the Hugging Face repo, so a README-only commit on the router or writer-adapter repo opens a pull request whose merge redeploys that app (for the writer, one paid GPU start for its check). Avoided by not editing those repos without a reason. Fix: move model pins only when the weights sha256 changes. |
| 42 | **The writer's deploy check is not verified live** | `mlops/deploy_check.py writer` waits until `GET /v1/models` lists the adapter name (`lightweight-writer`). The vLLM docs read confirm the endpoint needs the key but not that a LoRA module is listed there; it has never run against the hosted writer (the Modal workspace was disabled on 8 Dec 2026). If the name is missing, every writer deploy is rolled back. Fix: run it once after the next writer deploy and adjust. |
| 43 | **No embedder migration** | Changing the embedder model (`rag/config.py`) makes every stored vector unusable: the backend refuses a store built with another model, so retrieval fails for every question, not only for uploads. `deploy` stops instead of deploying it. Decision (Dec 2026): a migration re-embeds users' uploaded PDFs from their stored chunk text (no re-upload) and rebuilds the base; built next to the old index, checked on the golden set, then switched, old index kept for rollback. Not built. |
| 44 | **`main` is not protected** | Pull requests are a team habit, not enforced: a direct push to `main` runs `deploy` without `tests`. Fix (repository owner): branch protection requiring a pull request and the `tests` jobs. |
| 45 | **`update-assets` can stop silently** | GitHub disables scheduled workflows in a public repository after 60 days without activity, and `ASSETS_PR_TOKEN` expires. Either way no pull request opens. Fix: renew the token before it expires; re-enable the workflow in the Actions tab after a quiet period. |

## Suggested order of work

1. ~~Quick reply templates (#3)~~ (done); agentic stays a stub (#2, #8); stage-2 `decide` for the writer (#1): the product starts answering.
2. Rewritten question (#12) and `selected_policy` narrowing (#13): retrieval quality in conversation.
3. Safety merge (#4) and verification v1 (#5): before any real data or external API.
4. Prediction log (#22) and gold set (#9): prerequisites for everything below.
5. Recalibrate confidence and tau on the gold set and the shipped model (#6, #7); end-to-end evaluation (#10).
6. ~~Citations (#19)~~ (done); auth and concurrency (#20, #21, #33, #34).
7. Repository hygiene (#27 to #32).
