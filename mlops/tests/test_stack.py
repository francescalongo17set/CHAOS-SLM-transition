"""mlops/stack.py: what `make stack` reports for each choice of backend."""
import pytest

from mlops import stack

HOSTED = {"ORCH_BACKEND": "modal", "RAG_EMBEDDER": "modal", "LIGHTWEIGHT_BACKEND": "modal",
          "ORCH_URL": "u", "ORCH_API_KEY": "k", "EMBED_URL": "u", "EMBED_API_KEY": "k", "LIGHTWEIGHT_URL": "u", "LIGHTWEIGHT_API_KEY": "k"}


@pytest.fixture(autouse=True)
def clean_safety_env(monkeypatch):
    for var in ("SAFETY_SCORER", "SAFETY_DEVICE", "SAFETY_TIMEOUT_MS", "SAFETY_CONFIG_PATH"):
        monkeypatch.delenv(var, raising=False)


def by_block(env):
    return {r.block: r for r in stack.rows(env)}


def test_hosted_choices_are_real_and_complete():
    rows = by_block(HOSTED)
    assert [rows[b].backend for b in ("router", "embedder", "answer writer")] == ["modal"] * 3
    assert all(r.real and not r.missing for b, r in rows.items() if b in ("router", "embedder", "answer writer"))


def test_hosted_backend_without_credentials_blocks_the_start():
    rows = by_block({**HOSTED, "ORCH_API_KEY": "", "LIGHTWEIGHT_URL": ""})
    assert rows["router"].missing == ["ORCH_API_KEY not set"]
    assert rows["answer writer"].missing == ["LIGHTWEIGHT_URL not set"]
    assert not rows["embedder"].missing


def test_stubs_need_nothing():
    rows = by_block({"ORCH_BACKEND": "stub", "RAG_EMBEDDER": "fake", "LIGHTWEIGHT_BACKEND": "stub"})
    assert [(r.real, r.missing) for r in (rows["router"], rows["embedder"], rows["answer writer"])] == [(False, [])] * 3


def test_local_router_needs_its_weights(tmp_path):
    assert by_block({"ORCH_MODEL_DIR": str(tmp_path)})["router"].missing
    (tmp_path / "model.safetensors").write_bytes(b"")
    assert not by_block({"ORCH_MODEL_DIR": str(tmp_path)})["router"].missing


def test_safety_follows_the_scorer_switch(monkeypatch):
    assert not by_block({})["safety"].real  # the committed default is the stub
    monkeypatch.setenv("SAFETY_SCORER", "horizon_small")
    monkeypatch.setenv("SAFETY_TIMEOUT_MS", "2000")
    row = by_block({})["safety"]
    assert (row.backend, row.real) == ("horizon_small", True) and "timeout 2000 ms" in row.note


def test_invalid_safety_choice_is_reported(monkeypatch):
    monkeypatch.setenv("SAFETY_SCORER", "nope")
    assert by_block({})["safety"].missing


def test_components_without_an_implementation_are_always_stubs():
    rows = by_block({})
    assert all(not rows[b].real for b in ("quick reply", "agentic", "verification"))
