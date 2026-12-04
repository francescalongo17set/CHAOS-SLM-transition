"""Lightweight: RAG + answer writer. Retrieval is real (stage 1, plus the stage-2 loop); the writer is a STUB."""
from contracts.common import Answer, Source
from contracts.lightweight import LightweightIn, LightweightOut
from contracts.rag import Decision, Retrieval, Scope
from rag import gather


def decide(question: str, retrieval: Retrieval) -> Decision:
    """STUB. The answer-writer SLM will read the hits and either answer or write a follow-up query (need_more=True)."""
    return Decision(need_more=False)


def run(x: LightweightIn) -> LightweightOut:
    retrieval, _trace = gather(x.question, decide, Scope(owner=x.context.user_id, policy=x.context.selected_policy))
    sources = [Source("att:" + h.chunk_id, h.text) for h in retrieval.attachment_hits] \
        + [Source("kb:" + h.chunk_id, h.text) for h in retrieval.kb_hits]
    return LightweightOut(Answer(f"[lightweight stub] answer writer not implemented yet ({len(sources)} passages retrieved)", sources))
