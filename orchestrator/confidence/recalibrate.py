"""Recalibrate the Laya confidence on the human-verified router calibration set (RESULTS.md section 9).

  python recalibrate.py --log runs/calibration/calibration.jsonl [--gold ../../evaluation/router_calibration/calibration.jsonl]
                        [--out recalibration]

What it does, in the order declared BEFORE looking at any result:
  1. Raw probabilities = undo the logged temperature (T=5, same as the frozen config).
  2. Temperatures: one per head, fitted by minimum NLL on the calibration rows (complexity on in-scope rows only).
  3. Weights: D = weighted geometric mean of the top-label probabilities. Grid FIXED IN ADVANCE: integer weights 1..6,
     w_scope >= w_complexity >= w_feature (the same grid as the out-of-fold study). Compared with the frozen 5:1:5 and with A_min.
  4. tau: the largest number of rows sent to Lightweight whose 95% upper bound on the unsafe rate is within tolerance, for BOTH the
     Wilson and the one-sided Clopper-Pearson interval (as oof_analysis.py). Tolerances 10%, 7.5%, 5%.
  5. Nested check: temperatures, weights and tau are chosen on four folds and applied to the fifth; the pooled held-out unsafe
     rate is the honest estimate. Folds are grouped by scenario (rows of one scenario never straddle folds).
  6. The frozen config (T 7.05/6.17/9.67, 5:1:5, tau 0.9205) is applied unchanged to the same rows as a reference.

Unit = rows whose argmax route is Lightweight ("sent set"). Unsafe = in the sent set but the gold route is not lightweight.
Convention: confidence > tau -> Lightweight, <= tau -> Agentic. Pure Python + numpy: no scipy, no scikit-learn.

Writes <out>/recalibration.json, <out>/recalibration.md and <out>/confidence_recalibrated.json (proposal only: it never touches
config/confidence.json). Reads no test data.
"""
import argparse
import itertools
import json
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GOLD_DEFAULT = ROOT / "evaluation" / "router_calibration" / "calibration.jsonl"
FROZEN = HERE / "config" / "confidence.json"
HEADS = ("scope_check", "feature_classification", "complexity_estimation")
SENS = {"ibip_screening", "client_drafting"}
T_LOGGED = 5.0
Z = 1.96
TOLERANCES = (0.10, 0.075, 0.05)
WEIGHT_GRID = [w for w in itertools.product(range(1, 7), repeat=3) if w[0] >= w[2] >= w[1]]   # (scope, feature, complexity)
FROZEN_WEIGHTS = (5, 1, 5)
N_FOLDS = 5


