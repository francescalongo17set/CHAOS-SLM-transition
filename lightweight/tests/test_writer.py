import json

import pytest

import lightweight.src.run as w
from contracts.rag import Hit, Retrieval

KB = [Hit("zurich_salute_p012_c03", "zurich_salute", 0.9, 12, "A > B", "Preavviso di 2 giorni."),
      Hit("zurich_salute_p013_c01", "zurich_salute", 0.8, 13, "A > C", "Altro testo.")]
R = Retrieval(kb_hits=KB)


def fake(monkeypatch, raw):
    seen = []
    monkeypatch.setattr(w, "_complete", lambda text: seen.append(text) or raw)
    return seen


def test_cited_chunks_become_sources(monkeypatch):
    seen = fake(monkeypatch, json.dumps({"risposta": "2 giorni", "fonte": "x", "chunk_ids": ["zurich_salute_p012_c03"]}))
    out = w.write("Quanto preavviso?", R)
    assert out.answer.text == "2 giorni" and not out.abstained
    assert [s.id for s in out.answer.sources] == ["kb:zurich_salute_p012_c03"]
    assert "CHUNK ID: zurich_salute_p012_c03" in seen[0] and "DOMANDA:\nQuanto preavviso?" in seen[0]


def test_no_valid_citation_keeps_all_passages(monkeypatch):
    fake(monkeypatch, json.dumps({"risposta": "ok", "fonte": None, "chunk_ids": ["unknown"]}))
    assert len(w.write("q", R).answer.sources) == 2


def test_abstention(monkeypatch):
    fake(monkeypatch, json.dumps({"risposta": "Non indicato nei documenti.", "fonte": None, "chunk_ids": []}))
    out = w.write("q", R)
    assert out.abstained and out.answer.sources == []


@pytest.mark.parametrize("raw", ["not json", "[1]", '{"fonte": null}', '{"risposta": 3}'])
def test_unusable_output_raises(monkeypatch, raw):
    fake(monkeypatch, raw)
    with pytest.raises(ValueError):
        w.write("q", R)


def test_modal_is_the_default_and_needs_a_key(monkeypatch):
    monkeypatch.delenv("LIGHTWEIGHT_BACKEND")  # conftest.py sets stub for the whole suite
    monkeypatch.delenv("LIGHTWEIGHT_API_KEY", raising=False)
    monkeypatch.setattr(w, "gather", lambda *a, **k: (R, []))
    from contracts.common import ContextWindow
    from contracts.lightweight import LightweightIn
    with pytest.raises(RuntimeError, match="LIGHTWEIGHT_API_KEY"):
        w.run(LightweightIn("q", ContextWindow()))


def test_sources_carry_title_page_section(monkeypatch):
    fake(monkeypatch, json.dumps({"risposta": "2 giorni", "fonte": "x", "chunk_ids": ["zurich_salute_p012_c03"]}))
    s = w.write("q", R).answer.sources[0]
    assert (s.title, s.page, s.section) == ("Zurich Salute", 12, "A > B")


def test_attachment_source_has_no_title():
    s = w._source("att:", Hit("abc_p002_c01", "abc123", 1.0, 2, "", "t"))
    assert (s.title, s.page, s.section) == ("", 2, "")
