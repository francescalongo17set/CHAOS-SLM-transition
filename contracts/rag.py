"""Types of the shared RAG module (`rag/`)."""
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Block:
    """One text block of a page, in reading order. lines: (text, font size, is_bold)."""

    kind: str  # "text" | "table"
    lines: list[dict]  # {"t": str, "size": float, "bold": bool}


@dataclass(frozen=True)
class Page:
    page: int  # 1-based
    blocks: list[Block] = field(default_factory=list)


@dataclass(frozen=True)
class ParsedDocument:
    doc_id: str
    pages: list[Page] = field(default_factory=list)
    toc: list[list] = field(default_factory=list)  # PDF outline: [level, title, page]


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # deterministic: {doc_id}_p{page:03d}_c{n:02d}
    doc_id: str
    page: int
    section_path: str
    text: str
    metadata: dict = field(default_factory=dict)  # insurer, product, owner, ...


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    score: float
    page: int
    section_path: str
    text: str
    step: int = 0  # 0 = stage 1, 1.. = extra queries of the stage-2 loop


@dataclass(frozen=True)
class Retrieval:
    attachment_hits: list[Hit] = field(default_factory=list)  # round 1: the user's private library
    kb_hits: list[Hit] = field(default_factory=list)  # round 2: the seeded knowledge base


@dataclass(frozen=True)
class Scope:
    owner: str = ""  # user id; documents of other owners are never searched
    policy: str = ""  # doc_id of a seeded policy; when set, the seeded KB search is limited to it


@dataclass(frozen=True)
class Decision:
    """What the deciding model answers after seeing the hits so far."""

    need_more: bool
    query: Optional[str] = None  # question to run against the RAG when need_more


@dataclass(frozen=True)
class IngestResult:
    doc_id: str
    n_chunks: int  # chunks inserted
    n_dropped: int = 0  # chunks the safety check rejected
    note: str = ""  # shown to the broker when something went wrong or the document was only partly ingested
