"""Deterministic dispatcher, v2 (4 routes, no clarification). Rule table, first match wins.

Ported from orchestrator/baselines/common/dispatcher.py (handbook chapter 04, decisions C-14, C-35 to C-37).
Plus the confidence override of C-15, as tuned in orchestrator/confidence/: a *lightweight* prediction whose confidence
is not above tau goes to agentic. Refuse and quick_reply are never overridden (no refuse gate: owner decision)."""
from typing import Optional

ROUTES = ("lightweight", "agentic", "refuse", "quick_reply")
SENSITIVE_FEATURES = {"ibip_screening", "client_drafting"}


def dispatch(scope_check: str, feature: str, complexity: Optional[str]) -> str:
    """Route from the three selected labels, with no confidence."""
    if scope_check == "out_of_scope":
        return "refuse"
    if scope_check == "quick_reply":
        return "quick_reply"
    if feature in SENSITIVE_FEATURES or complexity == "complex":
        return "agentic"
    return "lightweight"


def dispatch_with_confidence(scope_check: str, feature: str, complexity: Optional[str],
                             confidence: float, tau: Optional[float]) -> tuple[str, str]:
    """Returns (route, reason). tau None means no override."""
    route = dispatch(scope_check, feature, complexity)
    if route == "lightweight" and tau is not None and confidence <= tau:
        return "agentic", "low_confidence"
    reasons = {"refuse": "out_of_scope", "quick_reply": "quick_reply", "lightweight": "simple_lookup"}
    if route == "agentic":
        return route, "sensitive_feature" if feature in SENSITIVE_FEATURES else "complex_request"
    return route, reasons[route]


def rule_text(scope_check: str, feature: str, complexity: Optional[str], confidence: float, tau: Optional[float]) -> str:
    """The rule of the table that fired, in words, for the logs. Mirrors dispatch() and dispatch_with_confidence()."""
    if scope_check == "out_of_scope":
        return "R1 scope_check=out_of_scope -> refuse"
    if scope_check == "quick_reply":
        return "R2 scope_check=quick_reply -> quick_reply"
    if feature in SENSITIVE_FEATURES:
        return f"R3 feature={feature} is sensitive -> agentic"
    if complexity == "complex":
        return "R4 complexity=complex -> agentic"
    if tau is not None and confidence <= tau:
        return f"R5 lightweight overridden: confidence {confidence:.4f} <= tau {tau} -> agentic"
    return "R6 in scope, not sensitive, simple -> lightweight" + (f" (confidence {confidence:.4f} > tau {tau})" if tau is not None else " (no override)")
