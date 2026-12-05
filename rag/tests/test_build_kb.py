import pytest

from rag import build_kb
from rag.kb import KnowledgeBase


def test_zurich_impresa_is_never_seeded():
    assert "zurich_impresa" not in build_kb.SEEDED and set(build_kb.SEEDED) == {"zurich_salute", "generali_immagina_adesso"}


@pytest.mark.slow
@pytest.mark.skipif(not all((build_kb.DEFAULT_RAW / f).exists() for f in build_kb.SEEDED.values()), reason="source PDFs not present")
def test_build_seeds_both_policies(tmp_path):
    from rag.embedding.fake import FakeEmbedder
    kb = KnowledgeBase(tmp_path, FakeEmbedder())
    counts = build_kb.build(kb=kb)
    assert counts == {"zurich_salute": 164, "generali_immagina_adesso": 319}
    reloaded = KnowledgeBase(tmp_path, FakeEmbedder())
    assert reloaded.base.doc_ids() == set(build_kb.SEEDED) and len(reloaded.base.chunks) == 483


def test_verify_raw_rejects_missing_and_wrong_files(tmp_path):
    with pytest.raises(SystemExit, match="missing"):
        build_kb.verify_raw(tmp_path)
    for f in build_kb.SEEDED.values():
        (tmp_path / f).write_bytes(b"not the pinned edition")
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        build_kb.verify_raw(tmp_path)


@pytest.mark.skipif(not all((build_kb.DEFAULT_RAW / f).exists() for f in build_kb.SEEDED.values()), reason="source PDFs not present")
def test_verify_raw_accepts_the_tracked_pdfs():
    build_kb.verify_raw()
