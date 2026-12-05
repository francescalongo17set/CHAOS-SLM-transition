"""RAG + answer writer."""
from dataclasses import dataclass

from contracts.common import Answer, ContextWindow


@dataclass(frozen=True)
class LightweightIn:
    question: str
    context: ContextWindow


@dataclass(frozen=True)
class LightweightOut:
    answer: Answer
    abstained: bool = False  # True when the system could not answer for lack of context: the pipeline then asks for clarification
