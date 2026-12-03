import pytest


def make_pdf(pages: list[list[tuple[str, float]]]) -> bytes:
    """A tiny PDF: each page is a list of (text, font size) lines."""
    fitz = pytest.importorskip("pymupdf")
    d = fitz.open()
    for lines in pages:
        p = d.new_page()
        y = 80
        for text, size in lines:
            p.insert_text((60, y), text, fontsize=size)
            y += size * 2
    return d.tobytes()


@pytest.fixture
def pdf_bytes():
    return make_pdf


@pytest.fixture
def kb(tmp_path):
    """A knowledge base with the fake embedder and two seeded policy chunks."""
    from contracts.rag import Chunk
    from rag.embedding.fake import FakeEmbedder
    from rag.kb import KnowledgeBase
    k = KnowledgeBase(tmp_path, FakeEmbedder())
    seeded = [Chunk("pol_p001_c01", "pol", 1, "Recesso", "il recesso va comunicato entro trenta giorni"),
              Chunk("pol_p002_c01", "pol", 2, "Esclusioni", "sono escluse le malattie preesistenti non dichiarate")]
    k.base.add(seeded, k.embedder.embed_passages([c.text for c in seeded]))
    return k
