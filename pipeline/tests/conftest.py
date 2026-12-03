import pytest


@pytest.fixture
def knowledge_base(tmp_path, monkeypatch):
    """Fake embedder, temporary store, two seeded policy chunks."""
    from contracts.rag import Chunk
    import rag
    monkeypatch.setenv("RAG_EMBEDDER", "fake")
    monkeypatch.setenv("RAG_STORE_DIR", str(tmp_path))
    kb = rag.default_kb()
    chunks = [Chunk("pol_p001_c01", "pol", 1, "Recesso", "il recesso va comunicato entro trenta giorni"),
              Chunk("pol_p002_c01", "pol", 2, "Esclusioni", "sono escluse le malattie preesistenti")]
    kb.base.add(chunks, kb.embedder.embed_passages([c.text for c in chunks]))
    return kb