# ------------------------------------------------------------------ bounds
def wilson_ub(k, n, z=Z):
    if n == 0:
        return 1.0
    p = k / n
    return (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def _binom_cdf(k, n, p):
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def cp_ub(k, n, alpha=0.025):
    """One-sided Clopper-Pearson upper bound: the p with P(X <= k | p) = alpha (bisection, no scipy)."""
    if n == 0 or k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _binom_cdf(k, n, mid) > alpha else (lo, mid)
    return (lo + hi) / 2


def both_ub(k, n):
    return max(wilson_ub(k, n), cp_ub(k, n))


# ------------------------------------------------------------------ data
def route_of(scope, feature, complexity):
    if scope == "out_of_scope":
        return "refuse"
    if scope == "quick_reply":
        return "quick_reply"
    return "agentic" if feature in SENS or complexity == "complex" else "lightweight"


def retemper(p, factor):
    z = {k: factor * math.log(max(v, 1e-12)) for k, v in p.items()}
    m = max(z.values())
    e = {k: math.exp(v - m) for k, v in z.items()}
    s = sum(e.values())
    return {k: v / s for k, v in e.items()}


def load(log_path, gold_path):
    gold = {}
    for line in Path(gold_path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            gold[r["query_id"]] = r
    rows, bad = [], []
    for line in Path(log_path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        p = json.loads(line)
        g = gold.get(p["query_id"])
        if g is None:
            continue
        if p.get("error") or not p.get("answers"):
            bad.append(p["query_id"])
            continue
        L = g["labels"]
        sup = g["support"]
        rows.append({
            "id": p["query_id"],
            "raw": {h: retemper(p["answers"][h]["probs"], T_LOGGED) for h in HEADS},
            "gold": {"scope_check": L["scope_check"], "feature_classification": L["feature"], "complexity_estimation": L.get("complexity")},
            "gold_route": sup["expected_route"],
            "group": str(sup.get("family") or sup.get("scenario") or p["query_id"]),
        })
    missing = set(gold) - {r["id"] for r in rows} - set(bad)
    return rows, bad, sorted(missing)


def make_folds(rows, k=N_FOLDS):
    """Grouped folds: whole groups go to the currently smallest fold, largest group first (deterministic)."""
    groups = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    sizes = [0] * k
    for g in sorted(groups, key=lambda g: (-len(groups[g]), g)):
        f = min(range(k), key=lambda i: (sizes[i], i))
        for r in groups[g]:
            r["fold"] = f
        sizes[f] += len(groups[g])
    return sizes, len(groups)


# ------------------------------------------------------------------ temperature
def fit_T(rows, head):
    """Minimum-NLL temperature on raw probabilities: p ~ raw ** (1/T). T > 1 softens. Golden-section search on log T."""
    use = [r for r in rows if r["gold"][head] is not None and (head != HEADS[2] or r["gold"][HEADS[0]] == "in_scope")]
    if not use:
        return 1.0
    logs = [{k: math.log(max(v, 1e-12)) for k, v in r["raw"][head].items()} for r in use]
    gold = [r["gold"][head] for r in use]

    def nll(logT):
        f = math.exp(-logT)
        tot = 0.0
        for lg, y in zip(logs, gold):
            z = {k: f * v for k, v in lg.items()}
            m = max(z.values())
            tot -= z[y] - (m + math.log(sum(math.exp(v - m) for v in z.values())))
        return tot / len(use)

    lo, hi, phi = math.log(0.2), math.log(60.0), (math.sqrt(5) - 1) / 2
    a, b = hi - phi * (hi - lo), lo + phi * (hi - lo)
    fa, fb = nll(a), nll(b)
    for _ in range(60):
        if fa < fb:
            hi, b, fb = b, a, fa
            a = hi - phi * (hi - lo)
            fa = nll(a)
        else:
            lo, a, fa = a, b, fb
            b = lo + phi * (hi - lo)
            fb = nll(b)
    return math.exp((lo + hi) / 2)


def apply_T(rows, T):
    """Attach calibrated top probabilities, argmax labels, predicted route and the unsafe flag."""
    for r in rows:
        cal = {h: retemper(r["raw"][h], 1.0 / T[h]) for h in HEADS}
        r["top"] = [max(cal[h].values()) for h in HEADS]
        r["lab"] = [max(cal[h], key=cal[h].get) for h in HEADS]
        r["pred"] = route_of(*r["lab"])
        r["sent_set"] = r["pred"] == "lightweight"
        r["unsafe"] = r["sent_set"] and r["gold_route"] != "lightweight"


def score(rows, w):
    if w == "min":
        return np.array([min(r["top"]) for r in rows])
    return np.array([math.exp(sum(wi * math.log(max(t, 1e-12)) for wi, t in zip(w, r["top"])) / sum(w)) for r in rows])


def auroc(s, y):
    """P(safe row scores above unsafe row); ties count half. y = 1 for unsafe."""
    pos, neg = s[y == 0], s[y == 1]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    order = np.argsort(np.concatenate([pos, neg]), kind="stable")
    allv = np.concatenate([pos, neg])[order]
    ranks = np.empty(len(allv))
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1] == allv[i]:
            j += 1
        ranks[i:j + 1] = (i + j) / 2 + 1
        i = j + 1
    rk = np.empty(len(allv))
    rk[order] = ranks
    return float((rk[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def choose_tau(s, unsafe, tol, ub=both_ub):
    """Largest prefix (cut only at tie boundaries) whose upper bound is <= tol. Returns (tau, sent, unsafe_sent) or None."""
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


def best_weights(rows):
    """Grid weights with the highest AUROC (safe vs unsafe) on the sent set. Ties: the weights closest to 5:1:5, then the smaller tuple."""
    S = [r for r in rows if r["sent_set"]]
    y = np.array([r["unsafe"] for r in S], dtype=int)
    best, best_key = None, None
    for w in WEIGHT_GRID:
        a = auroc(score(S, w), y)
        key = (-(a if a == a else 0.0), sum(abs(x - f) for x, f in zip(w, FROZEN_WEIGHTS)), w)
        if best_key is None or key < best_key:
            best, best_key = w, key
    return best


# ------------------------------------------------------------------ nested check
def nested(rows, strategy, tol):
    """strategy: 'min' | 'frozen' (5:1:5) | 'fitted' (grid weights). T (and weights) chosen on the other folds."""
    sent = bad = skipped = 0
    for f in range(N_FOLDS):
        tr, te = [r for r in rows if r["fold"] != f], [r for r in rows if r["fold"] == f]
        if not te:
            continue
        T = {h: fit_T(tr, h) for h in HEADS}
        apply_T(tr, T)
        apply_T(te, T)
        w = "min" if strategy == "min" else FROZEN_WEIGHTS if strategy == "frozen" else best_weights(tr)
        S = [r for r in tr if r["sent_set"]]
        c = choose_tau(score(S, w), np.array([r["unsafe"] for r in S], dtype=int), tol)
        if c is None:
            skipped += 1
            continue
        for r, s in zip((x for x in te if x["sent_set"]), score([x for x in te if x["sent_set"]], w)):
            if s > c[0]:
                sent += 1
                bad += r["unsafe"]
    return {"sent": sent, "unsafe": bad, "rate": round(bad / sent, 4) if sent else None, "folds_without_tau": skipped}


# ------------------------------------------------------------------ main
def run(rows):
    n = len(rows)
    sizes, n_groups = make_folds(rows)
    T = {h: fit_T(rows, h) for h in HEADS}
    apply_T(rows, T)
    sent_set = [r for r in rows if r["sent_set"]]
    y = np.array([r["unsafe"] for r in sent_set], dtype=int)

    head_acc = {}
    for h in HEADS:
        use = [r for r in rows if r["gold"][h] is not None and (h != HEADS[2] or r["gold"][HEADS[0]] == "in_scope")]
        i = HEADS.index(h)
        head_acc[h] = round(sum(r["lab"][i] == r["gold"][h] for r in use) / len(use), 4)
    by_gold = {}
    for r in sent_set:
        if r["unsafe"]:
            by_gold[r["gold_route"]] = by_gold.get(r["gold_route"], 0) + 1

    fitted_w = best_weights(rows)
    strategies = {"A_min": "min", "D_5:1:5 (frozen weights)": FROZEN_WEIGHTS, f"D*_grid {fitted_w[0]}:{fitted_w[1]}:{fitted_w[2]}": fitted_w}
    kinds = {"A_min": "min", "D_5:1:5 (frozen weights)": "frozen"}
    kinds[f"D*_grid {fitted_w[0]}:{fitted_w[1]}:{fitted_w[2]}"] = "fitted"
    res = {}
    for name, w in strategies.items():
        apply_T(rows, T)                       # nested() re-tempers the rows: restore the all-data temperatures first
        s = score(sent_set, w)
        entry = {"weights": w if w != "min" else None, "auroc": round(auroc(s, y), 4), "tolerances": {}}
        for tol in TOLERANCES:
            c = choose_tau(s, y, tol)
            nest = nested(rows, kinds[name], tol)
            entry["tolerances"][str(tol)] = (
                {"certifiable": False, "nested": nest} if c is None else
                {"certifiable": True, "tau": round(c[0], 4), "sent": c[1], "unsafe": c[2], "coverage_of_sent_set": round(c[1] / len(sent_set), 3),
                 "wilson_ub": round(wilson_ub(c[2], c[1]), 4), "cp_ub": round(cp_ub(c[2], c[1]), 4), "nested": nest})
        res[name] = entry

    fz = json.loads(FROZEN.read_text()) if FROZEN.exists() else None
    reference = None
    if fz:
        Tz = fz["temperatures"]
        Tz = {HEADS[0]: Tz["scope_check"], HEADS[1]: Tz["feature_classification"], HEADS[2]: Tz["complexity_estimation"]}
        saved = [(r["top"], r["lab"], r["pred"], r["sent_set"], r["unsafe"]) for r in rows]
        apply_T(rows, Tz)
        S = [r for r in rows if r["sent_set"]]
        sD = score(S, tuple(fz["weights"].values()))
        tau = fz["tau_D"]["tau"]
        sent = [r for r, v in zip(S, sD) if v > tau]
        reference = {"temperatures": Tz, "tau": tau, "sent_set": len(S), "sent": len(sent), "unsafe": sum(r["unsafe"] for r in sent),
                     "unsafe_rate": round(sum(r["unsafe"] for r in sent) / len(sent), 4) if sent else None,
                     "wilson_ub": round(wilson_ub(sum(r["unsafe"] for r in sent), len(sent)), 4)}
        for r, v in zip(rows, saved):
            r["top"], r["lab"], r["pred"], r["sent_set"], r["unsafe"] = v
    return {"n_rows": n, "n_groups": n_groups, "fold_sizes": sizes, "temperatures": {h: round(t, 4) for h, t in T.items()},
            "head_accuracy_argmax": head_acc, "sent_set": len(sent_set), "unsafe_in_sent_set": int(y.sum()),
            "unsafe_by_gold_route": by_gold, "strategies": res, "frozen_config_on_these_rows": reference,
            "weight_grid": {"range": "1..6", "order": "scope >= complexity >= feature", "size": len(WEIGHT_GRID)}}


def markdown(r):
    L = ["# Router recalibration", "",
         f"{r['n_rows']} verified rows, {r['n_groups']} scenario groups, fold sizes {r['fold_sizes']}.",
         f"Argmax routes to Lightweight: **{r['sent_set']}** rows, of which **{r['unsafe_in_sent_set']}** unsafe "
         f"({round(100 * r['unsafe_in_sent_set'] / max(r['sent_set'], 1), 1)}%) before any tau. Unsafe by gold route: {r['unsafe_by_gold_route']}.", "",
         f"Temperatures fitted on these rows (scope, feature, complexity): {list(r['temperatures'].values())} (frozen config: 7.05, 6.17, 9.67). "
         f"Head accuracy (argmax): {r['head_accuracy_argmax']}.", ""]
    fz = r["frozen_config_on_these_rows"]
    if fz:
        L += [f"**Frozen config on these rows:** tau {fz['tau']} sends {fz['sent']} of {fz['sent_set']}, {fz['unsafe']} unsafe "
              f"({fz['unsafe_rate']}), Wilson upper bound {fz['wilson_ub']}.", ""]
    L += ["| Formula | AUROC | Tolerance | tau | Sent | Unsafe | Wilson UB | CP UB | Nested rate (rows) |", "|---|---|---|---|---|---|---|---|---|"]
    for name, e in r["strategies"].items():
        for tol, t in e["tolerances"].items():
            nest = t["nested"]
            ns = f"{nest['rate']} ({nest['sent']})" if nest["rate"] is not None else "n/a"
            if t["certifiable"]:
                L.append(f"| {name} | {e['auroc']} | {tol} | {t['tau']} | {t['sent']} | {t['unsafe']} | {t['wilson_ub']} | {t['cp_ub']} | {ns} |")
            else:
                L.append(f"| {name} | {e['auroc']} | {tol} | not certifiable | | | | | {ns} |")
    L += ["", "Reading guide: a tolerance is supported only if tau exists AND the nested rate is also within it. "
          "Weights come from a fixed grid; the AUROC gain over A_min is not a significance test. "
          "Labels are human-reviewed but still synthetic questions: trust rankings more than absolute levels."]
    return "\n".join(L) + "\n"


def proposal(r, tol="0.1"):
    name = next((n for n in r["strategies"] if n.startswith("D*")), None)
    e = r["strategies"][name]
    t = e["tolerances"][tol]
    return {"status": "PROPOSAL from the calibration set. Not frozen: compare with the frozen config and decide as a team.",
            "tolerance": float(tol), "bound": "Wilson and Clopper-Pearson 95% upper bound, both within tolerance",
            "temperatures": r["temperatures"], "logged_temperature": T_LOGGED, "formula": "D_wgeo",
            "weights": dict(zip(HEADS, e["weights"])), "tau_D": t if t["certifiable"] else None,
            "baseline": {"formula": "A_min", **{k: v for k, v in r["strategies"]["A_min"]["tolerances"][tol].items()}}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True, help="calibration.jsonl written by score_calibration.py")
    ap.add_argument("--gold", default=str(GOLD_DEFAULT))
    ap.add_argument("--out", default=str(HERE / "recalibration"))
    a = ap.parse_args()
    rows, bad, missing = load(a.log, a.gold)
    if bad or missing:
        raise SystemExit(f"{len(bad)} error rows in the log {bad[:5]}, {len(missing)} gold rows without a log row {missing[:5]}: fix the scoring run first")
    r = run(rows)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "recalibration.json").write_text(json.dumps(r, indent=1, ensure_ascii=False))
    (out / "recalibration.md").write_text(markdown(r), encoding="utf-8")
    (out / "confidence_recalibrated.json").write_text(json.dumps(proposal(r), indent=1, ensure_ascii=False))
    print(markdown(r))
    print("written to", out)


if __name__ == "__main__":
    main()
