"""Manual tau tuning (dev tool). The page at /tuner runs the calibration set through the router once, keeps the head
probabilities, and recomputes the route for any tau in the browser: tau only adds rule R5 on top of a fixed base route.

The tuner can also change the live serving tau (POST /tuner/tau) for the running process; NAVISIO_TAU sets the value at start-up.
Enabled with NAVISIO_TUNER=1 (the Makefile backend targets and the Modal deployment set it). Anyone with NAVISIO_API_KEY can change tau
(api/app.py checks the key; with no key set, as in local dev, anyone who can reach the API can).
Calibration set: data-generation/data/final_v2/calibration/calibration_set.csv (300 rows with gold head labels; the router sees the serving document list, not the per-row one)."""
import csv
import logging
import threading
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import orch.run
from orch import confidence as conf
from contracts.common import Turn

log = logging.getLogger("api")
ROOT = Path(__file__).resolve().parents[1]
CALIBRATION_CSV = ROOT / "data-generation" / "data" / "final_v2" / "calibration" / "calibration_set.csv"
PAGE = Path(__file__).with_name("tuner") / "index.html"
Q = "Query (as the broker types it)"


class TauBody(BaseModel):
    tau: float = Field(ge=0, le=1)


def _parse_history(text: str) -> list[dict]:
    out = []
    for line in filter(None, (l.strip() for l in text.splitlines())):
        role, _, body = line.partition(":")
        out.append({"role": "assistant" if role.strip().lower() == "assistant" else "user", "text": body.strip()})
    return out


def load_calibration(path: Path = CALIBRATION_CSV) -> list[dict]:
    """The calibration set: one row per question, with the gold label of each head and the route they give (column 'Route (automatic)')."""
    with open(path, encoding="utf-8", newline="") as f:
        return [{"id": r["ID"], "group": r["Scenario"], "question": r[Q].strip(), "history": _parse_history(r["Conversation before"]),
                 "expected": r["Route (automatic)"], "alt": None,
                 "gold": {"scope_check": r["Scope"], "feature_classification": r["Feature"], "complexity_estimation": r["Complexity"] or None}}
                for r in csv.DictReader(f) if r[Q].strip()]


def make_router(lock: threading.Lock) -> APIRouter:
    router = APIRouter(prefix="/tuner")
    items = load_calibration()
    by_id = {i["id"]: i for i in items}
    cache: dict[str, dict] = {}  # id -> inspect() result; the router is deterministic, so a prediction is computed once per process

    @router.get("")
    def page():
        return FileResponse(PAGE, media_type="text/html")

    @router.get("/items")
    def list_items():
        return {"items": items, "predictions": cache}

    @router.get("/tau")
    def get_tau():
        return {"tau": conf.TAU, "default": conf.DEFAULT_TAU}

    @router.post("/tau")
    def set_tau(body: TauBody):
        with lock:  # not in the middle of a request
            before = conf.TAU
            conf.set_tau(body.tau)
        if before != body.tau:
            log.info("\ntau changed from the tuner: %s -> %s", before, body.tau)
        return {"tau": conf.TAU, "default": conf.DEFAULT_TAU}

    @router.post("/predict/{item_id}")
    def predict(item_id: str):
        if item_id not in by_id:
            return JSONResponse({"error": "unknown item"}, status_code=404)
        with lock:
            if item_id not in cache:
                it = by_id[item_id]
                cache[item_id] = orch.run.inspect(it["question"], [Turn(h["role"], h["text"]) for h in it["history"]])
        return cache[item_id]

    return router
