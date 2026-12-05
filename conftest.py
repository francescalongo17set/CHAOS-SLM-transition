import pytest


@pytest.fixture(autouse=True)
def stub_router(monkeypatch):
    """Tests never load the real router (needs laya, torch and the 650 MB checkpoint)."""
    monkeypatch.setenv("ORCH_BACKEND", "stub")


@pytest.fixture(autouse=True)
def stub_writer(request, monkeypatch):
    """Tests do not call the Modal answer writer (no key, no network, no cost), except those marked `live`."""
    if "live" not in request.keywords:
        monkeypatch.setenv("LIGHTWEIGHT_BACKEND", "stub")


@pytest.fixture(autouse=True)
def fake_embedder(request, monkeypatch):
    """Tests never call the hosted embedder (the default) or load bge-m3; the `slow` ones build the real one themselves."""
    if "slow" not in request.keywords:
        monkeypatch.setenv("RAG_EMBEDDER", "fake")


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
