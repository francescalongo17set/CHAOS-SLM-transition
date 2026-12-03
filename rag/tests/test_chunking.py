from contracts.rag import Block, Page, ParsedDocument
from rag.chunking.generic import GenericChunker


def line(t, size=10.0, bold=False):
    return {"t": t, "size": size, "bold": bold}


def doc(pages, doc_id="d"):
    return ParsedDocument(doc_id, [Page(i + 1, [Block(k, ls) for k, ls in blocks]) for i, blocks in enumerate(pages)])


def para(i):
    return "Questa è la frase numero %d del paragrafo di prova. " % i * 6


def test_chunks_are_bounded_ordered_and_ids_deterministic():
    body = [("text", [line(para(i))]) for i in range(12)]
    d = doc([[("text", [line("Condizioni generali", 16.0, True)])] + body])
    a = GenericChunker().chunk(d)
    assert len(a) > 1
    assert [c.chunk_id for c in a] == [f"d_p001_c{i:02d}" for i in range(1, len(a) + 1)]
    assert all(len(c.text) <= 2400 for c in a)
    assert a == GenericChunker().chunk(d)
    assert a[0].section_path == "Condizioni generali" and a[0].text.startswith("Condizioni generali")


def test_heading_path_follows_headings_and_overlap_is_added():
    d = doc([[("text", [line("Alfa", 16.0, True)]), ("text", [line(para(1))]), ("text", [line(para(2))]),
              ("text", [line("Beta", 16.0, True)]), ("text", [line(para(3))])]])
    cs = GenericChunker().chunk(d)
    assert any(c.section_path.endswith("Beta") for c in cs)
    assert any(c.metadata["overlap_chars"] > 0 for c in cs[1:])


def test_tables_are_kept_whole_and_flagged():
    rows = [line("Garanzia | Massimale"), line("Ricovero | 1000"), line("Visite | 200")]
    cs = GenericChunker().chunk(doc([[("table", rows)]]))
    assert len(cs) == 1 and cs[0].metadata["is_table"] and "Ricovero | 1000" in cs[0].text


def test_extra_metadata_merged_and_empty_document():
    cs = GenericChunker().chunk(doc([[("text", [line("Ciao a tutti.")])]]), {"owner": "s1"})
    assert cs[0].metadata["owner"] == "s1"
    assert GenericChunker().chunk(doc([[]])) == []
