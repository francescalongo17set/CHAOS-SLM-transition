"""Confidence aggregators A-E and the scope gate H, as pure functions of per-head probability dicts.
(F, the logistic stack, and G, per-head thresholds, need fitted parameters; they live in run_confidence_sweep.py.)

Inputs: `scope`, `feat`, `cx` are {label: prob} dicts for scope_check, feature_classification, complexity_estimation.
The *selected* label of a head is its argmax. tau semantics (README): confidence > tau -> Lightweight, <= tau -> Agentic."""
import math

SENSITIVE = ("ibip_screening", "client_drafting")


def top(p): return max(p.values())
def _ln(x): return math.log(max(x, 1e-12))
def pin(scope): return scope["in_scope"]
def sens(feat): return sum(feat.get(k, 0.0) for k in SENSITIVE)
def pcomplex(cx): return cx["complex"]


def retemper(p, factor):
    """p_new proportional to p**factor. Going from logged temperature T0 to T1 uses factor = T0 / T1 (argmax unchanged)."""
    z = {k: factor * _ln(v) for k, v in p.items()}; m = max(z.values()); e = {k: math.exp(v - m) for k, v in z.items()}; s = sum(e.values())
    return {k: v / s for k, v in e.items()}


# --- A-D: functions of the selected-label probabilities -------------------------------------------------------------
def conf_min(scope, feat, cx): return min(top(scope), top(feat), top(cx))                              # A (current)
def conf_mean(scope, feat, cx): return (top(scope) + top(feat) + top(cx)) / 3                           # B
def conf_geo(scope, feat, cx): return math.exp((_ln(top(scope)) + _ln(top(feat)) + _ln(top(cx))) / 3)    # C
def conf_wgeo(scope, feat, cx, w=(3, 1, 2)):                                                            # D
    return math.exp((w[0] * _ln(top(scope)) + w[1] * _ln(top(feat)) + w[2] * _ln(top(cx))) / sum(w))


# --- E: route posterior ------------------------------------------------------------------------------------------------
def route_posterior(scope, feat, cx):
    """P(route) under independent heads and the dispatcher rules. Sums to 1."""
    i, s, c = pin(scope), sens(feat), pcomplex(cx)
    return {"refuse": scope["out_of_scope"], "quick_reply": scope["quick_reply"],
            "agentic": i * (1 - (1 - s) * (1 - c)), "lightweight": i * (1 - s) * (1 - c)}
def conf_route(scope, feat, cx): return route_posterior(scope, feat, cx)["lightweight"]                # E


# --- F features (the fit itself is in the sweep) ----------------------------------------------------------------------
def stack_features(scope, feat, cx, kind="selected"):
    if kind == "selected": return [_ln(top(scope)), _ln(top(feat)), _ln(top(cx))]
    return [_ln(pin(scope)), _ln(1 - sens(feat)), _ln(1 - pcomplex(cx))]


# --- H: scope gate -----------------------------------------------------------------------------------------------------
def scope_gate(scope, theta):
    """True = escalate even though the argmax is in_scope, because P(out_of_scope) >= theta."""
    return scope["out_of_scope"] >= theta


AGGREGATORS = {"A_min": conf_min, "B_mean": conf_mean, "C_geo": conf_geo, "D_wgeo_3:1:2": conf_wgeo, "E_route": conf_route}
