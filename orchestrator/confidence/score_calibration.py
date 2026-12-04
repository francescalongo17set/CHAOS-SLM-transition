"""Score the router calibration set with the SHIPPED Laya checkpoint and write a log in the round-1 format.

  python score_calibration.py --checkpoint <folder with rl_agent_config.json, model.safetensors> --out runs/calibration

Why: the temperatures in config/confidence.json were fitted on out-of-fold models (about 80% of the data), not on the shipped
model. Recalibration needs the shipped model's probabilities on human-verified rows (RESULTS.md section 9).

Input : evaluation/router_calibration/calibration.jsonl (same fields as data-generation/data/final_v2/*/router.jsonl).
Output: <out>/calibration.jsonl (one log row per query, same schema as validation.jsonl / test.jsonl) and <out>/run.json.
Nothing else is written. The gold labels are never shown to the model: only history, query and available_docs are.
Resumable: rerun with the same --out and finished rows are skipped.

Runs where the round-1 harness runs (Kaggle T4, laya 0.4.31). It is not meant to run on a laptop without torch and laya.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FT = ROOT / "orchestrator" / "fine-tuning"
CAL = ROOT / "evaluation" / "router_calibration" / "calibration.jsonl"
SHIPPED_SHA256 = "d0f3f358744a4a5c"          # weights_sha256 prefix in runs/laya/laya-ft-multilingual-a/run.json
os.environ.setdefault("USE_TF", "0")
sys.path[:0] = [str(ROOT), str(FT / "laya")]


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_rows(path):
    from orchestrator.baselines.common.data import ModelInput, Row
    rows, seen = [], set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        assert r["query_id"] not in seen, f"duplicate query_id {r['query_id']}"
        seen.add(r["query_id"])
        assert r["support"].get("verified") is True, f"{r['query_id']} is not verified: do not calibrate on unverified rows"
        ctx = r["context"]
        rows.append(Row(
            query_id=r["query_id"], pair_id=None,
            model_input=ModelInput(history=tuple({"role": h["role"], "text": h["text"]} for h in ctx["history"]),
                                   query=r["query"], available_docs=tuple(ctx["available_docs"])),
            labels=r["labels"], support=r["support"]))
    return rows


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--rows", default=str(CAL))
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-id", default="laya-ft-multilingual-a-calibration")
    ap.add_argument("--allow-other-weights", action="store_true", help="do not insist on the shipped weights (only for tests)")
    a = ap.parse_args()

    import laya
    import run_ft_laya as rft
    from orchestrator.baselines.common.questions import QuestionConfig
    from orchestrator.baselines.common.tokens import RefTokenizer

    ck = Path(a.checkpoint).resolve()
    sha = sha256(ck / "model.safetensors")
    if not sha.startswith(SHIPPED_SHA256) and not a.allow_other_weights:
        sys.exit(f"BLOCKED: weights {sha[:16]} are not the shipped model ({SHIPPED_SHA256}). Attach the ft-laya Dataset.")
    rows = load_rows(a.rows)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    agent = laya.load(str(ck), device=None)
    load_s = time.perf_counter() - t0
    rft.verify_loaded(agent, ck)
    R = rft.load_baseline_runner()
    qcfg, ref = QuestionConfig(), RefTokenizer()
    meta = R.run_meta(agent, sha, load_s, 0, qcfg, ["train", "validation"], a.run_id)
    meta["model_id"], meta["model_revision"] = rft.ft_identity(ck.parent / "train_report.json", sha, a.run_id)
    meta["calibration_rows_sha256"] = hashlib.sha256(Path(a.rows).read_bytes()).hexdigest()
    (out / "run.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    R.run_split(agent, qcfg, ref, meta, "calibration", rows, out)
    recs = [json.loads(x) for x in (out / "calibration.jsonl").read_text().splitlines() if x.strip()]
    errors = sum(1 for r in recs if r.get("error"))
    missing = {r.query_id for r in rows} - {r["query_id"] for r in recs}
    print(f"scored {len(recs)}/{len(rows)} rows, {errors} error rows, weights {sha[:12]}")
    if missing or errors:
        sys.exit(f"{len(missing)} rows missing, {errors} error rows: stop and report")


if __name__ == "__main__":
    main()
