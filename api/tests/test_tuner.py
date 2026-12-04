import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import tuner


def make_client():
    app = FastAPI(telemetry={"tracing": False, "metrics": False, "logs": False})  # same as api/app.py: see the note there
    app.include_router(tuner.make_router(threading.Lock()))
    return TestClient(app)


def test_calibration_set_loads_with_history_and_gold_labels():
    items = {i["id"]: i for i in tuner.load_calibration()}
    assert len(items) == 300
    assert items["cal-300"]["expected"] == "quick_reply" and items["cal-300"]["gold"]["complexity_estimation"] is None
    withhist = [i for i in items.values() if i["history"]]
    assert len(withhist) == 20 and [h["role"] for h in withhist[0]["history"]] == ["user", "assistant"]


def test_predict_returns_heads_and_base_route(monkeypatch):
    monkeypatch.setenv("ORCH_BACKEND", "stub")
    c = make_client()
    p = c.post("/tuner/predict/cal-001").json()
    assert p["base_route"] == "lightweight" and p["base_rule"].startswith("R6")
    assert set(p["heads"]) == set(p["calibrated"]) == set(p["labels"])
    assert 0 < p["confidence"] < 1
    assert c.post("/tuner/predict/nope").status_code == 404
    assert "cal-001" in c.get("/tuner/items").json()["predictions"]  # cached for the page
    assert c.get("/tuner").status_code == 200


def test_tau_can_be_changed_live_and_the_dispatcher_follows(monkeypatch):
    from contracts.common import ContextWindow
    from contracts.orchestrator import OrchestratorIn
    from orch import confidence as conf
    import orch.run

    monkeypatch.setenv("ORCH_BACKEND", "stub")
    monkeypatch.setattr(conf, "TAU", conf.TAU)  # restored after the test
    c = make_client()
    ask = lambda: orch.run.run(OrchestratorIn("q", ContextWindow()))  # stub: D = 0.933
    assert c.post("/tuner/tau", json={"tau": 0.5}).json()["tau"] == 0.5
    assert c.get("/tuner/tau").json()["tau"] == 0.5 and ask().route == "lightweight"
    c.post("/tuner/tau", json={"tau": 0.99})
    assert ask().route == "agentic" and ask().reason == "low_confidence"
    c.post("/tuner/tau", json={"tau": 0})
    assert ask().route == "lightweight"  # 0 = override off
    assert c.post("/tuner/tau", json={"tau": 1.5}).status_code == 422


def test_initial_tau_from_env(monkeypatch):
    from orch import confidence as conf

    monkeypatch.setenv("NAVISIO_TAU", "0.55")
    assert conf._initial_tau() == 0.55
    monkeypatch.setenv("NAVISIO_TAU", "abc")
    try:
        conf._initial_tau()
        assert False
    except ValueError:
        pass
    monkeypatch.delenv("NAVISIO_TAU")
    assert conf._initial_tau() == conf.CONFIG["tau_D"]["tau"]
