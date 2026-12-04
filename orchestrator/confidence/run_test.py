"""Step 6b: apply the frozen config/confidence.json to the test split ONCE. Refuses to run twice."""
import json
from pathlib import Path
import confidence as C
import oof_analysis as O
from sanity_check import HEADS, load, route

HERE = Path(__file__).parent; OUT = HERE / "test_result.json"
assert not OUT.exists(), "test already scored once; do not rerun"
cfg = json.load(open(HERE / "config/confidence.json")); T = cfg["temperatures"]; W = tuple(cfg["weights"].values())
pred, gold = load("test")
res = {"D": dict(tau=cfg["tau_D"]["tau"], sent=0, unsafe=0, by_gold={}), "A_min": dict(tau=cfg["baseline"]["tau"], sent=0, unsafe=0, by_gold={})}
n_lw = n_lw_unsafe = 0
for q, p in pred.items():
    pr = {h: C.retemper(C.retemper(p["answers"][h]["probs"], cfg["logged_temperature"]), 1.0 / T[h]) for h in HEADS}
    lab = [max(pr[h], key=pr[h].get) for h in HEADS]
    if route(*lab) != "lightweight": continue
    g = gold[q]["support"]["expected_route"]; n_lw += 1; n_lw_unsafe += g != "lightweight"
    s, f, c = pr[HEADS[0]], pr[HEADS[1]], pr[HEADS[2]]
    for k, v in (("D", C.conf_wgeo(s, f, c, W)), ("A_min", C.conf_min(s, f, c))):
        if v > res[k]["tau"]:
            res[k]["sent"] += 1
            if g != "lightweight": res[k]["unsafe"] += 1; res[k]["by_gold"][g] = res[k]["by_gold"].get(g, 0) + 1
for k, r in res.items():
    r["unsafe_rate"] = round(r["unsafe"] / r["sent"], 4) if r["sent"] else None
    r["wilson_ub"] = round(O.wilson_ub(r["unsafe"], r["sent"]), 4); r["coverage_of_predicted_lw"] = round(r["sent"] / n_lw, 3)
res["predicted_lightweight"] = n_lw; res["predicted_lightweight_unsafe"] = int(n_lw_unsafe); res["tolerance"] = cfg["tolerance"]
json.dump(res, open(OUT, "w"), indent=2); print(json.dumps(res, indent=2))
