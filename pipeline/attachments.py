"""Attached documents: parse -> chunk -> safety check -> embed -> knowledge base. Failures become notes, never errors."""
import logging

import rag
from contracts.common import ContextWindow
from contracts.safety import ChunkSafetyIn
from rag.parsing.base import UnsupportedDocument
import safety.run

log = logging.getLogger("pipeline")


def ingest_attachments(context: ContextWindow) -> list[str]:
    """Returns one note per attachment that could not be fully ingested."""
    notes = []
    for a in context.attachments:
        try:
            note = _ingest(a, context.session_id)
        except UnsupportedDocument as e:
            note = f"{a.filename}: {e}"
        except Exception:  # an attachment must never block the question
            log.exception("attachment %s failed", a.filename)
            note = f"{a.filename}: the document could not be processed"
        if note:
            notes.append(note)
    return notes


def _ingest(a, owner: str) -> str:
    if not owner:
        return f"{a.filename}: attachment ignored (no session)"
    kb = rag.default_kb()
    doc_id = rag.attachment_doc_id(a.data, owner)
    if doc_id in kb.attachments.doc_ids():
        return ""  # already attached by this session
    chunks = rag.chunk(rag.parse(a.data, doc_id), "generic", {"owner": owner, "filename": a.filename})
    if not chunks:
        return f"{a.filename}: no text found in the document"
    safe_ids = {v.chunk_id for v in safety.run.run_chunks(ChunkSafetyIn(chunks)).results if v.safe}  # no verdict = unsafe
    kept = [c for c in chunks if c.chunk_id in safe_ids]
    rag.add_chunks(kept, "attachments", kb)
    if not kept:
        return f"{a.filename}: rejected by the safety check"
    if len(kept) < len(chunks):
        return f"{a.filename}: partly ingested, {len(chunks) - len(kept)} of {len(chunks)} passages rejected by the safety check"
    return ""
