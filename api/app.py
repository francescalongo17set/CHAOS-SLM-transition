"""HTTP API for the Navisio UI. Run:  uvicorn api.app:app --port 8000

The UI's Node server forwards  GET /policies  and  POST /answers  here (NAVISIO_API_BASE=http://localhost:8000).
This layer only translates: it builds the ContextWindow, calls pipeline.run_detailed and maps the result. No system code here.
User sign-in is the host's job (the UI server insists on a bearer token or session cookie before forwarding).
With NAVISIO_API_KEY set (the Modal deployment, mlops/serve_backend.py) every request must carry `Authorization: Bearer <key>`,
which only the UI server holds. The UI server also names the user in the X-User-Id header; /library is scoped to it. Nothing here
can tell a forged header from a real one, so only key holders may reach the API (known-issues: auth)."""
import hmac
import logging
import os
import threading
import time
from typing import Optional
from collections import OrderedDict
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import pipeline.library as lib
import pipeline.run as pipeline
from api import logs
from contracts.trace import capture, step
from api.mapping import to_ui_answer
from api.policies import list_policies
from contracts.common import ContextWindow, Turn
from rag.kb import KnowledgeBaseMissing

logs.setup()
log = logging.getLogger("api")
BUSY_MESSAGE = "Il servizio non è disponibile al momento. Riprova tra poco."
_lock = threading.Lock()  # the stores and the models assume one request at a time (single process)
_done: "OrderedDict[tuple, dict]" = OrderedDict()  # (conversationId, requestId) -> answer, so a retry never runs twice
MAX_REMEMBERED = 256


class HistoryItem(BaseModel):
    role: str
    text: str
    status: Optional[str] = None  # "clarification" tells the pipeline the user is replying to a request for more context; other extra keys are ignored


class AnswerRequest(BaseModel):
    attachmentIds: list[str] = Field(default_factory=list)
    policyId: str = ""  # the UI no longer picks a policy; "" means search all of them
    edition: str = ""
    conversationId: str = Field(min_length=1)
    requestId: str = Field(min_length=1)
    question: str = Field(min_length=1, max_length=3000)
    history: list[HistoryItem] = Field(default_factory=list, max_length=40)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pipeline.warmup()
    yield


# Recent FastAPI versions emit OpenTelemetry signals by themselves; with an opentelemetry-api of another version the first request
# raised "TypeError: get_logger() takes 1 positional argument" (CI, 4 Dec 2026). The backend has no exporter, so all three are off.
# Older FastAPI versions store unknown keyword arguments and ignore them, so this is safe there too.
app = FastAPI(title="Navisio broker API", lifespan=lifespan,
              telemetry={"tracing": False, "metrics": False, "logs": False})
if os.environ.get("NAVISIO_TUNER") == "1":  # dev tool: manual tau tuning on the golden set, page at /tuner
    from api import tuner
    app.include_router(tuner.make_router(_lock))


@app.middleware("http")
async def require_key(request: Request, call_next):
    key = os.environ.get("NAVISIO_API_KEY", "")
    is_page = request.method == "GET" and request.url.path == "/tuner"  # static HTML; it asks for the key and sends it on its calls
    if key and not is_page and not hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {key}".encode()):
        return _unauthorized()
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "Invalid question or context"}, status_code=400)  # the UI shows `error`


@app.get("/policies")
def policies():
    try:
        return {"policies": list_policies()}
    except Exception:
        log.exception("policies failed")
        return JSONResponse({"error": BUSY_MESSAGE}, status_code=503)


def _user(request: Request) -> str:
    return request.headers.get("x-user-id", "").strip()[:128]


def _unauthorized() -> JSONResponse:
    return JSONResponse({"error": "Accesso non autorizzato."}, status_code=401)


@app.get("/library")
def library(request: Request):
    user = _user(request)
    if not user:
        return _unauthorized()
    return {"documents": lib.list_documents(user)}


@app.post("/library")
def library_upload(request: Request, file: UploadFile = File(...)):
    user = _user(request)
    if not user:
        return _unauthorized()
    data = file.file.read(lib.MAX_BYTES + 1)
    try:
        with _lock:  # ingestion writes the store; same lock as the answers (single process, see known-issues)
            doc, created = lib.add_document(data, file.filename or "documento.pdf", user)
    except lib.LibraryError as e:
        return JSONResponse({"error": e.message}, status_code=e.status)
    except Exception:
        log.exception("library upload failed")
        return JSONResponse({"error": BUSY_MESSAGE}, status_code=500)
    log.info("library: %s %s (%d passages)", "added" if created else "already there", doc["title"], doc["passages"])
    return JSONResponse(doc, status_code=201 if created else 200)


@app.delete("/library/{doc_id}")
def library_delete(doc_id: str, request: Request):
    user = _user(request)
    if not user:
        return _unauthorized()
    try:
        with _lock:
            lib.delete_document(doc_id, user)
    except lib.LibraryError as e:
        return JSONResponse({"error": e.message}, status_code=e.status)
    return {"deleted": doc_id}


@app.post("/answers")
def answers(req: AnswerRequest, request: Request):
    key = (req.conversationId, req.requestId)
    with _lock:
        if key in _done:
            log.info("\n%s  %s  retry: stored answer returned", time.strftime("%H:%M:%S"), req.requestId[:8])
            return _done[key]
        log.info("\n%s  %s  %r  (history %d)", time.strftime("%H:%M:%S"), req.requestId[:8], req.question[:200], len(req.history))
        context = ContextWindow([Turn(h.role, h.text, h.status or "") for h in req.history], selected_policy=req.policyId, user_id=_user(request),
                                attachment_count=len(set(req.attachmentIds)))
        with capture() as events:
            try:
                result = pipeline.run_detailed(req.question, context)
                with step("Response prepared") as event:
                    body = to_ui_answer(result)
                    event["detail"] = body["status"]
            except KnowledgeBaseMissing:
                log.exception("knowledge base missing")
                return JSONResponse({"error": BUSY_MESSAGE, "trace": events}, status_code=503)
            except Exception:
                log.exception("pipeline failed")
                return JSONResponse({"error": BUSY_MESSAGE, "trace": events}, status_code=500)
        body["trace"] = events
        _done[key] = body
        while len(_done) > MAX_REMEMBERED:
            _done.popitem(last=False)
        return body
