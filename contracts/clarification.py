"""Ask for clarification: what the user is told when a system abstains."""
from dataclasses import dataclass, field

from contracts.common import ContextWindow


@dataclass(frozen=True)
class ClarificationIn:
    question: str  # the (combined) question that could not be answered
    context: ContextWindow
    round: int = 1  # 1-based: how many times the user has been asked, this one included


@dataclass(frozen=True)
class ClarificationOut:
    message: str  # shown to the user as the answer
    accepts: list[str] = field(default_factory=lambda: ["text", "pdf"])  # what the user may send back; empty when final
    final: bool = False  # True when the rounds are used up: the conversation turn ends as "unanswered"
