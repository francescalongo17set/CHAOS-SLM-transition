"""Pipeline result -> the answer shape the Navisio UI validates (ui/navisio-policy-desk/server/api.mjs, validateAnswer)."""
import re

from contracts.common import Source
from pipeline.run import Result

VERIFICATION_LIVE = False  # flip when verification/run.py really checks answers; until then 'passed' would be a lie

ROUTE_NAMES = {"quick_reply": "quick", "refuse": "out_of_scope", "lightweight": "lightweight", "agentic": "agentic", "safety": "safety"}
_CHUNK = re.compile(r"^(?:kb:|att:)?(?P<doc>.+)_p\d{3}_c\d{2,}$")


def to_ui_source(s: Source) -> dict:
    """Source ids look like 'kb:zurich_salute_p012_c03' (see lightweight/src/run.py): document and section for the reader."""
    m = _CHUNK.match(s.id)
    chunk_id = s.id.split(":", 1)[-1]
    out = {"documentId": m["doc"] if m else s.id, "sectionId": chunk_id, "chunkId": chunk_id, "excerpt": s.text}  # excerpt: the UI shows it as is
    if s.title:
        out["title"] = s.title
    if s.page is not None:
        out["page"] = s.page
    if s.section:
        out["section"] = s.section
    return out


def status_of(r: Result) -> str:
    if r.status:  # "clarification" | "unanswered"
        return r.status
    if r.route in ("safety", "refuse"):
        return "refused"
    if r.route == "agentic":
        return "review"  # the agent (still a stub) will hand multi-step cases to the broker
    return "answered"


def verification_of(r: Result) -> str:
    if r.status or r.route in ("safety", "refuse", "quick_reply"):
        return "not_applicable"
    if not VERIFICATION_LIVE or r.passed is None:
        return "unavailable"
    return "passed" if r.passed else "failed"


def to_ui_answer(r: Result) -> dict:
    text = r.answer.text.strip() or "Non è stato possibile produrre una risposta."
    return {"route": ROUTE_NAMES[r.route], "status": status_of(r), "answer": text,
            "sources": [to_ui_source(s) for s in r.answer.sources], "verification": verification_of(r)}
