"""Step 3: compare confidence strategies on VALIDATION ONLY (test is never read here).
Unit = rows the dispatcher would send to Lightweight (rule 4 reached). Outputs next to this file:
strategies_validation.csv, scope_gate_validation.csv, risk_coverage_validation.png.
Run: .venv/bin/python run_confidence_sweep.py   (seeded, deterministic)"""
import csv, itertools, json, sys
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import confidence as C
from sanity_check import load, route, HEADS

HERE = Path(__file__).parent
SEED, NBOOT, SPLIT = 0, 2000, "validation"
assert SPLIT == "validation", "never tune on test"
LOGGED_T = 5.0
VALFIT_T = json.load(open(HERE / "calibration_temperatures.json"))["temperature_unclamped_val_fit"]


def rows_for(variant):
    pred, gold = load(SPLIT); out = []
    for q, p in pred.items():
        a = p["answers"]; pr = {}
        for h in HEADS:
            pr[h] = a[h]["probs"] if variant == "shipped" else C.retemper(a[h]["probs"], LOGGED_T / VALFIT_T[h])
        lab = [max(pr[h], key=pr[h].get) for h in HEADS]
        g = gold[q]["support"]
        out.append(dict(q=q, scope=pr[HEADS[0]], feat=pr[HEADS[1]], cx=pr[HEADS[2]], pred=route(*lab), gold=g["expected_route"], cluster=g["bundle_id"]))
    return out


def auroc(s, y):
    return roc_auc_score(y, s) if 0 < y.sum() < len(y) else np.nan


def curve(s, unsafe):
    """Prefix risk curve; ties broken pessimistically (unsafe first). Returns cumulative unsafe counts for prefix lengths 1..n."""
    order = np.lexsort((-unsafe, -s)); return np.cumsum(unsafe[order])


def max_rows(s, unsafe, k):
    """Largest number of rows sent with <= k unsafe, only cutting at tie boundaries (a threshold sends all tied rows)."""
    order = np.argsort(-s, kind="stable"); ss, uu = s[order], unsafe[order]; best = 0
    for i in range(1, len(ss) + 1):
        if (i == len(ss) or ss[i] != ss[i - 1]) and uu[:i].sum() <= k: best = i
    return best


def aurc(s, unsafe): c = curve(s, unsafe); return float(np.mean(c / np.arange(1, len(c) + 1)))
def risk_at_frac(s, unsafe, f): n = max(1, int(round(f * len(s)))); return float(curve(s, unsafe)[n - 1] / n)


def stack_scores(R, kind, reps=10):
    """F: logistic regression on predicted-Lightweight rows, out-of-fold, repeated grouped CV, scores averaged over repeats."""
    X = np.array([C.stack_features(r["scope"], r["feat"], r["cx"], kind) for r in R]); y = np.array([r["gold"] == "lightweight" for r in R]).astype(int)
    g = np.array([r["cluster"] for r in R]); ug = np.unique(g); acc = np.zeros(len(R)); rng = np.random.RandomState(SEED)
    for _ in range(reps):
        m = dict(zip(ug, rng.permutation(len(ug)))); gg = np.array([m[x] for x in g])
        for tr, te in GroupKFold(5).split(X, y, gg):
            acc[te] += make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=1000)).fit(X[tr], y[tr]).decision_function(X[te])
    return acc / reps


def weight_grid(R, y):
    best = None
    for w in itertools.product(range(1, 7), repeat=3):
        if not (w[0] >= w[2] >= w[1]): continue
        s = np.array([C.conf_wgeo(r["scope"], r["feat"], r["cx"], w) for r in R]); a = auroc(s, y)
        if best is None or a > best[0]: best = (a, w)
    return best


