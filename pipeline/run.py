"""The only code that composes systems.

question + context -> safety -> orchestrator -> {quick_reply | refuse | lightweight | agentic} -> verification
"""
import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

import agentic.run
import clarification.run
import rag
import lightweight.src.run
import orch.model
import orch.run
import quick_reply.run
import safety.run
import verification.run
from contracts.trace import step
from contracts.agentic import AgenticIn
from contracts.clarification import ClarificationIn
from contracts.common import Answer, ContextWindow
from contracts.lightweight import LightweightIn
from contracts.orchestrator import OrchestratorIn
from contracts.quick_reply import QuickReplyIn
from contracts.safety import SafetyIn
from contracts.verification import VerificationIn
from pipeline.context import build_context
from quick_reply.templates import refusal

log = logging.getLogger("pipeline")
REFUSAL = "Non posso aiutarti con questa richiesta."  # terse fallback for safety blocks without a user_message
INSURANCE_WORDS = ("polizz", "assicur", "sinistr", "franchigi", "massimal", "premio", "copertur", "garanzi", "risarcim",
                   "indennizz", "esclusion", "clausol", "contraent", "broker", "danni", "danno", "pdf", "document", "contratt")


def off_topic(question: str) -> bool:
    """Cheap rule: no insurance vocabulary at all."""
    q = question.lower()
    return not any(w in q for w in INSURANCE_WORDS)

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
    status: str = ""  # "clarification" (the user is asked for more context) | "unanswered" (rounds used up); "" otherwise


def run(question: str, context: ContextWindow = ContextWindow()) -> Answer:
    r = run_detailed(question, context)
    return r.answer


CONTEXT_LABEL = "Contesto aggiuntivo"


def merge_clarification(question: str, context: ContextWindow) -> tuple[str, int]:
    """If the user is replying to clarification requests, returns (original question + the added context, requests so far).

    The server is stateless: the chain is read from the history (assistant turns with status "clarification", each preceded by the user turn it answered)."""
    h, i, said = context.history, len(context.history) - 1, []
    while i >= 1 and h[i].role == "assistant" and h[i].status == "clarification" and h[i - 1].role == "user":
        said.insert(0, h[i - 1].content)
        i -= 2
    if not said:
        return question, 0
    return f"{said[0]}\n\n{CONTEXT_LABEL}: " + " ".join(said[1:] + [question]), len(said)


def _step(name: str, started: float, detail: str) -> None:
    log.info("  %-11s %s  [%.0f ms]", name, detail, (time.perf_counter() - started) * 1000)


def _done(route: str, t0: float, outcome: str = "") -> None:
    log.info("  => %s%s  [total %.0f ms]", route, f" {outcome}" if outcome else "", (time.perf_counter() - t0) * 1000)


def run_detailed(question: str, context: ContextWindow = ContextWindow()) -> Result:
    t0 = time.perf_counter()
    with step("Request context") as event:
        question, asked = merge_clarification(question, context)
        event["attachmentCount"] = context.attachment_count
        event["detail"] = f"{len(context.history)} prior turns · {asked} clarification rounds"
    t = time.perf_counter()
    with step("Safety gate") as event:
        checked = safety.run.run(SafetyIn(question, context))
        event["state"] = "Passed" if checked.safety_pass else "Blocked"
    _step("safety", t, "ok" if checked.safety_pass else f"BLOCKED ({checked.status_code})")
    if not checked.safety_pass:
        _done("safety", t0, "(blocked)")
        return Result(Answer(checked.user_message or REFUSAL), "safety", checked.status_code)  # fixed text, nothing to verify

    question, context = checked.question, checked.context
    decision = orch.run.run(OrchestratorIn(question, context))
    route = decision.route
    if route == "refuse":
        _done(route, t0)
        with step("Scope refusal", "Template"):
            answer = Answer(refusal(off_topic(question)))
        return Result(answer, route, checked.status_code, decision.confidence)
    system, in_type = BRANCHES[route]
    t = time.perf_counter()
    if route == "lightweight":
        out = system.run(in_type(question, context))
    else:
        name, state = ("Agentic runner", "Stub") if route == "agentic" else ("Quick reply", "Template")
        with step(name, state):
            out = system.run(in_type(question, context))
    answer = out.answer
    ids = [s.id for s in answer.sources]
    _step(route, t, f"{len(answer.text)} chars, {len(ids)} sources" + (f": {', '.join(ids[:3])}{' ...' if len(ids) > 3 else ''}" if ids else ""))
    if getattr(out, "abstained", False):  # the system lacks context: ask the user instead of verifying a non-answer
        with step("Clarification") as event:
            ask = clarification.run.run(ClarificationIn(question, context, asked + 1))
            event["detail"] = f"Round {asked + 1} · " + ("limit reached" if ask.final else "more information requested")
        status = "unanswered" if ask.final else "clarification"
        _done(route, t0, f"({status}, round {asked + 1})")
        return Result(Answer(ask.message), route, checked.status_code, decision.confidence, status=status)
    t = time.perf_counter()
    with step("Verification", "Stub") as event:
        verdict = verification.run.run(VerificationIn(question, route, answer))
        event["detail"] = "Pass-through verifier; no evidence check performed."
    _step("verification", t, "passed" if verdict.passed else f"passed={verdict.passed}")
    _done(route, t0)
    return Result(verdict.answer, route, checked.status_code, decision.confidence, verdict.passed)


def warmup() -> None:
    """Load what the first request would otherwise wait for: the router and the embedder. Called once at server start."""
    orch.model.get_model()  # fails fast when the router cannot load
    safety.run.get_default_engine()  # same for safety: a real guard loads (or downloads) now, not during the first question
    try:
        kb = rag.default_kb()
        kb.require_base()
        kb.embedder.embed_query("warmup")
    except Exception:  # lightweight reports its own error per request; the server can still serve other routes
        log.warning("knowledge base not ready; lightweight answers will fail until it is built", exc_info=True)


if __name__ == "__main__":
    print(run(" ".join(sys.argv[1:]), build_context()))
