from typing import Protocol

from contracts.rag import ParsedDocument


class UnsupportedDocument(ValueError):
    """The file cannot be parsed (type, size or page limit); the message is meant for the user."""


class Parser(Protocol):
    def parse(self, data: bytes, doc_id: str) -> ParsedDocument: ...
