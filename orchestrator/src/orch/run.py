"""Orchestrator: router model -> confidence -> dispatcher. Chooses the path; never answers.

question + context -> Laya probabilities for 3 heads -> labels (argmax) -> confidence D -> route (+ low-confidence override).
tau: OrchestratorIn.tau, or the frozen provisional one when None; tau <= 0 switches the override off."""
import logging

from contracts.orchestrator import OrchestratorIn, OrchestratorOut
from orch import confidence as conf
from orch import dispatcher
from orch.model import build_state, get_model
from rag.build_kb import SEEDED

log = logging.getLogger("orch")
AVAILABLE_DOCS = tuple(sorted(SEEDED))  # the router saw the list of available documents; serving uses the seeded knowledge base


def run(x: OrchestratorIn) -> OrchestratorOut:
    heads = get_model().predict(build_state(x.question, x.context.history, AVAILABLE_DOCS))
    labels = {h: max(p, key=p.get) for h, p in heads.items()}
    c = conf.confidence(heads)
    tau = conf.TAU if x.tau is None else (x.tau if x.tau > 0 else None)
    route, reason = dispatcher.dispatch_with_confidence(
        labels["scope_check"], labels["feature_classification"], labels["complexity_estimation"], c, tau)
    log.info("orch route=%s reason=%s confidence=%.4f tau=%s labels=%s", route, reason, c, tau, labels)
    return OrchestratorOut(route=route, reason=reason, confidence=round(c, 4), head_probs=heads)
