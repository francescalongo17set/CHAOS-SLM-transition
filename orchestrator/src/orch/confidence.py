"""Confidence of the router's answer: formula D on calibrated head probabilities (PROVISIONAL).

Ported from orchestrator/confidence/ (confidence.py, RESULTS.md). The frozen settings are in confidence.json: per-head
temperatures, weights 5:1:5 and tau. They are provisional until they are refit on a human-verified gold set.

Input: the probabilities `predict()` returned for each head, {head: {label: prob}}. Pure functions, no model needed.
Convention: confidence > tau -> a lightweight prediction stays lightweight; <= tau -> agentic."""
import json
import math
from pathlib import Path

CONFIG = json.loads((Path(__file__).with_name("confidence.json")).read_text(encoding="utf-8"))
HEADS = ("scope_check", "feature_classification", "complexity_estimation")
TAU = CONFIG["tau_D"]["tau"]


def _ln(x: float) -> float:
    return math.log(max(x, 1e-12))


def retemper(p: dict, factor: float) -> dict:
    """p_new proportional to p**factor (argmax unchanged)."""
    z = {k: factor * _ln(v) for k, v in p.items()}
    m = max(z.values())
    e = {k: math.exp(v - m) for k, v in z.items()}
    s = sum(e.values())
    return {k: v / s for k, v in e.items()}


def calibrate(head_probs: dict, config: dict = CONFIG) -> dict:
    """Undo the temperature the model applied while logging (5.0), then apply the fitted one: calibrated = retemper(retemper(p, 5.0), 1/T)."""
    t0 = config["logged_temperature"]
    return {h: retemper(retemper(head_probs[h], t0), 1.0 / config["temperatures"][h]) for h in HEADS}


def confidence(head_probs: dict, config: dict = CONFIG) -> float:
    """D: weighted geometric mean of the top calibrated probability of each head. In [0, 1]."""
    cal = calibrate(head_probs, config)
    w = config["weights"]
    return math.exp(sum(w[h] * _ln(max(cal[h].values())) for h in HEADS) / sum(w[h] for h in HEADS))
