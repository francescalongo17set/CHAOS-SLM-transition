"""Parity with the data build: the ported parser + PolicyChunker must reproduce data-generation's chunks.jsonl."""
import json
from pathlib import Path

import pytest

from rag.chunking.policy import PolicyChunker
from rag.parsing.pdf import PdfParser

DATA = Path(__file__).resolve().parents[2] / "data-generation" / "data"
PDFS = {
    "zurich_salute": "ZURICH-Zurich_Salute-SET_INFORMATIVO-ad05f1.pdf",
    "generali_immagina_adesso": "Generali-Immagina_Adesso-SET_INFORMATIVO-29a54c.pdf",
    "zurich_impresa": "ZURICH-Zurich_Impresa-SET_INFORMATIVO-8435ac.pdf",
}

pytestmark = [pytest.mark.slow, pytest.mark.skipif(not all((DATA / "raw" / f).exists() for f in PDFS.values()), reason="source PDFs not present")]


@pytest.mark.parametrize("doc_id", PDFS)
def test_policy_chunks_match_data_build(doc_id):
    doc = PdfParser().parse((DATA / "raw" / PDFS[doc_id]).read_bytes(), doc_id)
    got = PolicyChunker().chunk(doc)
    want = [json.loads(l) for l in (DATA / "chunks" / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    want = [w for w in want if w["doc_id"] == doc_id]
    assert [c.chunk_id for c in got] == [w["chunk_id"] for w in want]
    for c, w in zip(got, want):
        assert c.text == w["text"], c.chunk_id
        assert c.section_path == w["section_path"] and c.page == w["page"], c.chunk_id
        assert c.metadata == {k: v for k, v in w.items() if k not in ("chunk_id", "doc_id", "page", "section_path", "text")}, c.chunk_id
