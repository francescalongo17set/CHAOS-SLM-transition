"""Ask-for-clarification: detector, tool, pipeline loop, API mapping."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.app as app_module
import pipeline.run as p
from clarification.run import FINAL_MESSAGE, MAX_ROUNDS
from clarification.run import run as ask
from contracts.clarification import ClarificationIn
from contracts.common import Answer, ContextWindow, Turn
from contracts.lightweight import LightweightOut
from contracts.orchestrator import OrchestratorOut
from lightweight.src.abstain import ABSENT_ANSWER, is_abstention

ROOT = Path(__file__).resolve().parents[2]
RUN_B = ROOT / "lightweight/fine-tuning/runs/qwen-3.5-4b-lora-b/qwen_lora_b_test.jsonl"
PROMPT = ROOT / "lightweight/fine-tuning/common/prompt.py"
ABSENT = json.dumps({"risposta": ABSENT_ANSWER, "fonte": None, "chunk_ids": []})
Q = "Quanto dura la carenza?"


def test_sentinel_matches_the_training_prompt():
    assert re.search(r'ABSENT_ANSWER = "(.*)"', PROMPT.read_text(encoding="utf-8")).group(1) == ABSENT_ANSWER


@pytest.mark.parametrize("raw,expected", [
    (ABSENT, True),
    (json.dumps({"risposta": "non indicato nei documenti", "fonte": None, "chunk_ids": []}), True),
    (json.dumps({"risposta": "30 giorni", "fonte": "30 giorni", "chunk_ids": ["a_p001_c01"]}), False),
    ("not json", False), ("[]", False), ("", False), (None, False),
    (json.dumps({"fonte": None}), False),
])
def test_is_abstention(raw, expected):
    assert is_abstention(raw) is expected


def test_detector_agrees_with_the_scored_run_b_predictions():
    rows = [json.loads(l) for l in RUN_B.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 493
    for r in rows:
        if r["valid_json"]:
            assert is_abstention(r["generated_answer"]) == r["predicted_absent"], r["qa_id"]
    assert sum(is_abstention(r["generated_answer"]) for r in rows if r["expected_behavior"] != "answer") == 93  # correct abstentions in the README


def test_tool_rounds_and_final():
    first = ask(ClarificationIn(Q, ContextWindow(), 1))
    assert not first.final and first.accepts == ["text", "pdf"] and "PDF" in first.message
    assert not ask(ClarificationIn(Q, ContextWindow(), MAX_ROUNDS)).final
    last = ask(ClarificationIn(Q, ContextWindow(), MAX_ROUNDS + 1))
    assert last.final and last.accepts == [] and last.message == FINAL_MESSAGE


def test_message_names_the_policy_and_library():
    assert "selezionata" in ask(ClarificationIn(Q, ContextWindow(selected_policy="pol"))).message
    assert "libreria" in ask(ClarificationIn(Q, ContextWindow(library="lib"))).message


def hist(*pairs):
    return ContextWindow([Turn(r, t, s) for r, t, s in pairs])


def test_merge_without_clarification_is_identity():
    assert p.merge_clarification("ciao", hist(("user", "a", ""), ("assistant", "b", "answered"))) == ("ciao", 0)


def test_merge_one_and_two_rounds():
    one = hist(("user", Q, ""), ("assistant", "chiedo", "clarification"))
    assert p.merge_clarification("è la polizza X", one) == (f"{Q}\n\nContesto aggiuntivo: è la polizza X", 1)
    two = hist(*one.history and [(t.role, t.content, t.status) for t in one.history], ("user", "è la polizza X", ""), ("assistant", "chiedo ancora", "clarification"))
    assert p.merge_clarification("sezione 4", two) == (f"{Q}\n\nContesto aggiuntivo: è la polizza X sezione 4", 2)


def test_merge_ignores_older_unrelated_turns():
    h = hist(("user", "vecchia", ""), ("assistant", "r", "answered"), ("user", Q, ""), ("assistant", "chiedo", "clarification"))
    assert p.merge_clarification("dettaglio", h)[0].startswith(Q)


@pytest.fixture
def abstaining(monkeypatch):
    seen = []
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut("lightweight", "t", 0.9))
    monkeypatch.setattr(p.lightweight.src.run, "run", lambda x: seen.append(x.question) or LightweightOut(Answer(ABSENT_ANSWER), abstained=True))
    monkeypatch.setattr(p.verification.run, "run", lambda x: pytest.fail("verification must be skipped"))
    return seen


def test_abstention_asks_then_gives_up(abstaining):
    ctx = ContextWindow()
    r1 = p.run_detailed(Q, ctx)
    assert r1.status == "clarification" and r1.route == "lightweight" and r1.passed is None and "PDF" in r1.answer.text
    ctx = hist(("user", Q, ""), ("assistant", r1.answer.text, "clarification"))
    r2 = p.run_detailed("polizza X", ctx)
    assert r2.status == "clarification" and abstaining[-1] == f"{Q}\n\nContesto aggiuntivo: polizza X"  # the writer got the combined question
    ctx = hist(("user", Q, ""), ("assistant", "a", "clarification"), ("user", "polizza X", ""), ("assistant", "b", "clarification"))
    r3 = p.run_detailed("sezione 4", ctx)
    assert r3.status == "unanswered" and r3.answer.text == FINAL_MESSAGE


def test_no_hits_makes_the_stub_abstain(monkeypatch, knowledge_base):
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut("lightweight", "t", 0.9))
    monkeypatch.setattr(p.lightweight.src.run, "gather", lambda *a, **k: (__import__("contracts.rag", fromlist=["Retrieval"]).Retrieval(), None))
    assert p.run_detailed(Q).status == "clarification"


def test_answered_question_is_unaffected(monkeypatch, knowledge_base):
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut("lightweight", "t", 0.9))
    r = p.run_detailed("recesso?")
    assert r.status == "" and r.answer.text.startswith("[lightweight stub]")


def test_api_maps_status_and_forwards_history_status(abstaining):
    app_module._done.clear()
    c = TestClient(app_module.app)
    body = {"conversationId": "c", "requestId": "r1", "question": Q, "history": []}
    a = c.post("/answers", json=body).json()
    assert (a["status"], a["verification"], a["route"]) == ("clarification", "not_applicable", "lightweight") and not a["sources"]
    body2 = {**body, "requestId": "r2", "question": "polizza X", "history": [{"role": "user", "text": Q}, {"role": "assistant", "text": a["answer"], "status": "clarification", "sources": []}]}
    assert c.post("/answers", json=body2).json()["status"] == "clarification" and "Contesto aggiuntivo" in abstaining[-1]
    body3 = {**body, "requestId": "r3", "question": "x", "history": body2["history"] + [{"role": "user", "text": "polizza X"}, {"role": "assistant", "text": "b", "status": "clarification"}]}
    assert c.post("/answers", json=body3).json()["status"] == "unanswered"
