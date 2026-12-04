from dataclasses import dataclass
from typing import Optional

from contracts.common import ContextWindow
from contracts.rag import Chunk


@dataclass(frozen=True)
class SafetyIn:
    question: str
    context: ContextWindow


@dataclass(frozen=True)
class SafetyOut:
    """question and context are the sanitized copies, the only ones used downstream; None when blocked."""

    safety_pass: bool
    status_code: str  # "OK" when safety_pass, otherwise a block code
    question: Optional[str] = None
    context: Optional[ContextWindow] = None
    user_message: Optional[str] = None  # shown to the broker when blocked


@dataclass(frozen=True)
class ChunkVerdict:
    chunk_id: str
    safe: bool
    status_code: str  # "OK" when safe, otherwise a block code


@dataclass(frozen=True)
class ChunkSafetyIn:
    chunks: list[Chunk]


@dataclass(frozen=True)
class ChunkSafetyOut:
    """One verdict per input chunk; unsafe chunks are dropped, the others may be inserted."""

    results: list[ChunkVerdict]
