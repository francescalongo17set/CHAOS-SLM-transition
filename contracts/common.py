from dataclasses import dataclass, field


@dataclass(frozen=True)
class Turn:
    role: str  # "user" | "assistant"
    content: str  # assistant turns hold the plain answer text


@dataclass(frozen=True)
class Attachment:
    """A document the broker attached to the prompt."""

    filename: str
    data: bytes


@dataclass(frozen=True)
class ContextWindow:
    history: list[Turn] = field(default_factory=list)
    selected_policy: str = ""
    library: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    session_id: str = ""  # owner of the attachments; scopes what the RAG may retrieve


@dataclass(frozen=True)
class Source:
    id: str
    text: str


@dataclass(frozen=True)
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)
