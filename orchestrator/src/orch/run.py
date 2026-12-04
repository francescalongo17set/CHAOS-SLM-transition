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


def _fmt(p: dict) -> str:
    return "  ".join(f"{k}={v:.4f}" for k, v in sorted(p.items(), key=lambda kv: -kv[1]))


def run(x: OrchestratorIn) -> OrchestratorOut:
    heads = get_model().predict(build_state(x.question, x.context.history, AVAILABLE_DOCS))
    labels = {h: max(p, key=p.get) for h, p in heads.items()}
    c = conf.confidence(heads)
    tau = conf.TAU if x.tau is None else (x.tau if x.tau > 0 else None)
    route, reason = dispatcher.dispatch_with_confidence(
        labels["scope_check"], labels["feature_classification"], labels["complexity_estimation"], c, tau)
    if log.isEnabledFor(logging.INFO):
        cal = conf.calibrate(heads)
        lines = [f"  {h:<24} raw  {_fmt(heads[h])}\n  {'':<24} calib {_fmt(cal[h])}  -> {labels[h]}" for h in heads]
        log.info("decision model (%s): probabilities per head\n%s\n  confidence D=%.4f tau=%s", get_model().name, "\n".join(lines), c, tau)
        log.info("dispatcher: %s  [reason=%s] => route=%s", dispatcher.rule_text(
            labels["scope_check"], labels["feature_classification"], labels["complexity_estimation"], c, tau), reason, route)
    return OrchestratorOut(route=route, reason=reason, confidence=round(c, 4), head_probs=heads)
