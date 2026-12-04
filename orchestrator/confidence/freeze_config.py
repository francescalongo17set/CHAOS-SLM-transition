"""Step 6a: freeze config/confidence.json from OOF data only (never reads the test split).
Formula D: weighted geometric mean of top-label probabilities, weights PROVISIONAL (to be refit on a human-verified gold set).
tau: highest-coverage cut whose Wilson 95% upper bound on the unsafe rate is within the tolerance, on pooled OOF rows."""
import datetime, importlib.metadata as md, json, sys
import numpy as np
import confidence as C
import oof_analysis as O
from sanity_check import HEADS

WEIGHTS, TOL, SEED = (5, 1, 5), 0.10, 0
rows, folds = O.load_rows()
_, T_all = O.fit_temperatures(rows, folds)
for r in rows:   # score every OOF row with the single all-folds temperatures (what the frozen config will apply)
    pr = {h: C.retemper(C.retemper(r["logged"][h], r["t_logged"]), 1.0 / T_all[h]) for h in HEADS}
    r.update(scope=pr[HEADS[0]], feat=pr[HEADS[1]], cx=pr[HEADS[2]])
    lab = [max(pr[h], key=pr[h].get) for h in HEADS]; r["pred"] = O.route(*lab)
S = [r for r in rows if r["pred"] == "lightweight"]
unsafe = np.array([r["gold"] != "lightweight" for r in S]).astype(int); fo = np.array([r["fold"] for r in S])
d = np.array([C.conf_wgeo(r["scope"], r["feat"], r["cx"], WEIGHTS) for r in S])
a = np.array([C.conf_min(r["scope"], r["feat"], r["cx"]) for r in S])
def pick(s):
    tau, n, k = O.choose_tau(s, unsafe, TOL, O.wilson_ub); ns, nb = O.nested(s, unsafe, fo, TOL, O.wilson_ub)
    return dict(tau=round(tau, 4), oof_sent=n, oof_coverage=round(n / len(S), 3), oof_unsafe=k, oof_wilson_ub=round(O.wilson_ub(k, n), 4),
                nested_sent=ns, nested_unsafe_rate=round(nb / ns, 4))
cfg = dict(status="PROVISIONAL: weights and tau to be refit on a human-verified gold set; training data is synthetic",
           date=datetime.date.today().isoformat(), seed=SEED, convention="confidence > tau -> Lightweight, <= tau -> Agentic",
           source="pooled out-of-fold predictions on train+validation (5 family-grouped folds), test split not read",
           tolerance=TOL, bound="Wilson 95% upper bound", oof_predicted_lightweight=len(S), oof_unsafe=int(unsafe.sum()),
           temperatures={h: round(float(T_all[h]), 4) for h in HEADS}, logged_temperature=5.0,
           temperature_note="calibrated = retemper(retemper(logged, 5.0), 1/T_h); fitted on all OOF folds, unclamped",
           formula="D_wgeo", weights=dict(zip(("scope_check", "feature_classification", "complexity_estimation"), WEIGHTS)), **{"tau_D": pick(d)},
           baseline=dict(formula="A_min", **pick(a)), refuse_gate="not used (owner decision)",
           packages={p: md.version(p) for p in ("numpy", "scipy", "scikit-learn")}, python=sys.version.split()[0])
json.dump(cfg, open("config/confidence.json", "w"), indent=2)
print(json.dumps(cfg, indent=2))
