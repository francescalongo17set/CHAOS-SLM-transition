"""Orchestrator: router model -> confidence -> dispatcher. Chooses the path; never answers.

question + context -> Laya probabilities for 3 heads -> labels (argmax) -> confidence D -> route (+ low-confidence override).
tau: OrchestratorIn.tau, or the serving one (env NAVISIO_TAU, else confidence.json; changeable live from the tuner) when None; tau <= 0 switches the override off."""
import logging
import time

from contracts.trace import step
from contracts.orchestrator import OrchestratorIn, OrchestratorOut
from orch import confidence as conf
from orch import dispatcher
from orch.model import build_state, get_model
from rag.build_kb import SEEDED

log = logging.getLogger("orch")
AVAILABLE_DOCS = tuple(sorted(SEEDED))  # the router saw the list of available documents; serving uses the seeded knowledge base


def _fmt(p: dict, top: int = 3) -> str:
    ranked = sorted(p.items(), key=lambda kv: -kv[1])
    return " | ".join(f"{k} {v:.3f}" for k, v in ranked[:top]) + (f" | +{len(ranked) - top} more" if len(ranked) > top else "")


def run(x: OrchestratorIn) -> OrchestratorOut:
    t0 = time.perf_counter()
    with step("Router") as event:
        model = get_model()
        heads = model.predict(build_state(x.question, x.context.history, AVAILABLE_DOCS))
        labels = {h: max(p, key=p.get) for h, p in heads.items()}
        c = conf.confidence(heads)
        event.update(model=model.name, headProbabilities=heads, detail="Predicted scope, feature and complexity.")
    with step("Dispatcher") as event:
        tau = conf.TAU if x.tau is None else x.tau
        tau = tau if tau > 0 else None
        args = (labels["scope_check"], labels["feature_classification"], labels["complexity_estimation"], c, tau)
        route, reason = dispatcher.dispatch_with_confidence(*args)
        rule = dispatcher.rule_text(*args)
        event.update(route=route, confidence=c, threshold=tau, rule=rule, detail=reason)
    if log.isEnabledFor(logging.INFO):
        cal = conf.calibrate(heads)
        short = {"scope_check": "scope", "feature_classification": "feature", "complexity_estimation": "complexity"}
        rows = [f"  {'router' if i == 0 else '':<11} {short[h]:<10} {_fmt(heads[h])}  =>  {labels[h]} (calibrated {max(cal[h].values()):.3f})"
                for i, h in enumerate(heads)]
        rows.append(f"  {'':<11} {'confidence':<10} D={c:.3f}  tau={'off' if tau is None else format(tau, '.3f')}  [{get_model().name}, {(time.perf_counter() - t0) * 1000:.0f} ms]")
        log.info("\n".join(rows))
        log.info("  %-11s %s  =>  %s (%s)", "dispatcher", rule.split(" -> ")[0], route, reason)
    return OrchestratorOut(route=route, reason=reason, confidence=round(c, 4), head_probs=heads)


def inspect(question: str, history) -> dict:
    """What the router and the confidence say about a question, with no routing decision for tau (used by the tau tuner, api/tuner.py).

    `base_route` / `base_reason` / `base_rule` come from the dispatcher with the override OFF: rules R1 to R4 and R6.
    The only thing tau adds is R5 (a lightweight base route with confidence <= tau goes to agentic), applied by the caller."""
    heads = get_model().predict(build_state(question, history, AVAILABLE_DOCS))
    labels = {h: max(p, key=p.get) for h, p in heads.items()}
    c = conf.confidence(heads)
    args = (labels["scope_check"], labels["feature_classification"], labels["complexity_estimation"])
    route, reason = dispatcher.dispatch_with_confidence(*args, c, None)
    return {"heads": heads, "calibrated": conf.calibrate(heads), "labels": labels, "confidence": c,
            "base_route": route, "base_reason": reason, "base_rule": dispatcher.rule_text(*args, c, None),
            "weights": conf.CONFIG["weights"], "default_tau": conf.DEFAULT_TAU, "model": get_model().name}
