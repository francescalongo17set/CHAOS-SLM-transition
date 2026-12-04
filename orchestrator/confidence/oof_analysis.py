"""Step 3 on out-of-fold data: compare confidence formulas, refit temperatures, and choose tau with a certified unsafe-rate bound.

  .venv/bin/python oof_analysis.py [--tolerance 0.05] [--boot 2000]       # uses every oof_runs/fold-K/oof.jsonl that is present

Reads gold from train+validation only. The test split is never opened. Everything fitted on data (temperatures, stack, D weights,
tau) is fitted leave-one-fold-out wherever it is scored, so a row is never scored by a parameter that saw its own fold.

Unit = rows whose argmax route is Lightweight ("sent"). Unsafe = sent but gold route is not lightweight.
tau convention: confidence > tau -> Lightweight, <= tau -> Agentic.
tau selection: the largest number of sent rows whose 95% upper bound on the unsafe rate is <= tolerance, for BOTH the Wilson
interval and the one-sided Clopper-Pearson interval (z = 1.96 / 97.5% level, matching PROGRESS.md). Then checked "nested":
tau is re-chosen on the other folds and applied to the held-out fold; the pooled held-out unsafe rate is the honest estimate.
Bootstrap is over families (the unit the folds are grouped by), paired against strategy A.

Writes oof_strategies.csv, oof_gates.csv, risk_coverage_oof.png next to this file. Does not write config/confidence.json (step 6).
"""
import argparse
import csv
import itertools
import json
import math
from pathlib import Path

import numpy as np
from scipy.stats import beta
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import confidence as C
from calibration import fit_T
from sanity_check import GOLD, HEADS, route

HERE = Path(__file__).parent
RUNS = HERE / "oof_runs"
Z = 1.96


# ---------------------------------------------------------------- bounds
def wilson_ub(k, n, z=Z):
    if n == 0:
        return 1.0
    p = k / n
    return (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def cp_ub(k, n, alpha=0.025):
    return 1.0 if n == 0 else (1.0 if k >= n else float(beta.ppf(1 - alpha, k + 1, n - k)))


# ---------------------------------------------------------------- loading
def load_rows():
    gold = {}
    for sp in ("train", "validation"):
        for line in (GOLD / sp / "router.jsonl").open():
            r = json.loads(line)
            gold[r["query_id"]] = r
    folds_meta = json.load(open(HERE / "oof_folds.json"))["folds"]
    rows, used = [], []
    for k, f in enumerate(f["fold"] for f in folds_meta):
        log = RUNS / f"fold-{f}" / "oof.jsonl"
        if not log.exists() or log.stat().st_size == 0:
            continue
        recs = [json.loads(x) for x in log.read_text().splitlines() if x.strip()]
        assert {r["query_id"] for r in recs} == set(folds_meta[k]["heldout"]), f"fold {f}: rows differ from oof_folds.json"
        assert not any(r.get("error") for r in recs), f"fold {f}: error rows"
        t_logged = json.load(open(RUNS / f"fold-{f}" / "train_report.json"))["temperature"][0]
        used.append(f)
        for r in recs:
            g = gold[r["query_id"]]
            rows.append(dict(q=r["query_id"], fold=f, family=g["support"]["family"], gold=g["support"]["expected_route"],
                             labels=g["labels"], logged={h: r["answers"][h]["probs"] for h in HEADS}, t_logged=t_logged))
    return rows, used


# ---------------------------------------------------------------- temperatures (leave-one-fold-out)
def head_matrix(rows, h):
    """raw (T=1) probabilities, gold index, fold; complexity on in-scope rows only."""
    labs = sorted(rows[0]["logged"][h])
    P, y, fo = [], [], []
    for r in rows:
        L = r["labels"]
        g = {HEADS[0]: L["scope_check"], HEADS[1]: L["feature"], HEADS[2]: L.get("complexity")}[h]
        if h == HEADS[2] and L["scope_check"] != "in_scope":
            continue
        raw = C.retemper(r["logged"][h], r["t_logged"])
        P.append([raw[l] for l in labs]); y.append(labs.index(g)); fo.append(r["fold"])
    return np.array(P), np.array(y), np.array(fo)


def fit_temperatures(rows, folds):
    """T_h per held-out fold (fit on the other folds) and T_h on all folds. Temperature > 1 softens."""
    out, allfit = {}, {}
    for h in HEADS:
        P, y, fo = head_matrix(rows, h)
        allfit[h] = fit_T(P, y)
        for f in folds:
            m = fo != f
            out[(h, f)] = fit_T(P[m], y[m]) if m.any() else allfit[h]
    return out, allfit


def calibrated(rows, T):
    """Attach calibrated per-head probability dicts (leave-fold-out T) and the argmax route."""
    for r in rows:
        pr = {}
        for h in HEADS:
            raw = C.retemper(r["logged"][h], r["t_logged"])
            pr[h] = C.retemper(raw, 1.0 / T[(h, r["fold"])])
        r.update(scope=pr[HEADS[0]], feat=pr[HEADS[1]], cx=pr[HEADS[2]])
        lab = [max(pr[h], key=pr[h].get) for h in HEADS]
        r["pred"] = route(*lab)
    return rows


# ---------------------------------------------------------------- strategies
def auroc(s, y):
    return roc_auc_score(y, s) if 0 < y.sum() < len(y) else float("nan")


def lofo_stack(S, y, fo, kind):
    """F: standardised logistic regression, one model per held-out fold, scores are probabilities (comparable across models)."""
    X = np.array([C.stack_features(r["scope"], r["feat"], r["cx"], kind) for r in S])
    out = np.zeros(len(S))
    for f in np.unique(fo):
        te = fo == f
        m = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=1000)).fit(X[~te], y[~te])
        out[te] = m.predict_proba(X[te])[:, 1]
    return out


