import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from contracts.common import ContextWindow, Turn
from contracts.orchestrator import OrchestratorIn
from orch import confidence as conf
from orch import dispatcher, model
from orch.questions import QUESTIONS
import orch.run as orch_run

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data-generation" / "data" / "final_v2"
ORIGINAL = ROOT / "orchestrator" / "confidence" / "confidence.py"
CKPT = model.DEFAULT_MODEL_DIR
RUNS = ROOT / "orchestrator" / "fine-tuning" / "runs" / "laya"  # one folder per training run: run.json + test.jsonl


@pytest.fixture(autouse=True)
def stub(monkeypatch):
    monkeypatch.setenv("ORCH_BACKEND", "stub")


# ---- dispatcher -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("split", ["train", "validation", "test"])
def test_dispatcher_oracle_on_gold_labels(split):
    """Handbook chapter 04: the dispatcher is not trusted until gold labels give the expected route on every row."""
    rows = [json.loads(l) for l in (DATA / split / "router.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    bad = [r["query_id"] for r in rows
           if dispatcher.dispatch(r["labels"]["scope_check"], r["labels"]["feature"], r["labels"].get("complexity"))
           != r["support"]["expected_route"]]
    assert not bad, bad[:10]


def test_low_confidence_lightweight_goes_to_agentic():
    args = ("in_scope", "product_policy_analysis", "simple")
    assert dispatcher.dispatch_with_confidence(*args, confidence=0.95, tau=0.92) == ("lightweight", "simple_lookup")
    assert dispatcher.dispatch_with_confidence(*args, confidence=0.92, tau=0.92) == ("agentic", "low_confidence")  # <= tau escalates
    assert dispatcher.dispatch_with_confidence(*args, confidence=0.10, tau=None)[0] == "lightweight"


@pytest.mark.parametrize("scope", ["out_of_scope", "quick_reply"])
def test_refuse_and_quick_reply_are_never_overridden(scope):
    assert dispatcher.dispatch_with_confidence(scope, "none", "simple", confidence=0.01, tau=0.99)[0] == \
        {"out_of_scope": "refuse", "quick_reply": "quick_reply"}[scope]


# ---- confidence -------------------------------------------------------------------------------------------------

SAMPLE = {"scope_check": {"in_scope": 0.97, "out_of_scope": 0.02, "quick_reply": 0.01},
          "feature_classification": {"regulatory_consultation": 0.05, "product_policy_analysis": 0.80, "comparison": 0.05,
                                     "ibip_screening": 0.04, "client_drafting": 0.03, "none": 0.03},
          "complexity_estimation": {"simple": 0.90, "complex": 0.10}}


def test_confidence_matches_the_research_code():
    spec = importlib.util.spec_from_file_location("research_confidence", ORIGINAL)
    ref = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ref)
    cfg = conf.CONFIG
    cal = {h: ref.retemper(ref.retemper(SAMPLE[h], cfg["logged_temperature"]), 1 / cfg["temperatures"][h]) for h in conf.HEADS}
    w = cfg["weights"]
    expected = ref.conf_wgeo(cal["scope_check"], cal["feature_classification"], cal["complexity_estimation"],
                             w=(w["scope_check"], w["feature_classification"], w["complexity_estimation"]))
    assert conf.confidence(SAMPLE) == pytest.approx(expected)


def test_confidence_is_a_probability_and_grows_with_certainty():
    flat = {h: {k: 1 / len(p) for k in p} for h, p in SAMPLE.items()}
    assert 0 < conf.confidence(flat) < conf.confidence(SAMPLE) <= 1


def test_frozen_config_is_the_provisional_one():
    assert conf.CONFIG["formula"] == "D_wgeo" and conf.TAU == pytest.approx(0.68)
    assert conf.CONFIG["weights"] == {"scope_check": 5, "feature_classification": 1, "complexity_estimation": 5}


# ---- model inputs -----------------------------------------------------------------------------------------------

def test_state_is_the_training_format():
    s = model.build_state("Qual è il recesso?", [Turn("user", "Ciao"), Turn("assistant", "Buongiorno")], ["zurich_salute"])
    assert s == ('{"available_docs": ["zurich_salute"], "history": [{"role": "user", "text": "Ciao"}, '
                 '{"role": "assistant", "text": "Buongiorno"}], "request": "Qual è il recesso?"}')


