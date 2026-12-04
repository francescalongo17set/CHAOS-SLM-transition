# API and UI

## HTTP API (`api/`)

FastAPI app `api.app:app`. It only translates: it builds a `ContextWindow` from the request, calls `pipeline.run_detailed` and maps the result (`api/mapping.py`). No system code lives here. Tests: `api/tests/test_api.py` (8 tests, pipeline monkeypatched).

Start: `make dev` (or `python -m uvicorn api.app:app --port 8000` with `PYTHONPATH=.:orchestrator/src`). At start-up the lifespan calls `pipeline.warmup()`: loads the router (fails fast if it cannot) and warms the embedder (only warns if the KB is missing). Interactive docs: `http://localhost:8000/docs`. The root path returns 404 on purpose.

### Endpoints

| Method and path | Purpose |
|---|---|
| `GET /policies` | The seeded policies from the KB: one policy per document, one "clause" per chunk (`id` = chunk id, `title` = section path). Lets the UI open a cited passage. **The current UI no longer calls it** (no policy picker). |
| `POST /answers` | One question. Body below. |
| `GET /library` | Private library. **Stub**: always `{"documents": []}`. |
| `POST /library` | Upload. **Stub**: 501 with an Italian message. |

`POST /answers` body (`AnswerRequest`):

| Field | Rules |
|---|---|
| `conversationId` | required, becomes `session_id` |
| `requestId` | required; idempotency key |
| `question` | required, 1 to 3,000 characters |
| `history` | up to 40 items `{role, text}`; extra keys (status, route, sources) are ignored |
| `policyId`, `edition` | optional (default `""`); `policyId` becomes `selected_policy`, which retrieval ignores |
| `attachmentIds` (sent by the UI) | **ignored** (unknown field) |

Invalid body: 400 `{"error": "Invalid question or context"}`. `KnowledgeBaseMissing`: 503. Any other failure: 500. Both with `{"error": "Il servizio non è disponibile al momento. Riprova tra poco."}`; details go to the log. The answer for `(conversationId, requestId)` is stored (last 256, in memory), so a retry never runs the pipeline twice.

### Answer shape and mapping (`api/mapping.py`)

```json
{"route": "quick|out_of_scope|lightweight|agentic|safety",
 "status": "answered|review|refused",
 "answer": "text",
 "sources": [{"documentId": "zurich_salute", "sectionId": "zurich_salute_p012_c03"}],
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
- The UI schema also knows the statuses `clarification` and `unanswered`; **the backend never produces them**.
- Ingestion notes are appended to the answer text.
- Source ids: `kb:zurich_salute_p012_c03` becomes `documentId = zurich_salute`, `sectionId = zurich_salute_p012_c03` (regex `_CHUNK`). Attachment ids (`att:`) map the same way.

### Security model

The API has **no authentication**: it trusts its caller. The Node proxy refuses to forward without a credential, and the host (the real Navisio application, in production) is supposed to sign the user in. Never expose port 8000 beyond localhost or the proxy. There is no rate limit and no request timeout inside the API (the proxy times out after 45 s); a slow request blocks all others because of the global lock.

## UI (`ui/navisio-policy-desk`)

React 19 single-page app (`src/main.jsx`, `client.js`, `library.js`, `style.css`) built by `scripts/build.mjs` (esbuild) into `dist/`, plus a Node proxy.

| Part | File | Notes |
|---|---|---|
| Views | `src/main.jsx` | **Chat**, **Private library**, **Request trace** (the processing path of each answer). "New conversation" resets the thread. |
| API client | `src/client.js` | `config`, `library`, `upload`, `ask` against `/api/v1/*` on the same origin; sends `Authorization: Bearer` when an access-token getter is provided; `credentials: same-origin`. |
| Demo library | `src/library.js` | In demo mode attachments are stored in the browser (IndexedDB `navisio-demo-library`). |
| Proxy | `server/api.mjs` (compiled into `dist/server/index.js`) | A fetch-style handler. Validates the question (non-empty, at most 3,000 chars, history at most 40, ids are strings), forwards `GET /api/v1/policies`, `POST /api/v1/answers`, `GET/POST /api/v1/library` to `NAVISIO_API_BASE` (path minus `/api/v1`), with a 45 s timeout, no redirects, and `Idempotency-Key = requestId`. Validates the answer shape and returns 502 if the backend's answer does not match. Uploads: one file, at most 10 MB. |
| Demo data | `server/demo.mjs` | Canned answers about a fictional policy `HP-2048`; used when `NAVISIO_API_BASE` is not set. |
| Local server | `server/local.mjs` | Node HTTP server on `127.0.0.1:3000` around the handler; `NAVISIO_DEV_LOGIN=1` injects the dev session cookie. |
| Tests | `server/desk.test.mjs` | 6 Node tests: `npm test` in the UI folder. |

### Modes and credentials

- **Demo** (no `NAVISIO_API_BASE`): canned answers, library in the browser, backend never called.
- **Live** (`NAVISIO_API_BASE=http://localhost:8000`): every request must carry a credential (`Authorization` header, or the cookie named by `NAVISIO_SESSION_COOKIE`), otherwise the proxy answers 401 "Sign in through the Navisio host…". Only that cookie is forwarded to the backend. Locally there is no host, so `make dev` sets `NAVISIO_DEV_LOGIN=1`, which makes `server/local.mjs` add `dev=dev` to requests that have no credential. This exists in `local.mjs` only; the production handler is unchanged.
- File upload in the UI accepts PDF, TXT and Markdown up to 10 MB (client check). In live mode the backend answers 501.

### What the UI sends that the backend does not use yet

`attachmentIds`, and (via the removed picker) `policyId`. The UI also keeps `status`, `route` and `sources` on assistant messages in `history`; the backend keeps only `role` and `text`.

### Build output is committed

`ui/navisio-policy-desk/dist/server/index.js` is tracked in git. After changing `src/` or `server/`, run `npm run build` and commit the result, or the deployed handler and the source diverge. See [known-issues.md](known-issues.md).

## Other front-end files

`ui/app.py` is a Gradio stub that exits with a message. Not used.
