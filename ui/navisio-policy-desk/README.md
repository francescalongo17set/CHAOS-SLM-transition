# Navisio Policy Desk
React broker UI and same-origin HTTP gateway. Run npm ci, npm run build, then npm start. Open http://localhost:3000. Run npm test for API contract tests.

## Customize
Edit src/main.jsx for layout, conversation, clause reader, trace and suggested questions. Edit src/style.css for typography, colors and responsive layout. The core theme variables are in :root. src/client.js defines the browser adapter. server/api.mjs maps upstream and demonstration endpoints. Rebuild after source changes.

## Connect your backend
Set NAVISIO_API_BASE on the server to your orchestrator base including its version prefix, for example https://your-service.example/v1. Restart the local server or set the corresponding deployment variable. Leave unset for the fictional demo. A live API failure surfaces an error to the broker. The UI never chooses a live route.

Serve the desk under your authenticated host. Provide window.navisioHost.getAccessToken as an async function supplied by your host before mounting React, or configure NAVISIO_SESSION_COOKIE with the name of the authenticated session cookie delivered to the gateway and recognized by the upstream. The gateway forwards the broker identity. The upstream must validate it, scope policies by broker, and authorize each question. Never put a service secret in the client.

GET /policies returns {"policies":[{"id":"HP-2048","title":"Home protection","edition":"2026.1","documents":[{"id":"wording","title":"Policy wording","page":8,"sections":[{"id":"4.1","title":"Resulting damage","text":"Example wording"}]}]}]}. Each document entry is one displayable excerpt/page. Use distinct document IDs for multiple pages. Only return authorized excerpts. An empty policies array is supported.

POST /answers receives policyId, edition, question, conversationId, requestId and history. History contains up to 40 previous user/assistant messages with role and text, and prior answer metadata. Treat client history as untrusted context. Request retries reuse the Idempotency-Key header and requestId. Deduplicate upstream if the orchestrator performs side effects.

Return this shape:
{"route":"lightweight","status":"answered","answer":"Your response","sources":[{"documentId":"wording","sectionId":"4.1"}],"verification":"unavailable"}

Routes: quick, out_of_scope, lightweight, agentic, safety.
Statuses: answered, clarification, review, refused, unanswered.
Verification: unavailable, pending, passed, failed, not_applicable.

Your backend owns safety, scope/complexity classification, dispatch, retrieval and generation, escalation, verification and outcome selection. Return review or unanswered when a required route is unavailable. Use passed only when the verifier actually runs and passes. The UI displays the returned final outcome. Pending is a snapshot; this interface currently has no asynchronous job polling. Conversation state is held in memory and resets on reload or policy switch. The demo implements example scenarios with deterministic fixtures. No production model or carrier data is included.
