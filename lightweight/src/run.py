"""Lightweight: RAG + answer writer (Qwen3.5-4B + LoRA on Modal, mlops/serve_modal.py).

Env: LIGHTWEIGHT_URL, LIGHTWEIGHT_API_KEY (required), LIGHTWEIGHT_MODEL (default lightweight-writer),
LIGHTWEIGHT_BACKEND (modal by default, "stub" for placeholder text without network)."""
import importlib.util
import json
import os
import urllib.request
from pathlib import Path

from contracts.trace import step
from contracts.common import Answer, Source
from contracts.lightweight import LightweightIn, LightweightOut
from contracts.rag import Decision, Retrieval, Scope
from lightweight.src.abstain import ABSENT_ANSWER, is_abstention
from rag import gather
from rag.retrieval import doc_title

MAX_NEW_TOKENS = 256
TIMEOUT_S = 600


def _load_prompt():
    """The folder is called fine-tuning (a hyphen), so it cannot be imported as a package."""
    path = Path(__file__).resolve().parents[1] / "fine-tuning" / "common" / "prompt.py"
    spec = importlib.util.spec_from_file_location("lightweight_prompt", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prompt = _load_prompt()


def decide(question: str, retrieval: Retrieval) -> Decision:
    """STUB. The answer-writer SLM will read the hits and either answer or write a follow-up query (need_more=True)."""
    return Decision(need_more=False)


def _complete(text: str) -> str:
    """One greedy chat completion from the Modal endpoint; the raw model output. Raises on any HTTP or network error."""
    url, key = os.environ.get("LIGHTWEIGHT_URL"), os.environ.get("LIGHTWEIGHT_API_KEY")
    if not (url and key):
        raise RuntimeError("LIGHTWEIGHT_URL and LIGHTWEIGHT_API_KEY must be set (see .env.example); LIGHTWEIGHT_BACKEND=stub skips the model")
    body = {"model": os.environ.get("LIGHTWEIGHT_MODEL") or "lightweight-writer",
            "messages": [{"role": "user", "content": text}], "temperature": 0, "max_tokens": MAX_NEW_TOKENS}
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(),
        {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def write(question: str, retrieval: Retrieval) -> LightweightOut:
    """Ask the writer; sources are the passages it cites (all passages when it cites none that we retrieved)."""
    hits = [("att:", h) for h in retrieval.attachment_hits] + [("kb:", h) for h in retrieval.kb_hits]
    chunks = [{"chunk_id": h.chunk_id, "page": h.page, "section_path": h.section_path, "text": h.text} for _, h in hits]
    raw = _complete(prompt.build_prompt(question, chunks))
    if is_abstention(raw):
        return LightweightOut(Answer(ABSENT_ANSWER), abstained=True)
    try:
        parsed = json.loads(raw)
        text = parsed["risposta"]
        if not isinstance(text, str):
            raise TypeError("risposta is not text")
    except (ValueError, TypeError, KeyError) as e:  # a format failure is an error, never shown to a broker as an answer
        raise ValueError(f"writer returned unusable output: {raw[:200]!r}") from e
    cited = set(parsed.get("chunk_ids") or [])
    sources = [_source(p, h) for p, h in hits if h.chunk_id in cited] \
        or [_source(p, h) for p, h in hits]
    return LightweightOut(Answer(text, sources))


def _source(prefix: str, h) -> Source:
    """A citation with its document title, page and section. Attachment doc ids are hashes (no filename is stored), so they get no title."""
    title = "" if prefix == "att:" else doc_title(h.doc_id)
    return Source(prefix + h.chunk_id, h.text, title, h.page, h.section_path)


def run(x: LightweightIn) -> LightweightOut:
    with step("Knowledge base retrieval") as event:
        retrieval, rounds = gather(x.question, decide, Scope(owner=x.context.user_id, policy=x.context.selected_policy))
        event["detail"] = (f"{len(rounds or [])} search rounds · {len(retrieval.attachment_hits)} private passages"
                           f" · {len(retrieval.kb_hits or [])} policy passages")
    sources = [_source("att:", h) for h in retrieval.attachment_hits] \
        + [_source("kb:", h) for h in retrieval.kb_hits]
    if not sources:  # nothing retrieved = nothing to write from
        return LightweightOut(Answer(ABSENT_ANSWER), abstained=True)
    if (os.environ.get("LIGHTWEIGHT_BACKEND") or "modal") == "modal":
        with step("Answer writer") as event:
            result = write(x.question, retrieval)
            event["detail"] = "Abstained" if result.abstained else f"{len(result.answer.sources)} source references returned"
            return result
    with step("Answer writer", "Stub"):
        return LightweightOut(Answer(f"[lightweight stub] answer writer not implemented yet ({len(sources)} passages retrieved)", sources))
