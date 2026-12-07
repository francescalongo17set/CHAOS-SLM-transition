# API and UI

## HTTP API (`api/`)

FastAPI app `api.app:app`. It only translates: it builds a `ContextWindow` from the request, calls `pipeline.run_detailed` and maps the result (`api/mapping.py`). No system code lives here. Tests: `api/tests/test_api.py` (8 tests, pipeline monkeypatched).

Start: `make dev` (or `python -m uvicorn api.app:app --port 8000` with `PYTHONPATH=.:orchestrator/src`). At start-up the lifespan calls `pipeline.warmup()`: loads the router (fails fast if it cannot) and warms the embedder (only warns if the KB is missing). Interactive docs: `http://localhost:8000/docs`. The root path returns 404 on purpose.

### Endpoints

| Method and path | Purpose |
|---|---|
| `GET /policies` | The seeded policies from the KB: one policy per document, one "clause" per chunk (`id` = chunk id, `title` = section path). Lets the UI open a cited passage. Also gives `pages` per policy. The UI's **Public library** view lists it and lets the broker limit questions to one policy (`policyId`). |
| `POST /answers` | One question. Body below. |
| `GET /library` | The user's private documents, newest first: `[{id, title, pages, passages, uploadedAt}]`. |
| `POST /library` | Upload one PDF (multipart field `file`). Parse, chunk, safety check, embed, store, **synchronously**. 201 with the document; 200 with the existing one when the same file was already uploaded. |
| `DELETE /library/{id}` | Removes the document and its passages. 404 when it is not the caller's. |

All `/library` calls need the `X-User-Id` header (401 without it); the UI server sets it from a hash of the session cookie or bearer token and never takes it from the browser. Upload errors carry an Italian `error`: 413 over 10 MB, 415 not a PDF, 422 unreadable PDF, no selectable text (scan), or **any passage failing the safety check, which rejects the whole document** (nothing is stored). No limit on pages or on documents per user; the parser's own cap of 200 pages still applies (422). `/answers` also reads `X-User-Id` to search that user's documents; without it only the seeded policies are searched.

Only when `NAVISIO_TUNER=1` (the `make backend*` targets and the Modal deployment set it); not used by the UI (code: `api/tuner.py`, page `api/tuner/index.html`):

| Method and path | Purpose |
|---|---|
| `GET /tuner` | The tau tuner page (English). |
| `GET /tuner/items` | The calibration set (`data-generation/data/final_v2/calibration/calibration_set.csv`: id, scenario, question, history, expected route, gold labels) and the predictions computed so far. |
| `POST /tuner/predict/{id}` | Runs the router on one item (`orch.run.inspect`: head probabilities, calibrated, D, base route and rule with the override off). Cached per process. |
| `GET /tuner/tau`, `POST /tuner/tau` | Live serving tau and its start-up default; `POST {"tau": x}` (0 to 1) changes the tau used by the dispatcher in this process. |

`POST /answers` body (`AnswerRequest`):

| Field | Rules |
|---|---|
| `conversationId` | required; part of the idempotency key |
| `requestId` | required; idempotency key |
| `question` | required, 1 to 3,000 characters |
| `history` | up to 40 items `{role, text}`; extra keys (status, route, sources) are ignored |
| `policyId`, `edition` | optional (default `""`); `policyId` becomes `selected_policy`; when set, the seeded search is limited to that policy (the UI sets it from the public library) |
| `attachmentIds` (sent by the UI) | **ignored** (unknown field) |

Invalid body: 400 `{"error": "Invalid question or context"}`. `KnowledgeBaseMissing`: 503. Any other failure: 500. Both with `{"error": "Il servizio non è disponibile al momento. Riprova tra poco."}`; details go to the log. The answer for `(conversationId, requestId)` is stored (last 256, in memory), so a retry never runs the pipeline twice.

### Answer shape and mapping (`api/mapping.py`)

```json
{"route": "quick|out_of_scope|lightweight|agentic|safety",
 "status": "answered|review|refused",
 "answer": "text",
 "sources": [{"documentId": "zurich_salute", "sectionId": "zurich_salute_p012_c03", "chunkId": "...", "excerpt": "...", "title": "Zurich Salute", "page": 12, "section": "Art. 4.2"}],
 "verification": "not_applicable|unavailable|passed|failed"}
```

| Pipeline route | UI `route` | `status` |
|---|---|---|
| `quick_reply` | `quick` | `answered` |
| `refuse` | `out_of_scope` | `refused` |
| `lightweight` | `lightweight` | `answered` |
| `agentic` | `agentic` | `review` ("broker review needed") |
| `safety` | `safety` | `refused` |

- `verification` is `not_applicable` for `safety`, `refuse`, `quick_reply`; otherwise **`unavailable`** while `VERIFICATION_LIVE = False` (flip it when verification really checks answers; reporting "passed" now would be a lie).
- Status `clarification` (route stays that of the abstaining system, `verification: not_applicable`): the system abstained and the user is asked for a PDF and/or more detail. Status `unanswered`: the second request got no answer either. Both are fixed Italian texts (`clarification/run.py`). `history` items may carry `status`; the backend uses only `clarification` to recognise a reply. The UI shows an "Aggiungi PDF" button on a pending clarification; a reply with only a PDF sends the text "Ho aggiunto il documento «nome.pdf».".
- Source ids: `kb:zurich_salute_p012_c03` becomes `documentId = zurich_salute`, `sectionId = zurich_salute_p012_c03` (regex `_CHUNK`). Attachment ids (`att:`) map the same way.

