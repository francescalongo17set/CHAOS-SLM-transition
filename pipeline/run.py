"""The only code that composes systems.

question + context -> safety -> orchestrator -> {quick_reply | refuse | lightweight | agentic} -> verification
"""
import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

import agentic.run
import rag
import lightweight.src.run
import orch.model
import orch.run
import quick_reply.run
import safety.run
import verification.run
from contracts.agentic import AgenticIn
from contracts.common import Answer, ContextWindow
from contracts.lightweight import LightweightIn
from contracts.orchestrator import OrchestratorIn
from contracts.quick_reply import QuickReplyIn
from contracts.safety import SafetyIn
from contracts.verification import VerificationIn
from pipeline.attachments import ingest_attachments
from pipeline.context import build_context

log = logging.getLogger("pipeline")
REFUSAL = "Non posso aiutarti con questa richiesta."
BRANCHES = {
    "quick_reply": (quick_reply.run, QuickReplyIn),
    "lightweight": (lightweight.src.run, LightweightIn),
    "agentic": (agentic.run, AgenticIn),
}


@dataclass(frozen=True)
class Result:
    """The answer and what happened on the way (for the API and the logs)."""

    answer: Answer
    route: str  # "safety" when the safety check blocked the question, otherwise the orchestrator's route
    safety_code: str = "OK"
    confidence: Optional[float] = None  # orchestrator confidence; None when safety blocked
    passed: Optional[bool] = None  # verification verdict; None when nothing was verified
    notes: list[str] = field(default_factory=list)  # attachments that could not be fully ingested


def run(question: str, context: ContextWindow = ContextWindow()) -> Answer:
    r = run_detailed(question, context)
    return Answer(r.answer.text + "\n\n" + "\n".join(r.notes), r.answer.sources) if r.notes else r.answer


def _step(name: str, started: float, detail: str) -> None:
    log.info("%-12s %s  (%.0f ms)", name, detail, (time.perf_counter() - started) * 1000)


def run_detailed(question: str, context: ContextWindow = ContextWindow()) -> Result:
    t0 = time.perf_counter()
    t = time.perf_counter()
    notes = ingest_attachments(context)  # attachments enter the knowledge base before the question is processed
    if context.attachments:
        _step("attachments", t, f"{len(context.attachments)} attached, {len(notes)} note(s) {notes or ''}")
    t = time.perf_counter()
    checked = safety.run.run(SafetyIn(question, context))
    _step("safety", t, f"pass={checked.safety_pass} code={checked.status_code}")
    if not checked.safety_pass:
        log.info("DONE         route=safety (blocked)  total %.0f ms", (time.perf_counter() - t0) * 1000)
        return Result(Answer(checked.user_message or REFUSAL), "safety", checked.status_code, notes=notes)  # fixed text, nothing to verify

    question, context = checked.question, checked.context
    t = time.perf_counter()
    decision = orch.run.run(OrchestratorIn(question, context))
    route = decision.route
    _step("orchestrator", t, f"route={route} reason={decision.reason} confidence={decision.confidence}")
    if route == "refuse":
        log.info("DONE         route=refuse  total %.0f ms", (time.perf_counter() - t0) * 1000)
        return Result(Answer(REFUSAL), route, checked.status_code, decision.confidence, notes=notes)
    system, in_type = BRANCHES[route]
    t = time.perf_counter()
    answer = system.run(in_type(question, context)).answer
    _step(route, t, f"answer {len(answer.text)} chars, {len(answer.sources)} source(s) {[s.id for s in answer.sources][:5]}")
    t = time.perf_counter()
    verdict = verification.run.run(VerificationIn(question, route, answer))
    _step("verification", t, f"passed={verdict.passed}")
    log.info("DONE         route=%s  total %.0f ms", route, (time.perf_counter() - t0) * 1000)
    return Result(verdict.answer, route, checked.status_code, decision.confidence, verdict.passed, notes)


def warmup() -> None:
    """Load what the first request would otherwise wait for: the router and the embedder. Called once at server start."""
    orch.model.get_model()  # fails fast when the router cannot load
    try:
        kb = rag.default_kb()
        kb.require_base()
        kb.embedder.embed_query("warmup")
    except Exception:  # lightweight reports its own error per request; the server can still serve other routes
        log.warning("knowledge base not ready; lightweight answers will fail until it is built", exc_info=True)


if __name__ == "__main__":
    print(run(" ".join(sys.argv[1:]), build_context()))
