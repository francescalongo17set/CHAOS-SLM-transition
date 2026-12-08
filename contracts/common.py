from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Turn:
    role: str  # "user" | "assistant"
    content: str  # assistant turns hold the plain answer text
    status: str = ""  # UI status of an assistant turn ("clarification", ...); "" when unknown


@dataclass(frozen=True)
class ContextWindow:
    history: list[Turn] = field(default_factory=list)
    selected_policy: str = ""
    library: str = ""
    user_id: str = ""  # owner of the private library; scopes what the RAG may retrieve
    attachment_count: int = 0  # PDFs attached to this turn, independent of library size


@dataclass(frozen=True)
class Source:
    id: str
    text: str
    title: str = ""  # readable document title; empty when unknown
    page: Optional[int] = None
    section: str = ""


@dataclass(frozen=True)
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)