### Security model

With `NAVISIO_API_KEY` set (the Modal deployment, `mlops/serve_backend.py`) every request needs `Authorization: Bearer <key>`, 401 otherwise; only the `GET /tuner` page itself is open, and it asks for the key. Without the key (local dev) the API has **no authentication** and trusts its caller, `/tuner` included, which can change the routing threshold of the whole service. The key is shared, not per user (known-issues #20). The Node proxy refuses to forward without a credential, and the host (the real Navisio application, in production) is supposed to sign the user in. Never expose a keyless API beyond localhost or the proxy. There is no rate limit and no request timeout inside the API (the proxy times out after 140 s); a slow request blocks all others because of the global lock.

## UI (`ui/navisio-policy-desk`)

React 19 single-page app (`src/main.jsx`, `client.js`, `library.js`, `style.css`) built by `scripts/build.mjs` (esbuild) into `dist/`, plus a Node proxy.

| Part | File | Notes |
|---|---|---|
| Views | `src/main.jsx` | **Chat**, **Private library** (add PDF, delete), **Public library** (the seeded policies, "Use this policy"; a chip in the chat shows the active one), **Request trace** (the processing path of each answer). "New conversation" resets the thread. |
| API client | `src/client.js` | `config`, `library`, `upload`, `remove`, `policies`, `ask` against `/api/v1/*` on the same origin; sends `Authorization: Bearer` when an access-token getter is provided; `credentials: same-origin`. |
| Demo library | `src/library.js` | In demo mode attachments are stored in the browser (IndexedDB `navisio-demo-library`). |
| Proxy | `server/api.mjs` (compiled into `dist/server/index.js`) | A fetch-style handler. Validates the question (non-empty, at most 3,000 chars, history at most 40, ids are strings), forwards `GET /api/v1/policies`, `POST /api/v1/answers`, `GET/POST /api/v1/library` and `DELETE /api/v1/library/{id}` to `NAVISIO_API_BASE` (path minus `/api/v1`), with a 140 s timeout, no redirects, and `Idempotency-Key = requestId`. Validates the answer shape and returns 502 if the backend's answer does not match. Uploads: one PDF, at most 10 MB. It adds `X-User-Id`, sends `Authorization: Bearer <NAVISIO_API_KEY>` when that variable is set (instead of the caller's token), and passes the backend's library errors (404, 413, 415, 422) through to the broker. |
| Demo data | `server/demo.mjs` | Canned answers about a fictional policy `HP-2048`; used when `NAVISIO_API_BASE` is not set. |
| Local server | `server/local.mjs` | Node HTTP server on `127.0.0.1:3000` (`HOST`, `PORT` change it; the Modal deployment, `mlops/serve_ui.py`, listens on `0.0.0.0`) around the handler; `NAVISIO_DEV_LOGIN=1` injects the dev session cookie, locally and in the hosted UI (known-issues #38). |
| Tests | `server/desk.test.mjs` | 6 Node tests: `npm test` in the UI folder. |

### Modes and credentials

- **Demo** (no `NAVISIO_API_BASE`): canned answers, library in the browser, backend never called.
- **Live** (`NAVISIO_API_BASE=http://localhost:8000`): every request must carry a credential (`Authorization` header, or the cookie named by `NAVISIO_SESSION_COOKIE`), otherwise the proxy answers 401 "Sign in through the Navisio host…". Only that cookie and the caller's `Authorization` header are forwarded to the backend; with `NAVISIO_API_KEY` set, the header is replaced by the key. Locally there is no host, so `make dev` sets `NAVISIO_DEV_LOGIN=1`, which makes `server/local.mjs` add `dev=dev` to requests that have no credential. This exists in `local.mjs` only; the production handler is unchanged.
- File upload in the UI accepts PDF only, up to 10 MB (client check); the proxy and the backend check again. In demo mode the file is read in the browser.

### What the UI sends that the backend does not use yet

`attachmentIds`, and (via the removed picker) `policyId`. The UI also keeps `status`, `route` and `sources` on assistant messages in `history`; the backend keeps only `role` and `text`.

### Citations

`Source` (`contracts/common.py`) is `id`, `text` plus three optional fields: `title`, `page`, `section` (empty by default, so id-only sources still work). In the API each source carries `documentId`, `sectionId`, `chunkId`, `excerpt` and, only when set, `title` (string), `page` (integer) and `section` (string); the proxy rejects a wrong type but accepts absent keys. The lightweight route fills them from the retrieval hit (`page`, `section_path`) and `rag.retrieval.doc_title` (the single doc id to title lookup). The chip reads `Title · p. N · Section`; with no section it shows title and page; with none of the three it falls back to `§ <sectionId>`. Uploaded documents: page and section are filled, `title` is empty (the chunk stores a hash as document id, not the filename; ingestion would have to store it).

### Build output is not committed

`ui/navisio-policy-desk/dist/` is generated and **not tracked** (decision, Dec 2026, issue #29): the prototype only runs locally and nothing deploys from the committed file, so keeping it only caused merge conflicts. `npm start` and `npm test` run `npm run build` first (`prestart`, `pretest`), and `make dev` / `make frontend` build too. If a deploy target appears, its pipeline must run `npm ci && npm run build`.

## Other front-end files

`ui/app.py` is a Gradio stub that exits with a message. Not used.
