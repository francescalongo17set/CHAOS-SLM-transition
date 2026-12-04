import dataclasses

import pytest

import rag
from contracts.rag import Chunk, Decision, Scope
from rag.kb import KnowledgeBaseMissing, KnowledgeBase
from rag.retrieval import gather, retrieve


def attach(kb, owner, doc_id, text):
    c = Chunk(f"{doc_id}_p001_c01", doc_id, 1, "Sez", text, {"owner": owner})
    kb.attachments.add([c], kb.embedder.embed_passages([text]))


def test_two_rounds_attachments_then_kb(kb):
    attach(kb, "s1", "att_a", "il massimale della polizza aziendale è di mille euro")
    r = retrieve("massimale polizza", Scope("s1"), kb)
    assert [h.doc_id for h in r.attachment_hits] == ["att_a"]
    assert {h.doc_id for h in r.kb_hits} == {"pol"} and len(r.kb_hits) == 2
    assert all(h.step == 0 for h in r.attachment_hits + r.kb_hits)


def test_attachments_are_owner_scoped(kb):
    attach(kb, "s1", "att_a", "documento riservato del primo broker")
    assert retrieve("documento riservato", Scope("s2"), kb).attachment_hits == []
    assert retrieve("documento riservato", Scope(""), kb).attachment_hits == []
    assert retrieve("documento riservato", Scope("s1"), kb).attachment_hits != []


def test_no_attachments_runs_kb_only(kb):
    r = retrieve("recesso", Scope("s1"), kb)
    assert r.attachment_hits == [] and r.kb_hits[0].chunk_id == "pol_p001_c01"


def test_missing_base_raises_clear_error(tmp_path):
    from rag.embedding.fake import FakeEmbedder
    with pytest.raises(KnowledgeBaseMissing, match="rag.build_kb"):
        retrieve("x", kb=KnowledgeBase(tmp_path, FakeEmbedder()))


def never(q, r):
    return Decision(False)


def test_gather_without_more_is_stage_one_only(kb):
    r, trace = gather("recesso", never, Scope(), kb)
    assert [t[0] for t in trace] == [0] and r == retrieve("recesso", Scope(), kb)


def test_gather_runs_extra_query_and_dedupes(kb):
    attach(kb, "s1", "att_a", "malattie preesistenti dichiarate dal contraente")
    asked = []

    def decide(q, r):
        asked.append(q)
        return Decision(True, "malattie preesistenti")

    r, trace = gather("recesso", decide, Scope("s1"), kb, max_extra=2, k=1)
    ids = [h.chunk_id for h in r.attachment_hits + r.kb_hits]
    assert len(ids) == len(set(ids))
    assert any(h.step == 1 for h in r.attachment_hits + r.kb_hits)
    assert [t[0] for t in trace][:2] == [0, 1]
    assert len(trace) <= 3


def test_gather_stops_on_repeated_query(kb):
    r, trace = gather("recesso", lambda q, r: Decision(True, "  RECESSO "), Scope(), kb)
    assert len(trace) == 1


def test_gather_stops_when_nothing_new(kb):
    calls = []

    def decide(q, r):
        calls.append(1)
        return Decision(True, f"recesso variante {len(calls)}")  # same two base chunks again

    r, trace = gather("recesso", decide, Scope(), kb, max_extra=2)
    assert len(trace) == 2 and trace[1][2] == 0 and len(calls) == 1


def test_gather_respects_max_extra(kb):
    attach(kb, "s1", "att_a", "alfa")
    attach(kb, "s1", "att_b", "beta")
    attach(kb, "s1", "att_c", "gamma")
    seq = iter(["alfa", "beta", "gamma"])
    r, trace = gather("recesso", lambda q, r: Decision(True, next(seq)), Scope("s1"), kb, max_extra=2, k=1)
    assert len(trace) == 3  # question + 2 extra, never a 4th


def test_need_more_without_query_stops(kb):
    assert len(gather("recesso", lambda q, r: Decision(True, None), Scope(), kb)[1]) == 1


def test_ingest_roundtrip_owner_and_noop(kb, pdf_bytes):
    data = pdf_bytes([[("Titolo", 18), ("Il periodo di carenza è di novanta giorni.", 10)]])
    res = rag.ingest(data, "s1", kb)
    assert res.n_chunks >= 1 and res.doc_id == rag.attachment_doc_id(data, "s1")
    assert rag.ingest(data, "s1", kb).note == "already attached"
    other = rag.ingest(data, "s2", kb)
    assert other.doc_id != res.doc_id
    assert retrieve("carenza giorni", Scope("s1"), kb).attachment_hits[0].doc_id == res.doc_id
    assert retrieve("carenza giorni", Scope("s2"), kb).attachment_hits[0].doc_id == other.doc_id
    assert rag.delete_document(res.doc_id, kb=kb) == res.n_chunks
    assert retrieve("carenza giorni", Scope("s1"), kb).attachment_hits == []


def test_ingest_reports_empty_document(kb, pdf_bytes):
    assert "no text" in rag.ingest(pdf_bytes([[]]), "s1", kb).note


def test_policy_scope_limits_the_seeded_search(kb):
    other = [Chunk("alt_p001_c01", "alt", 1, "Recesso", "il recesso va comunicato entro trenta giorni con raccomandata")]
    kb.base.add(other, kb.embedder.embed_passages([c.text for c in other]))
    assert {h.doc_id for h in retrieve("recesso", Scope(), kb).kb_hits} == {"pol", "alt"}  # no policy: all of them
    assert {h.doc_id for h in retrieve("recesso", Scope(policy="alt"), kb).kb_hits} == {"alt"}
    assert retrieve("recesso", Scope(policy="missing"), kb).kb_hits == []
