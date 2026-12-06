"""The private library: a user's PDFs. parse -> chunk -> safety check -> embed -> store, all or nothing.

A document that cannot be ingested raises LibraryError with an HTTP status and a message for the user (Italian)."""
import logging
import time
from typing import Optional

import rag
import safety.run
from contracts.rag import Chunk
from contracts.safety import ChunkSafetyIn
from rag.kb import KnowledgeBase
from rag.parsing.base import UnsupportedDocument

log = logging.getLogger("pipeline")
MAX_BYTES = 10 * 1024 * 1024  # the UI server enforces the same limit


class LibraryError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _summary(doc_id: str, chunks: list[Chunk]) -> dict:
    m = chunks[0].metadata
    return {"id": doc_id, "title": m.get("filename", doc_id), "pages": m.get("pages", 0), "passages": len(chunks),
            "uploadedAt": m.get("uploaded_at", "")}


def list_documents(owner: str, kb: Optional[KnowledgeBase] = None) -> list[dict]:
    """The owner's documents, newest first."""
    kb = kb or rag.default_kb()
    docs: dict[str, list[Chunk]] = {}
    for c in kb.attachments.chunks:
        if owner and c.metadata.get("owner") == owner:
            docs.setdefault(c.doc_id, []).append(c)
    return sorted((_summary(d, cs) for d, cs in docs.items()), key=lambda d: d["uploadedAt"], reverse=True)


def add_document(data: bytes, filename: str, owner: str, kb: Optional[KnowledgeBase] = None) -> tuple[dict, bool]:
    """Returns (document, created). The same file of the same owner is not ingested twice: created is False."""
    kb = kb or rag.default_kb()
    if not owner:
        raise LibraryError(401, "Accesso non autorizzato.")
    if len(data) > MAX_BYTES:
        raise LibraryError(413, "Il file supera il limite di 10 MB.")
    if not data.startswith(b"%PDF"):
        raise LibraryError(415, "Sono accettati solo file PDF.")
    doc_id = rag.attachment_doc_id(data, owner)
    existing = [c for c in kb.attachments.chunks if c.doc_id == doc_id]
    if existing:
        return _summary(doc_id, existing), False
    try:
        parsed = rag.parse(data, doc_id)
    except UnsupportedDocument as e:
        log.info("library: %s refused: %s", filename, e)
        raise LibraryError(422, "Impossibile leggere il PDF: il file è danneggiato o troppo grande.") from e
    meta = {"owner": owner, "filename": filename, "pages": len(parsed.pages), "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    chunks = rag.chunk(parsed, "generic", meta)
    if not chunks:
        raise LibraryError(422, "Nel PDF non c'è testo selezionabile (forse è una scansione). Carica una versione con testo.")
    # offline_ingestion: score outside the shared chat executor, so a slow upload cannot open the chat circuit breaker
    safe = {v.chunk_id for v in safety.run.run_chunks(ChunkSafetyIn(chunks), offline_ingestion=True).results if v.safe}  # no verdict = unsafe
    rejected = len(chunks) - len(safe & {c.chunk_id for c in chunks})
    if rejected:
        log.warning("library: %s rejected by safety (%d of %d passages)", filename, rejected, len(chunks))
        raise LibraryError(422, f"Documento rifiutato dal controllo di sicurezza: {rejected} passaggi su {len(chunks)} non lo hanno superato.")
    rag.add_chunks(chunks, "attachments", kb)
    return _summary(doc_id, chunks), True


def delete_document(doc_id: str, owner: str, kb: Optional[KnowledgeBase] = None) -> None:
    kb = kb or rag.default_kb()
    if not owner or not any(c.doc_id == doc_id and c.metadata.get("owner") == owner for c in kb.attachments.chunks):
        raise LibraryError(404, "Documento non trovato.")  # another owner's document is indistinguishable from a missing one
    rag.delete_document(doc_id, "attachments", kb)
