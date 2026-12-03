"""Decision model + dispatcher."""
from dataclasses import dataclass, field
from typing import Optional

from contracts.common import ContextWindow

ROUTES = ("quick_reply", "refuse", "lightweight", "agentic")


@dataclass(frozen=True)
class OrchestratorIn:
    question: str
    context: ContextWindow
    tau: Optional[float] = None  # confidence threshold; None = the frozen provisional one, <= 0 = no override


@dataclass(frozen=True)
class OrchestratorOut:
    route: str  # one of ROUTES
    reason: str
    confidence: float  # in [0, 1]; formula D on the calibrated head probabilities (provisional)
    head_probs: dict = field(default_factory=dict)  # {head: {label: prob}} as the model returned them, for the prediction log
