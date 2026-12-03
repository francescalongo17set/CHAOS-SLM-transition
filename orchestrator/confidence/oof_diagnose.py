"""Diagnose a fold that was BLOCKED by train_laya's "predictions collapsed to the class prior" guard (read-only, Kaggle T4).

  python oof_diagnose.py --fold 1 --out /kaggle/working/oof

The fold-1 log showed a contradiction: dev route macro-F1 0.934 (argmax of the in-memory fp32 model) but calibration
cross-entropy 1.251, within 2% of the class prior, on the fp16 checkpoint reloaded for calibration. This script reloads every
saved epoch folder of the fold (epoch_1 ... epoch_4, which train_laya keeps when it is blocked) the same way train_laya does
and prints, per epoch, on the fold's calibration rows:
  * the guard's own message (None = passes) and laya's collapse_stats,
  * route macro-F1 recomputed from the RELOADED weights (compare with epochs.jsonl, which comes from the in-memory model),
  * logit spread (mean max-minus-min over options) and any non-finite logits.
Reading it:
  - reloaded F1 ~ in-memory F1 but guard fires, spread small  -> logits are nearly flat: the model is under-confident, not wrong;
  - reloaded F1 far below in-memory F1, or non-finite logits  -> the fp16 save/reload is damaging the weights;
  - guard fires from epoch 2 on, after the loss spike         -> training instability in that fold.
Writes <out>/fold-K/diagnose.json. Does not train, does not modify any checkpoint.
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "orchestrator" / "fine-tuning" / "laya")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fold", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import torch
    import laya.train as LT
    import train_laya

    run = Path(a.out) / f"fold-{a.fold}"
    dirs = sorted(run.glob("epoch_*"), key=lambda p: int(p.name.split("_")[1])) + ([run / "checkpoint"] if (run / "checkpoint").exists() else [])
    if not dirs:
        sys.exit(f"no epoch_* or checkpoint folders under {run}: rerun the fold first (they are kept when a fold is BLOCKED)")
    dev = LT.resolve_device("auto")
    calib_rows = train_laya.read_rows(run / "data" / "calibration.jsonl")
    dev_rows, gold = train_laya.dev_route_rows(train_laya.read_rows(run / "data" / "development.jsonl"))
    report = []
    for d in dirs:
        row = {"folder": d.name}
        try:
            model, tok, cfg = LT.load_checkpoint(str(d))
            model.to(dev)
            ml, hl = cfg["max_len"], cfg["head_max_len"]
            row["param_dtype"] = str(next(model.parameters()).dtype)
            items, _ = LT.items_from_rows(tok, calib_rows, ml, hl)
            recs = LT.calibration_records(model, tok, items, dev, ml, hl)
            row["guard_message"] = LT.prior_collapse_message(recs)
            row["collapse_stats"] = json.loads(json.dumps(LT.collapse_stats(recs), default=str))
            logits = [list(r[1]) for r in recs]
            row["nonfinite_logits"] = sum(1 for l in logits for v in l if not math.isfinite(v))
            fin = [l for l in logits if all(math.isfinite(v) for v in l)]
            row["mean_logit_spread"] = round(sum(max(l) - min(l) for l in fin) / max(len(fin), 1), 4)
            ditems, _ = LT.items_from_rows(tok, dev_rows, ml, hl)
            drecs = LT.calibration_records(model, tok, ditems, dev, ml, hl)
            row["reloaded_route_scores"] = train_laya.route_scores(gold, train_laya.predict_routes(drecs, ditems, len(dev_rows)))
            del model
            if dev.type == "cuda":
                torch.cuda.empty_cache()
        except Exception as e:  # noqa: BLE001  a failing epoch is itself a finding
            row["error"] = f"{type(e).__name__}: {e}"
        report.append(row)
        print(json.dumps(row, indent=1, default=float), flush=True)
    ep = run / "epochs.jsonl"
    in_memory = [json.loads(line) for line in ep.read_text().splitlines() if line.strip()] if ep.exists() else []
    print("in-memory dev route macro-F1 per epoch (epochs.jsonl):", [(h["epoch"], round(h["route_macro_f1"], 4)) for h in in_memory])
    (run / "diagnose.json").write_text(json.dumps({"fold": a.fold, "epochs": report, "in_memory": in_memory}, indent=1, default=float))


if __name__ == "__main__":
    main()
