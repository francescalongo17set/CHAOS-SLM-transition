"""Retrieval. retrieve() runs two rounds for any query string; gather() is the stage-2 loop around it."""
import dataclasses
import logging
from typing import Callable, Optional

from contracts.rag import Decision, Hit, Retrieval, Scope
from rag import config
from rag.kb import KnowledgeBase, default_kb

log = logging.getLogger("rag")

TITLES = {"zurich_salute": "Zurich Salute", "generali_immagina_adesso": "Generali Immagina Adesso"}


def doc_title(doc_id: str) -> str:
    """Readable title of a knowledge-base document: the known title, else the id with spaces."""
    return TITLES.get(doc_id, doc_id.replace("_", " ").title())


def _hits(results) -> list[Hit]:
    return [Hit(c.chunk_id, c.doc_id, round(s, 4), c.page, c.section_path, c.text) for c, s in results]


def retrieve(query: str, scope: Scope = Scope(), kb: Optional[KnowledgeBase] = None, k: int = config.K) -> Retrieval:
    """Round 1: the private library of scope.owner. Round 2: the seeded knowledge base, limited to scope.policy when set.
    Both always run; no thresholds."""
    kb = kb or default_kb()
    kb.require_base()
    q = kb.embedder.embed_query(query)
    own = (lambda c: c.metadata.get("owner") == scope.owner) if scope.owner else (lambda c: False)
    in_policy = (lambda c: c.doc_id == scope.policy) if scope.policy else None
    return Retrieval(_hits(kb.attachments.search(q, k, where=own)), _hits(kb.base.search(q, k, where=in_policy)))


def gather(question: str, decide: Callable[[str, Retrieval], Decision], scope: Scope = Scope(),
           kb: Optional[KnowledgeBase] = None, max_extra: int = 2, k: int = config.K) -> tuple[Retrieval, list[tuple[int, str, int]]]:
    """Stage 1 on the question, then up to max_extra extra queries chosen by decide(question, hits_so_far).

    Stops when decide says no more, repeats an earlier query, or a query finds nothing new. Hits are deduplicated
    by chunk_id, first seen first, and carry the step that found them. Returns (retrieval, trace); the trace is
    a list of (step, query, n_new_hits) and is also logged."""
    first = retrieve(question, scope, kb, k)
    att, base = list(first.attachment_hits), list(first.kb_hits)
    seen = {h.chunk_id for h in att + base}
    queries = {question.strip().lower()}
    trace = [(0, question, len(seen))]
    for step in range(1, max_extra + 1):
        d = decide(question, Retrieval(att, base))
        if not d.need_more or not d.query or d.query.strip().lower() in queries:
            break
        queries.add(d.query.strip().lower())
        r = retrieve(d.query, scope, kb, k)
        new_att = [dataclasses.replace(h, step=step) for h in r.attachment_hits if h.chunk_id not in seen]
        new_kb = [dataclasses.replace(h, step=step) for h in r.kb_hits if h.chunk_id not in seen and h.chunk_id not in {x.chunk_id for x in new_att}]
        seen.update(h.chunk_id for h in new_att + new_kb)
        trace.append((step, d.query, len(new_att) + len(new_kb)))
        if not new_att and not new_kb:
            break
        att += new_att
        base += new_kb
    for t in trace:
        log.info("rag step=%d new_hits=%d query=%r", t[0], t[2], t[1])
    return Retrieval(att, base), trace
