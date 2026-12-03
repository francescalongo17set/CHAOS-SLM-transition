from typing import Optional, Protocol

from contracts.rag import Chunk, ParsedDocument


class Chunker(Protocol):
    def chunk(self, doc: ParsedDocument, extra_metadata: Optional[dict] = None) -> list[Chunk]:
        """Split a parsed document into chunks; extra_metadata (e.g. the owner) is merged into every chunk's metadata."""