def test_questions_match_the_baseline_yaml():
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load((ROOT / "orchestrator" / "baselines" / "common" / "questions.en.yaml").read_text(encoding="utf-8"))
    for qid, q in cfg.items():
        assert QUESTIONS[qid]["instructions"] == q["instructions"].strip()
        assert list(QUESTIONS[qid]["options"].items()) == [(o["id"], o["text"].strip()) for o in q["options"]]


# ---- run --------------------------------------------------------------------------------------------------------

def test_run_with_the_stub_model():
    out = orch_run.run(OrchestratorIn("Quanto è il massimale?", ContextWindow()))
    assert (out.route, out.reason) == ("lightweight", "simple_lookup")
    assert 0 < out.confidence <= 1 and set(out.head_probs) == set(conf.HEADS)


def test_tau_argument():
    q = OrchestratorIn("x", ContextWindow(), tau=0.9999)
    assert orch_run.run(q).route == "agentic"
    assert orch_run.run(OrchestratorIn("x", ContextWindow(), tau=0.0)).route == "lightweight"  # <= 0: override off


def test_modal_backend_sends_the_state_and_returns_the_heads(monkeypatch):
    sent = {}

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return json.dumps(model.StubModel().predict("")).encode()

    def fake_urlopen(req, timeout):
        sent.update(url=req.full_url, auth=req.get_header("Authorization"), body=json.loads(req.data))
        return Reply()

    monkeypatch.setattr(model.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("ORCH_URL", "https://x.modal.run/")
    monkeypatch.setenv("ORCH_API_KEY", "k")
    assert model.RemoteModel().predict("S") == model.StubModel().predict("S")
    assert sent == {"url": "https://x.modal.run/predict", "auth": "Bearer k", "body": {"state": "S"}}


def test_modal_backend_needs_url_and_key(monkeypatch):
    monkeypatch.delenv("ORCH_URL", raising=False)
    with pytest.raises(RuntimeError):
        model.RemoteModel()


def test_unknown_backend(monkeypatch):
    monkeypatch.setenv("ORCH_BACKEND", "nope")
    with pytest.raises(ValueError):
        model.get_model()


# ---- the real model (slow: needs laya, torch and the local checkpoint) -------------------------------------------

@pytest.mark.slow
def test_real_model_reproduces_the_kaggle_log(tmp_path):
    pytest.importorskip("laya")
    if not (CKPT / "model.safetensors").exists():
        pytest.skip("router weights not on this machine")
    # The log to compare with is the one of the run that produced the pinned weights: a new router model ships with its run.
    runs = [r.parent for r in sorted(RUNS.glob("*/run.json")) if json.loads(r.read_text()).get("weights_sha256") == model.WEIGHTS_SHA256]
    assert runs, f"no run in {RUNS.relative_to(ROOT)} has weights_sha256 {model.WEIGHTS_SHA256[:8]}: commit the new router's run.json and test.jsonl"
    log = runs[0] / "test.jsonl"
    work = tmp_path / "ckpt"  # laya.load rewrites tokenizer_config.json: work on a copy of the small files
    work.mkdir()
    (work / "model.safetensors").symlink_to(CKPT / "model.safetensors")
    for name in ("encoder", "tokenizer"):
        shutil.copytree(CKPT / name, work / name)
    shutil.copy(CKPT / "rl_agent_config.json", work)
    m = model.LayaModel(work)
    rows = {json.loads(l)["query_id"]: json.loads(l) for l in (DATA / "test" / "router.jsonl").read_text(encoding="utf-8").splitlines()}
    for line in log.read_text(encoding="utf-8").splitlines()[:8]:
        logged = json.loads(line)
        c = rows[logged["query_id"]]["context"]
        got = m.predict(model.build_state(rows[logged["query_id"]]["query"], [Turn(h["role"], h["text"]) for h in c["history"]], c["available_docs"]))
        for head, a in logged["answers"].items():
            assert max(got[head], key=got[head].get) == a["label"]
            assert all(abs(got[head][k] - v) < 0.02 for k, v in a["probs"].items())
