"""Shared RAG module: parse, chunk, embed, store, retrieve. Imports no system (see CONTRIBUTING rule 3).

Steps (rag.ingest): parse, chunk, embed_chunks, add_chunks, delete_document, attachment_doc_id, ingest.
Retrieval (rag.retrieval): retrieve (two rounds, any query), gather (stage-2 loop with an injected decide).
Types are in contracts/rag.py."""
from rag.ingest import add_chunks, attachment_doc_id, chunk, delete_document, embed_chunks, ingest, parse
from rag.kb import KnowledgeBase, KnowledgeBaseMissing, default_kb
from rag.retrieval import gather, retrieve

__all__ = ["add_chunks", "attachment_doc_id", "chunk", "delete_document", "embed_chunks", "ingest", "parse",
           "KnowledgeBase", "KnowledgeBaseMissing", "default_kb", "gather", "retrieve"]
