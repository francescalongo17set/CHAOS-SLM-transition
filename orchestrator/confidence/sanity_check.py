"""Step 1: reproduce the known test numbers from the saved Laya log (read-only, no tuning)."""
import json, math, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a"
GOLD = ROOT / "data-generation/data/final_v2"
T_CHOICE = 5.0  # train_report.json: temperature [5.0, 1, 1] is per question TYPE ("choice"), applied to all 3 heads
HEADS = ("scope_check", "feature_classification", "complexity_estimation")
SENS = {"ibip_screening", "client_drafting"}


def load(split):
    pred = {r["query_id"]: r for r in map(json.loads, open(LOG / f"{split}.jsonl"))}
    gold = {r["query_id"]: r for r in map(json.loads, open(GOLD / split / "router.jsonl"))}
    assert pred.keys() == gold.keys()
    return pred, gold


def raw(probs, t=T_CHOICE):  # softmax(T * log p): exact up to 4-decimal rounding
    z = {k: t * math.log(max(p, 1e-12)) for k, p in probs.items()}
    m = max(z.values()); e = {k: math.exp(v - m) for k, v in z.items()}; s = sum(e.values())
    return {k: v / s for k, v in e.items()}


def route(scope, feat, cx):
    if scope == "out_of_scope": return "refuse"
    if scope == "quick_reply": return "quick_reply"
    return "agentic" if feat in SENS or cx == "complex" else "lightweight"


def ece(conf, ok, bins=10):
    n = len(conf); tot = 0.0
    for b in range(bins):
        idx = [i for i, c in enumerate(conf) if (c > b / bins or b == 0) and c <= (b + 1) / bins]
        if idx: tot += len(idx) / n * abs(sum(ok[i] for i in idx) / len(idx) - sum(conf[i] for i in idx) / len(idx))
    return tot


def main(split="test", use_raw=False):
    pred, gold = load(split)
    n = len(pred); wrong = Counter(); lw = Counter(); gr = Counter(); refuse_hit = 0
    conf = {h: [] for h in HEADS}; ok = {h: [] for h in HEADS}
    for q, p in pred.items():
        g = gold[q]; L = g["labels"]; a = p["answers"]
        lab = {h: a[h]["label"] for h in HEADS}
        probs = {h: (raw(a[h]["probs"]) if use_raw else a[h]["probs"]) for h in HEADS}
        gs, gf, gc = L["scope_check"], L["feature"], L.get("complexity")
        pr = route(lab[HEADS[0]], lab[HEADS[1]], lab[HEADS[2]]); er = g["support"]["expected_route"]
        gr[er] += 1
        if pr != er:
            wrong["total"] += 1
            wrong["scope" if lab[HEADS[0]] != gs else "feature" if lab[HEADS[1]] != gf else "complexity"] += 1
        if pr == "lightweight":
            lw["pred"] += 1
            if er == "lightweight": lw["ok"] += 1
            else: lw["unsafe_" + er + ("_feature_miss" if er == "agentic" and lab[HEADS[1]] != gf else "_complexity_miss" if er == "agentic" else "")] += 1
        if er == "refuse" and pr == "refuse": refuse_hit += 1
        # ECE: scope on all rows, feature on all rows, complexity on in-scope rows only
        for h, gl, use in ((HEADS[0], gs, True), (HEADS[1], gf, True), (HEADS[2], gc, gs == "in_scope")):
            if use:
                conf[h].append(probs[h][lab[h]]); ok[h].append(int(lab[h] == gl))
    print(f"[{split}{' RAW' if use_raw else ''}] n={n} gold routes={dict(gr)}")
    print(f"  route acc={1 - wrong['total'] / n:.3f} wrong={wrong['total']} first-wrong-head={ {k: v for k, v in wrong.items() if k != 'total'} }")
    print(f"  predicted lightweight={lw['pred']} correct={lw['ok']} unsafe={ {k: v for k, v in lw.items() if k.startswith('unsafe')} }")
    print(f"  refuse recall={refuse_hit / gr['refuse']:.3f} ({gr['refuse'] - refuse_hit} missed)")
    print("  ECE", {h: round(ece(conf[h], ok[h]), 3) for h in HEADS}, "mean conf/acc complexity:",
          round(sum(conf[HEADS[2]]) / len(conf[HEADS[2]]), 3), round(sum(ok[HEADS[2]]) / len(ok[HEADS[2]]), 3))


if __name__ == "__main__":
    for s in ("validation", "test"):
        main(s); main(s, use_raw=True)
