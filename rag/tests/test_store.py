import numpy as np
import pytest

from contracts.rag import Chunk
from rag.store.numpy_store import NumpyStore, StoreMismatch

META = {"name": "t", "revision": "r", "dim": 3, "schema": 1}


def ch(i, doc="d1", **md):
    return Chunk(f"{doc}_p001_c{i:02d}", doc, 1, "S", f"text {i}", md)


def unit(*v):
    v = np.array(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def test_search_ranks_by_cosine_and_breaks_ties_by_order(tmp_path):
    s = NumpyStore(tmp_path, META)
    s.add([ch(0), ch(1), ch(2)], np.stack([unit(1, 0, 0), unit(1, 1, 0), unit(1, 0, 0)]))
    got = s.search(unit(1, 0, 0), 3)
    assert [c.chunk_id for c, _ in got] == ["d1_p001_c00", "d1_p001_c02", "d1_p001_c01"]
    assert got[0][1] == pytest.approx(1.0)


def test_where_filter_and_k(tmp_path):
    s = NumpyStore(tmp_path, META)
    s.add([ch(0, owner="a"), ch(1, owner="b")], np.stack([unit(1, 0, 0), unit(1, 0, 0)]))
    got = s.search(unit(1, 0, 0), 5, where=lambda c: c.metadata.get("owner") == "b")
    assert [c.chunk_id for c, _ in got] == ["d1_p001_c01"]
    assert len(s.search(unit(1, 0, 0), 1)) == 1
    assert s.search(unit(1, 0, 0), 5, where=lambda c: False) == []


def test_reload_roundtrip_and_replace_same_id(tmp_path):
    s = NumpyStore(tmp_path, META)
    s.add([ch(0), ch(1)], np.stack([unit(1, 0, 0), unit(0, 1, 0)]))
    s.add([ch(1)], np.stack([unit(0, 0, 1)]))  # replaces c01
    r = NumpyStore(tmp_path, META)
    assert len(r.chunks) == 2
    assert r.search(unit(0, 0, 1), 1)[0][0].chunk_id == "d1_p001_c01"
    assert r.chunks[0].metadata == {}


def test_delete_by_doc(tmp_path):
    s = NumpyStore(tmp_path, META)
    s.add([ch(0, "a"), ch(1, "b")], np.stack([unit(1, 0, 0), unit(0, 1, 0)]))
    assert s.delete("a") == 1 and s.delete("a") == 0
    assert NumpyStore(tmp_path, META).doc_ids() == {"b"}


def test_empty_store_searches_empty(tmp_path):
    assert NumpyStore(tmp_path, META).search(unit(1, 0, 0), 5) == []


def test_model_mismatch_is_refused(tmp_path):
    NumpyStore(tmp_path, META).add([ch(0)], np.stack([unit(1, 0, 0)]))
    with pytest.raises(StoreMismatch):
        NumpyStore(tmp_path, {**META, "revision": "other"})
