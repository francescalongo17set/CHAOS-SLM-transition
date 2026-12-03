"""Document ingestion steps. They are separate on purpose: the pipeline puts the safety check between chunk and store."""
import hashlib
from typing import Optional

from contracts.rag import Chunk, IngestResult
from rag.chunking.generic import GenericChunker
from rag.chunking.policy import PolicyChunker
from rag.kb import KnowledgeBase, default_kb
from rag.parsing.pdf import PdfParser

CHUNKERS = {"generic": GenericChunker, "policy": PolicyChunker}


def attachment_doc_id(data: bytes, owner: str) -> str:
    """Same file + same owner = same id (re-attaching is a no-op); another owner gets its own copy."""
    return "att_" + hashlib.sha256(owner.encode() + b"\0" + data).hexdigest()[:16]


def parse(data: bytes, doc_id: str):
    return PdfParser().parse(data, doc_id)


def chunk(doc, kind: str = "generic", extra_metadata: Optional[dict] = None) -> list[Chunk]:
    return CHUNKERS[kind]().chunk(doc, extra_metadata)


def embed_chunks(chunks: list[Chunk], kb: Optional[KnowledgeBase] = None):
    return (kb or default_kb()).embedder.embed_passages([c.text for c in chunks])


def add_chunks(chunks: list[Chunk], layer: str = "attachments", kb: Optional[KnowledgeBase] = None) -> None:
    kb = kb or default_kb()
    if chunks:
        getattr(kb, layer).add(chunks, embed_chunks(chunks, kb))


def delete_document(doc_id: str, layer: str = "attachments", kb: Optional[KnowledgeBase] = None) -> int:
    return getattr(kb or default_kb(), layer).delete(doc_id)


def ingest(data: bytes, owner: str, kb: Optional[KnowledgeBase] = None) -> IngestResult:
    """parse -> chunk -> embed -> store, no safety gate. The pipeline composes the steps itself to add the gate."""
    kb = kb or default_kb()
    doc_id = attachment_doc_id(data, owner)
    if doc_id in kb.attachments.doc_ids():
        return IngestResult(doc_id, 0, note="already attached")
    chunks = chunk(parse(data, doc_id), "generic", {"owner": owner})
    add_chunks(chunks, "attachments", kb)
    return IngestResult(doc_id, len(chunks), note="" if chunks else "no text found in the document")