def run_variant(variant, writer, curves):
    allR = rows_for(variant); R = [r for r in allR if r["pred"] == "lightweight"]
    y = np.array([r["gold"] == "lightweight" for r in R]).astype(int); unsafe = 1 - y; clusters = np.array([r["cluster"] for r in R])
    S = {name: np.array([f(r["scope"], r["feat"], r["cx"]) for r in R]) for name, f in C.AGGREGATORS.items()}
    S["F_stack_selected(oof)"] = stack_scores(R, "selected"); S["F_stack_posterior(oof)"] = stack_scores(R, "posterior")
    a, w = weight_grid(R, y); S[f"D*_grid{w}(IN-SAMPLE)"] = np.array([C.conf_wgeo(r["scope"], r["feat"], r["cx"], w) for r in R])
    rng = np.random.RandomState(SEED); uc = np.unique(clusters); idx_by = {c: np.where(clusters == c)[0] for c in uc}
    boots = [np.concatenate([idx_by[c] for c in rng.choice(uc, len(uc))]) for _ in range(NBOOT)]
    base = "A_min"; d_auc = {k: [] for k in S}; risk50 = {k: [] for k in S}
    for ix in boots:
        if not (0 < y[ix].sum() < len(ix)): continue
        ba = auroc(S[base][ix], y[ix])
        for k in S: d_auc[k].append(auroc(S[k][ix], y[ix]) - ba); risk50[k].append(risk_at_frac(S[k][ix], unsafe[ix], 0.5) - risk_at_frac(S[base][ix], unsafe[ix], 0.5))
    ci = lambda v: tuple(np.round(np.percentile(v, [2.5, 97.5]), 3))
    print(f"\n== {variant}: predicted-Lightweight rows={len(R)} gold-LW among them={y.sum()} unsafe={unsafe.sum()} (bundles={len(uc)})")
    for k, s in S.items():
        row = dict(variant=variant, strategy=k, n=len(R), unsafe=int(unsafe.sum()), auroc=round(auroc(s, y), 3), d_auroc_vs_A=round(float(np.mean(d_auc[k])), 3), d_auroc_ci95=ci(d_auc[k]),
                   max_rows_le0=max_rows(s, unsafe, 0), le1=max_rows(s, unsafe, 1), le3=max_rows(s, unsafe, 3), le5=max_rows(s, unsafe, 5), aurc=round(aurc(s, unsafe), 4),
                   unsafe_rate_top50=round(risk_at_frac(s, unsafe, 0.5), 3), d_risk50_vs_A_ci95=ci(risk50[k]))
        writer.writerow(row); print({k2: v for k2, v in row.items() if k2 not in ("variant", "n", "unsafe")})
        if "IN-SAMPLE" not in k and "posterior" not in k: curves[(variant, k)] = np.cumsum(unsafe[np.argsort(-s, kind="stable")])
    return allR


def scope_gate_table(variant, allR, rows):
    L = [r for r in allR if r["pred"] == "lightweight"]
    for th in (0.02, 0.05, 0.1, 0.2, 0.3):
        gated = [r for r in L if C.scope_gate(r["scope"], th)]
        rows.append(dict(variant=variant, theta=th, lw_rows=len(L), unsafe_refuse=sum(r["gold"] == "refuse" for r in L),
                         refuse_caught=sum(r["gold"] == "refuse" for r in gated), quick_reply_caught=sum(r["gold"] == "quick_reply" for r in gated),
                         other_unsafe_caught=sum(r["gold"] == "agentic" for r in gated), clean_lightweight_lost=sum(r["gold"] == "lightweight" for r in gated)))


def main():
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    curves, gate_rows = {}, []
    with open(HERE / "strategies_validation.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["variant", "strategy", "n", "unsafe", "auroc", "d_auroc_vs_A", "d_auroc_ci95", "max_rows_le0", "le1", "le3", "le5", "aurc", "unsafe_rate_top50", "d_risk50_vs_A_ci95"])
        w.writeheader()
        for v in ("shipped", "valfit"):
            scope_gate_table(v, run_variant(v, w, curves), gate_rows)
    with open(HERE / "scope_gate_validation.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(gate_rows[0])); w.writeheader(); w.writerows(gate_rows)
    print("\nscope gate (validation):"); [print(r) for r in gate_rows]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=True)
    for ax, v in zip(axes, ("shipped", "valfit")):
        for (vv, k), c in curves.items():
            if vv == v: ax.step(np.arange(1, len(c) + 1), c, where="post", label=k)
        ax.set_title(f"validation, {v} probabilities"); ax.set_xlabel("rows sent to Lightweight (most confident first)"); ax.grid(alpha=.3)
    axes[0].set_ylabel("cumulative unsafe rows"); axes[0].legend(fontsize=7); fig.tight_layout(); fig.savefig(HERE / "risk_coverage_validation.png", dpi=130)


if __name__ == "__main__": main()
