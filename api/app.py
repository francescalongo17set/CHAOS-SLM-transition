"""HTTP API for the Navisio UI. Run:  uvicorn api.app:app --port 8000

The UI's Node server forwards  GET /policies  and  POST /answers  here (NAVISIO_API_BASE=http://localhost:8000).
This layer only translates: it builds the ContextWindow, calls pipeline.run_detailed and maps the result. No system code here.
Authentication is the host's job (the UI server insists on a bearer token or session cookie before forwarding)."""
import logging
import threading
from collections import OrderedDict
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import pipeline.run as pipeline
from api.mapping import to_ui_answer
from api.policies import list_policies
from contracts.common import ContextWindow, Turn
from rag.kb import KnowledgeBaseMissing

log = logging.getLogger("api")
BUSY_MESSAGE = "Il servizio non è disponibile al momento. Riprova tra poco."
_lock = threading.Lock()  # the stores and the models assume one request at a time (single process)
_done: "OrderedDict[tuple, dict]" = OrderedDict()  # (conversationId, requestId) -> answer, so a retry never runs twice
MAX_REMEMBERED = 256


class HistoryItem(BaseModel):
    role: str
    text: str  # the UI keeps extra keys (status, route, ...) on assistant turns; they are ignored


class AnswerRequest(BaseModel):
    policyId: str
    edition: str = ""
    conversationId: str = Field(min_length=1)
    requestId: str = Field(min_length=1)
    question: str = Field(min_length=1, max_length=3000)
    history: list[HistoryItem] = Field(default_factory=list, max_length=40)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pipeline.warmup()
    yield


app = FastAPI(title="Navisio broker API", lifespan=lifespan)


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


@app.post("/answers")
def answers(req: AnswerRequest):
    key = (req.conversationId, req.requestId)
    with _lock:
        if key in _done:
            return _done[key]
        context = ContextWindow([Turn(h.role, h.text) for h in req.history], selected_policy=req.policyId, session_id=req.conversationId)
        try:
            body = to_ui_answer(pipeline.run_detailed(req.question, context))
        except KnowledgeBaseMissing:
            log.exception("knowledge base missing")
            return JSONResponse({"error": BUSY_MESSAGE}, status_code=503)
        except Exception:
            log.exception("pipeline failed")
            return JSONResponse({"error": BUSY_MESSAGE}, status_code=500)
        _done[key] = body
        while len(_done) > MAX_REMEMBERED:
            _done.popitem(last=False)
        return body
