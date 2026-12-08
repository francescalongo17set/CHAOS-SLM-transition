import pytest
from fastapi.testclient import TestClient

import api.app as app_module
import pipeline.run as p
from contracts.orchestrator import OrchestratorOut
from contracts.safety import SafetyOut

ROUTES = ["quick", "out_of_scope", "lightweight", "agentic", "safety"]  # the UI's validateAnswer (server/api.mjs)
STATES = ["answered", "clarification", "review", "refused", "unanswered"]
VERIFICATION = ["unavailable", "pending", "passed", "failed", "not_applicable"]
BODY = {"policyId": "pol", "edition": "x", "conversationId": "c1", "requestId": "r1", "question": "recesso?", "history": []}


def ui_accepts(a):  # same checks as validateAnswer
    return (a["status"] in STATES and a["route"] in ROUTES and isinstance(a["answer"], str) and a["answer"].strip()
            and a["verification"] in VERIFICATION and all(isinstance(s["documentId"], str) and isinstance(s["sectionId"], str) for s in a["sources"]))


@pytest.fixture
def client():
    app_module._done.clear()
    return TestClient(app_module.app)  # no `with`: the start-up warm-up is not run


def route_to(monkeypatch, route):
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut(route, "test", 0.9))


@pytest.mark.parametrize("route,ui_route,status,verification", [
    ("quick_reply", "quick", "answered", "not_applicable"),
    ("refuse", "out_of_scope", "refused", "not_applicable"),
    ("lightweight", "lightweight", "answered", "unavailable"),
    ("agentic", "agentic", "review", "unavailable"),
])
def test_every_route_is_a_valid_ui_answer(client, knowledge_base, monkeypatch, route, ui_route, status, verification):
    route_to(monkeypatch, route)
    r = client.post("/answers", json=BODY)
    assert r.status_code == 200
    a = r.json()
    assert ui_accepts(a)
    assert (a["route"], a["status"], a["verification"]) == (ui_route, status, verification)


def test_safety_block(client, monkeypatch):
    monkeypatch.setattr(p.safety.run, "run", lambda x: SafetyOut(False, "SECURITY_BLOCK", user_message="Richiesta non consentita."))
    a = client.post("/answers", json=BODY).json()
    assert ui_accepts(a) and (a["route"], a["status"], a["answer"]) == ("safety", "refused", "Richiesta non consentita.")


def test_lightweight_sources_open_the_cited_clause(client, knowledge_base, monkeypatch):
    route_to(monkeypatch, "lightweight")
    a = client.post("/answers", json=BODY).json()
    assert any(s["documentId"] == "pol" and s["sectionId"] == "pol_p001_c01" and s["excerpt"] for s in a["sources"])
    clauses = {s["id"] for d in client.get("/policies").json()["policies"] for doc in d["documents"] for s in doc["sections"]}
    assert all(s["sectionId"] in clauses for s in a["sources"])  # every citation resolves in the reader


def test_context_reaches_the_pipeline(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(p, "run_detailed", lambda q, c: seen.update(q=q, c=c) or p.Result(p.Answer("ok"), "quick_reply"))
    body = dict(BODY, history=[{"role": "user", "text": "ciao", "status": "answered", "route": "quick"}])
    client.post("/answers", json=body, headers={"X-User-Id": "u1"})
    c = seen["c"]
    assert (seen["q"], c.selected_policy, c.user_id) == ("recesso?", "pol", "u1")
    assert [(t.role, t.content) for t in c.history] == [("user", "ciao")]


def test_retry_with_the_same_request_id_runs_once(client, monkeypatch):
    calls = []
    monkeypatch.setattr(p, "run_detailed", lambda q, c: calls.append(q) or p.Result(p.Answer("ok"), "quick_reply"))
    first = client.post("/answers", json=BODY).json()
    assert client.post("/answers", json=BODY).json() == first and len(calls) == 1
    client.post("/answers", json=dict(BODY, requestId="r2"))
    assert len(calls) == 2


@pytest.mark.parametrize("patch", [{"question": ""}, {"question": "x" * 3001}, {"requestId": ""}, {"history": [{"role": "user"}] * 41}])
def test_invalid_requests(client, patch):
    r = client.post("/answers", json={**BODY, **patch})
    assert r.status_code == 400 and r.json() == {"error": "Invalid question or context"}


def test_pipeline_failure_is_a_safe_error(client, monkeypatch):
    def boom(q, c):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(p, "run_detailed", boom)
    r = client.post("/answers", json=BODY)
    assert r.status_code == 500 and "secret" not in r.text and r.json()["error"]


def test_policies_come_from_the_knowledge_base(client, knowledge_base):
    pol = client.get("/policies").json()["policies"]
    assert [x["id"] for x in pol] == ["pol"]
    assert [s["id"] for s in pol[0]["documents"][0]["sections"]] == ["pol_p001_c01", "pol_p002_c01"]


def test_source_defaults_and_ui_mapping():
    from api.mapping import to_ui_source
    from contracts.common import Source
    old = Source("kb:zurich_salute_p012_c03", "t")
    assert (old.title, old.page, old.section) == ("", None, "")
    assert set(to_ui_source(old)) == {"documentId", "sectionId", "chunkId", "excerpt"}  # id-only sources unchanged
    rich = to_ui_source(Source("kb:zurich_salute_p012_c03", "t", "Zurich Salute", 12, "A > B"))
    assert (rich["title"], rich["page"], rich["section"]) == ("Zurich Salute", 12, "A > B")
    assert rich["documentId"] == "zurich_salute"
    assert ui_accepts({"status": "answered", "route": "lightweight", "answer": "x", "verification": "passed", "sources": [rich]})


def test_api_key_required_when_set(client, monkeypatch):
    monkeypatch.setattr(app_module, "list_policies", lambda: [])
    assert client.get("/policies").status_code == 200  # no key configured: open, as in local dev
    monkeypatch.setenv("NAVISIO_API_KEY", "s3cret")
    assert client.get("/policies").status_code == 401
    assert client.get("/policies", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/policies", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.post("/answers", json=BODY).status_code == 401


def test_trace_records_executed_route(client, knowledge_base, monkeypatch):
    monkeypatch.setattr(p.orch.run.conf, "TAU", 0)
    events = client.post("/answers", json={**BODY, "attachmentIds":["pdf-id"]}).json()["trace"]
    assert events[0]["attachmentCount"] == 1
    assert events[2]["headProbabilities"]["scope_check"]["in_scope"] > 0.9
    assert events[3]["rule"].startswith("R6") and events[3]["threshold"] is None
    assert [e["stage"] for e in events] == [
        "Request context", "Safety gate", "Router", "Dispatcher",
        "Knowledge base retrieval", "Answer writer", "Verification", "Response prepared",
    ]
    assert all(e["durationMs"] >= 0 for e in events)
    assert events[-2]["state"] == "Stub"


def test_failed_stage_returns_partial_trace(client, monkeypatch):
    def fail(_):
        raise RuntimeError("internal information")
    monkeypatch.setattr(p.safety.run, "run", fail)
    response = client.post("/answers", json=BODY)
    assert response.status_code == 500
    assert "internal information" not in response.text
    events = response.json()["trace"]
    assert [e["stage"] for e in events] == ["Request context", "Safety gate"]
    assert events[-1]["state"] == "Failed"