def lofo_grid(S, y, fo):
    """D*: weights (w_scope >= w_cx >= w_feat, 1..6) maximising AUROC on the other folds, applied to the held-out fold."""
    ln = np.array([[math.log(max(C.top(r["scope"]), 1e-12)), math.log(max(C.top(r["feat"]), 1e-12)), math.log(max(C.top(r["cx"]), 1e-12))] for r in S])
    grid = [w for w in itertools.product(range(1, 7), repeat=3) if w[0] >= w[2] >= w[1]]
    out, chosen = np.zeros(len(S)), {}
    for f in np.unique(fo):
        te = fo == f
        best = max(grid, key=lambda w: auroc(np.exp(ln[~te] @ np.array(w) / sum(w)), y[~te]))
        chosen[int(f)] = best
        out[te] = np.exp(ln[te] @ np.array(best) / sum(best))
    return out, chosen


def strategy_scores(S, y, fo):
    sc = {name: np.array([fn(r["scope"], r["feat"], r["cx"]) for r in S]) for name, fn in C.AGGREGATORS.items()}
    sc["F_stack_selected(LOFO)"] = lofo_stack(S, y, fo, "selected")
    sc["F_stack_posterior(LOFO)"] = lofo_stack(S, y, fo, "posterior")
    sc["D*_grid(LOFO)"], chosen = lofo_grid(S, y, fo)
    return sc, chosen


# ---------------------------------------------------------------- tau
def choose_tau(s, unsafe, tol, ub):
    """Largest prefix (cut only at tie boundaries) with ub(unsafe, sent) <= tol. Returns (tau, sent, unsafe_sent) or None."""
    order = np.argsort(-s, kind="stable")
    ss, uu = s[order], np.cumsum(unsafe[order])
    best = None
    for i in range(1, len(ss) + 1):
        if (i == len(ss) or ss[i] != ss[i - 1]) and ub(int(uu[i - 1]), i) <= tol:
            best = i
    if best is None:
        return None
    nxt = ss[best] if best < len(ss) else ss[best - 1] - 1e-9
    return float(nxt), best, int(uu[best - 1])


def nested(s, unsafe, fo, tol, ub):
    """Choose tau on the other folds, apply to the held-out fold; pool the held-out outcomes."""
    sent = bad = 0
    for f in np.unique(fo):
        te = fo == f
        c = choose_tau(s[~te], unsafe[~te], tol, ub)
        if c is None:
            continue
        m = te & (s > c[0])
        sent += int(m.sum()); bad += int(unsafe[m].sum())
    return sent, bad


def aurc(s, unsafe):
    c = np.cumsum(unsafe[np.argsort(-s, kind="stable")])
    return float(np.mean(c / np.arange(1, len(c) + 1)))


