import pytest

from rag.chunking.generic import GenericChunker
from rag.parsing import base
from rag.parsing.pdf import MAX_PAGES, PdfParser


def test_parses_text_with_font_sizes(pdf_bytes):
    data = pdf_bytes([[("Titolo del documento", 18), ("Il preavviso minimo è di due giorni lavorativi.", 10)], [("Seconda pagina.", 10)]])
    doc = PdfParser().parse(data, "d1")
    assert doc.doc_id == "d1" and [p.page for p in doc.pages] == [1, 2]
    lines = [l for b in doc.pages[0].blocks for l in b.lines]
    assert lines[0]["t"] == "Titolo del documento" and lines[0]["size"] > lines[-1]["size"]
    assert any("preavviso" in l["t"] for l in lines)


def test_parse_then_generic_chunk(pdf_bytes):
    data = pdf_bytes([[("Titolo", 18), ("Il preavviso minimo è di due giorni lavorativi.", 10)]])
    cs = GenericChunker().chunk(PdfParser().parse(data, "d1"))
    assert cs and "preavviso" in cs[0].text and cs[0].chunk_id == "d1_p001_c01"


def test_rejects_non_pdf_and_oversize_and_too_many_pages(pdf_bytes, monkeypatch):
    with pytest.raises(base.UnsupportedDocument, match="only PDF"):
        PdfParser().parse(b"hello", "d")
    monkeypatch.setattr("rag.parsing.pdf.MAX_BYTES", 10)
    with pytest.raises(base.UnsupportedDocument, match="MB"):
        PdfParser().parse(b"%PDF" + b"0" * 20, "d")
    monkeypatch.setattr("rag.parsing.pdf.MAX_BYTES", 20 * 2**20)
    monkeypatch.setattr("rag.parsing.pdf.MAX_PAGES", 1)
    with pytest.raises(base.UnsupportedDocument, match="pages"):
        PdfParser().parse(pdf_bytes([[("a", 10)], [("b", 10)]]), "d")


def test_corrupt_pdf_is_unsupported_not_a_crash():
    with pytest.raises(base.UnsupportedDocument):
        PdfParser().parse(b"%PDF-1.4 not really", "d")
