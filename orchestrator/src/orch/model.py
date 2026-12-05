"""The router model: the fine-tuned Laya (`laya-ft-multilingual-a`), served in process.

predict(state) -> {head: {label: prob}} for the three heads. The probabilities are what `laya` returns: the checkpoint's
temperatures are already applied, exactly as in the logs the confidence work was fitted on.

Backends (env ORCH_BACKEND): "laya" (default, needs the `laya` package, torch and the checkpoint), "modal" (the same model hosted by mlops/serve_router.py) or "stub" (fixed
answer, no dependencies; used by the tests). The checkpoint folder is ORCH_MODEL_DIR, default the local training run;
the weights are not in git and are checked against their sha256 at load time.

Note: laya.load() may rewrite tokenizer/tokenizer_config.json inside the checkpoint folder (newer transformers). That
file is tracked in git for the training run; run `git checkout` on it or point ORCH_MODEL_DIR at a copy."""
import hashlib
import json
import os
import urllib.request
from pathlib import Path

from orch.questions import QIDS, laya_questions

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODEL_DIR = ROOT / "orchestrator" / "fine-tuning" / "runs" / "laya" / "laya-ft-multilingual-a" / "checkpoint"
WEIGHTS_SHA256 = "d0f3f358744a4a5c1cc23718e5a67f4a4424d8770a0fa4b43e30949bb8e11f41"  # run.json weights_sha256


def build_state(question: str, history, available_docs) -> str:
    """The text the router was trained on: one JSON line, fixed key order (baselines P-01). history: Turn-like objects."""
    return json.dumps({"available_docs": list(available_docs),
                       "history": [{"role": t.role, "text": t.content} for t in history],
                       "request": question}, ensure_ascii=False)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


class StubModel:
    """Confident, simple, in scope. For tests and for running the pipeline without the model."""
    name = "stub"

    def predict(self, state: str) -> dict:
        # a real prediction from the test log (orc-002401): the confident case
        return {"scope_check": {"in_scope": 0.9912, "out_of_scope": 0.0048, "quick_reply": 0.0041},
                "feature_classification": {"regulatory_consultation": 0.0084, "product_policy_analysis": 0.9598, "comparison": 0.0069,
                                           "ibip_screening": 0.0089, "client_drafting": 0.0087, "none": 0.0072},
                "complexity_estimation": {"simple": 0.9895, "complex": 0.0105}}


class LayaModel:
    name = "laya-ft-multilingual-a"

    def __init__(self, model_dir=None, device: str = "auto", verify: bool = True):
        os.environ.setdefault("USE_TF", "0")  # laya imports can hang with TensorFlow installed
        model_dir = Path(model_dir or os.environ.get("ORCH_MODEL_DIR") or DEFAULT_MODEL_DIR)
        weights = model_dir / "model.safetensors"
        if not weights.is_file():
            raise FileNotFoundError(f"router weights not found: {weights} (set ORCH_MODEL_DIR, or ORCH_BACKEND=stub)")
        if verify and _sha256(weights) != WEIGHTS_SHA256:
            raise RuntimeError(f"{weights} is not laya-ft-multilingual-a (sha256 mismatch)")
        try:
            import laya
        except ImportError as e:
            raise ImportError("the router needs `pip install laya==0.4.31` (pulls torch and transformers)") from e
        self.agent = laya.load(str(model_dir), device=device)
        self.questions = laya_questions()

    def predict(self, state: str) -> dict:
        answers = self.agent.predict(state, self.questions)["answers"]
        return {qid: {k: float(v) for k, v in answers[qid]["probabilities"].items()} for qid in QIDS}


class RemoteModel:
    """The same router hosted on Modal (mlops/serve_router.py). Env: ORCH_URL, ORCH_API_KEY. Raises on any HTTP or network error."""
    name = "laya-ft-multilingual-a@modal"
    TIMEOUT_S = 300  # the first call after idle waits for a cold start

    def __init__(self):
        self.url, self.key = os.environ.get("ORCH_URL"), os.environ.get("ORCH_API_KEY")
        if not (self.url and self.key):
            raise RuntimeError("ORCH_BACKEND=modal needs ORCH_URL and ORCH_API_KEY (the URL printed by `modal deploy mlops/serve_router.py`)")

    def predict(self, state: str) -> dict:
        req = urllib.request.Request(self.url.rstrip("/") + "/predict", json.dumps({"state": state}).encode(),
                                     {"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
        with urllib.request.urlopen(req, timeout=self.TIMEOUT_S) as r:
            heads = json.load(r)
        return {qid: {k: float(v) for k, v in heads[qid].items()} for qid in QIDS}


_models: dict = {}


def get_model():
    """Process-wide model for the current ORCH_BACKEND, loaded on first use."""
    backend = os.environ.get("ORCH_BACKEND", "laya")
    if backend not in _models:
        if backend == "stub":
            _models[backend] = StubModel()
        elif backend == "laya":
            _models[backend] = LayaModel()
        elif backend == "modal":
            _models[backend] = RemoteModel()
        else:
            raise ValueError(f"ORCH_BACKEND must be 'laya', 'modal' or 'stub', got {backend!r}")
    return _models[backend]