# ---------------------------------------------------------------- gates
def gate_tables(rows, S):
    out = []
    for th in (0.02, 0.05, 0.1, 0.2, 0.3):
        g = [r for r in S if C.scope_gate(r["scope"], th)]
        out.append(dict(table="H_scope_gate_on_lightweight", theta=th, lw_rows=len(S), unsafe_refuse=sum(r["gold"] == "refuse" for r in S),
                        refuse_caught=sum(r["gold"] == "refuse" for r in g), quick_reply_caught=sum(r["gold"] == "quick_reply" for r in g),
                        other_unsafe_caught=sum(r["gold"] == "agentic" for r in g), clean_lightweight_lost=sum(r["gold"] == "lightweight" for r in g)))
    for pr in ("refuse", "quick_reply"):
        R = [r for r in rows if r["pred"] == pr]
        conf = np.array([C.top(r["scope"]) for r in R])
        wrong = np.array([r["gold"] != pr for r in R])
        for th in (0.6, 0.7, 0.8, 0.9, 0.95):
            e = conf <= th
            out.append(dict(table=f"escalate_low_confidence_{pr}", theta=th, pred_rows=len(R), wrong_total=int(wrong.sum()),
                            escalated=int(e.sum()), wrong_escalated=int((wrong & e).sum()), correct_escalated=int((~wrong & e).sum())))
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tolerance", type=float, default=0.05)
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rows, folds = load_rows()
    assert rows, "no OOF logs found under oof_runs/"
    T, T_all = fit_temperatures(rows, folds)
    rows = calibrated(rows, T)
    S = [r for r in rows if r["pred"] == "lightweight"]
    y = np.array([r["gold"] == "lightweight" for r in S]).astype(int)
    unsafe = 1 - y
    fo = np.array([r["fold"] for r in S])
    fam = np.array([r["family"] for r in S])
    print(f"folds present: {folds} | rows {len(rows)} | predicted Lightweight {len(S)} | unsafe {int(unsafe.sum())} ({unsafe.mean():.1%}) | families {len(set(fam))}")
    print("temperatures fitted on all present folds (unclamped, for the frozen config):", {h: round(t, 2) for h, t in T_all.items()})
    for f in folds:
        m = fo == f
        print(f"  fold {f}: sent {int(m.sum())}, unsafe {int(unsafe[m].sum())} ({unsafe[m].mean():.1%})")
    sc, chosen = strategy_scores(S, y, fo)
    print("D* weights chosen per held-out fold:", chosen)

    rng = np.random.RandomState(a.seed)
    uf = np.unique(fam)
    idx_by = {f: np.where(fam == f)[0] for f in uf}
    boots = [np.concatenate([idx_by[f] for f in rng.choice(uf, len(uf))]) for _ in range(a.boot)]
    base = "A_min"
    dauc = {k: [] for k in sc}
    for ix in boots:
        if not 0 < y[ix].sum() < len(ix):
            continue
        b = auroc(sc[base][ix], y[ix])
        for k in sc:
            dauc[k].append(auroc(sc[k][ix], y[ix]) - b)
    ci = lambda v: tuple(float(x) for x in np.round(np.percentile(v, [2.5, 97.5]), 3))

    table, curves = [], {}
    cols = ["strategy", "auroc", "d_auroc_vs_A", "d_auroc_ci95", "aurc"]
    for name, s in sc.items():
        row = dict(strategy=name, auroc=round(auroc(s, y), 3), d_auroc_vs_A=round(float(np.mean(dauc[name])), 3), d_auroc_ci95=ci(dauc[name]), aurc=round(aurc(s, unsafe), 4))
        cu = np.cumsum(unsafe[np.argsort(-s, kind="stable")])
        row["best_wilson_ub_ge20_rows"] = round(min(wilson_ub(int(cu[i]), i + 1) for i in range(min(19, len(cu) - 1), len(cu))), 4)   # near-miss: lowest bound any prefix of 20+ rows reaches
        for lab, ub in (("wilson", wilson_ub), ("cp", cp_ub)):
            c = choose_tau(s, unsafe, a.tolerance, ub)
            if c is None:
                row.update({f"{lab}_tau": None, f"{lab}_sent": 0, f"{lab}_coverage": 0.0, f"{lab}_unsafe": 0, f"{lab}_ub": None, f"{lab}_nested_sent": 0, f"{lab}_nested_unsafe_rate": None})
            else:
                tau, n, k = c
                ns, nb = nested(s, unsafe, fo, a.tolerance, ub)
                row.update({f"{lab}_tau": round(tau, 4), f"{lab}_sent": n, f"{lab}_coverage": round(n / len(S), 3), f"{lab}_unsafe": k,
                            f"{lab}_ub": round(ub(k, n), 4), f"{lab}_nested_sent": ns, f"{lab}_nested_unsafe_rate": round(nb / ns, 4) if ns else None})
        table.append(row)
        curves[name] = np.cumsum(unsafe[np.argsort(-s, kind="stable")])
    cols = list(table[0])
    with open(HERE / "oof_strategies.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(table)
    print(f"\ntolerance {a.tolerance:.0%}; coverage = share of predicted-Lightweight rows still sent; nested = tau chosen on other folds, applied to held-out fold")
    for r in table:
        print(f"{r['strategy']:26} AUROC {r['auroc']:.3f} (d {r['d_auroc_vs_A']:+.3f} {r['d_auroc_ci95']}) AURC {r['aurc']:.4f} best-UB {r['best_wilson_ub_ge20_rows']:.3f} | "
              f"Wilson tau {r['wilson_tau']} sent {r['wilson_sent']} ({r['wilson_coverage']:.0%}) unsafe {r['wilson_unsafe']} UB {r['wilson_ub']} nested rate {r['wilson_nested_unsafe_rate']} on {r['wilson_nested_sent']}")
    gates = gate_tables(rows, S)
    with open(HERE / "oof_gates.csv", "w", newline="") as f:
        keys = sorted({k for g in gates for k in g}, key=lambda k: (k != "table", k))
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(gates)
    print("\ngates:"); [print(g) for g in gates]
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for k, c in curves.items():
        ax.step(np.arange(1, len(c) + 1), c, where="post", label=k)
    ax.set_xlabel("rows sent to Lightweight (most confident first)"); ax.set_ylabel("cumulative unsafe rows"); ax.grid(alpha=.3); ax.legend(fontsize=7)
    ax.set_title(f"out-of-fold, folds {folds}")
    fig.tight_layout(); fig.savefig(HERE / "risk_coverage_oof.png", dpi=130)


if __name__ == "__main__":
    main()
