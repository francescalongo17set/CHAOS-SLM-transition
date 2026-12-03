"""Step 2: calibration prerequisites (offline, from saved logs). Fit on VALIDATION only; report on validation and test.
Raw probs = softmax(5 * log p_logged) (the logs are shipped with the 'choice' temperature 5.0 on all three heads).
Writes calibration_results.csv and calibration_temperatures.json next to this file."""
import csv, json, math
import numpy as np
from sanity_check import load, raw, HEADS, ece

HERE = __import__("pathlib").Path(__file__).parent
OPT = {h: None for h in HEADS}


def table(split):
    """Per head: raw prob matrix (n, K), label list, gold index (-1 if head not scored), in-scope mask for complexity."""
    pred, gold = load(split); out = {}
    for h in HEADS:
        labs = sorted(next(iter(pred.values()))["answers"][h]["probs"])
        P, y = [], []
        for q, p in pred.items():
            L = gold[q]["labels"]
            g = {"scope_check": L["scope_check"], "feature_classification": L["feature"], "complexity_estimation": L.get("complexity")}[h]
            if h == HEADS[2] and L["scope_check"] != "in_scope": continue   # complexity: in-scope rows only
            r = raw(p["answers"][h]["probs"]); P.append([r[l] for l in labs]); y.append(labs.index(g))
        out[h] = (np.array(P), np.array(y), labs)
    return out


def scale(P, T):
    z = T * np.log(np.clip(P, 1e-12, 1)); z -= z.max(1, keepdims=True); e = np.exp(z); return e / e.sum(1, keepdims=True)  # T = 1/temperature


def nll(P, y): return -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1)).mean()
def brier(P, y): Y = np.eye(P.shape[1])[y]; return ((P - Y) ** 2).sum(1).mean()
def metrics(P, y):
    c = P.max(1); ok = (P.argmax(1) == y).astype(int); return dict(acc=ok.mean(), conf=c.mean(), ece=ece(c.tolist(), ok.tolist()), brier=brier(P, y), nll=nll(P, y))


def fit_T(P, y, lo=0.2, hi=20.0):
    """Temperature T>1 softens. Min NLL over a fine log grid (no clamp unless lo/hi given)."""
    grid = np.exp(np.linspace(math.log(lo), math.log(hi), 800)); return float(min(grid, key=lambda T: nll(scale(P, 1 / T), y)))


def main():
    val, test = table("validation"), table("test"); rows, temps = [], {}
    for h in HEADS:
        (Pv, yv, labs), (Pt, yt, _) = val[h], test[h]
        T = fit_T(Pv, yv); temps[h] = round(T, 3)
        variants = {"raw": (Pv, Pt), "shipped_T5": (scale(Pv, 1 / 5.0), scale(Pt, 1 / 5.0)), f"val_fit_T{T:.2f}": (scale(Pv, 1 / T), scale(Pt, 1 / T))}
        if h == HEADS[2]:  # Platt on the in-scope binary: P(complex)
            ic = labs.index("complex")
            from sklearn.linear_model import LogisticRegression
            from sklearn.isotonic import IsotonicRegression
            def fx(P): return np.log(np.clip(P[:, ic], 1e-6, 1 - 1e-6) / np.clip(1 - P[:, ic], 1e-6, 1))[:, None]
            lr = LogisticRegression(C=1e6).fit(fx(Pv), (yv == ic).astype(int))
            iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(Pv[:, ic], (yv == ic).astype(int))
            def two(p): return np.stack([1 - p, p], 1)[:, [0, 1] if ic == 1 else [1, 0]]
            variants["platt"] = (two(lr.predict_proba(fx(Pv))[:, 1]), two(lr.predict_proba(fx(Pt))[:, 1]))
            variants["isotonic(in-sample on val)"] = (two(iso.predict(Pv[:, ic])), two(iso.predict(Pt[:, ic])))
        for name, (A, B) in variants.items():
            assert (A.argmax(1) == Pv.argmax(1)).all() or name.startswith(("platt", "iso")), name   # temperature must not move argmax
            for split, M, yy in (("validation", A, yv), ("test", B, yt)):
                rows.append(dict(head=h, variant=name, split=split, n=len(yy), **{k: round(v, 4) for k, v in metrics(M, yy).items()}))
    with open(HERE / "calibration_results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    json.dump({"fit_on": "validation", "temperature_unclamped_val_fit": temps, "shipped": {"choice": 5.0, "note": "fitted 5.62 on train-calibration, clamped to 5.0"}}, open(HERE / "calibration_temperatures.json", "w"), indent=1)
    for r in rows: print(f"{r['head'][:10]:10} {r['variant']:28} {r['split']:10} n={r['n']:3} acc={r['acc']:.3f} conf={r['conf']:.3f} ECE={r['ece']:.3f} brier={r['brier']:.3f} nll={r['nll']:.3f}")
    print("val-fit temperatures (unclamped):", temps)


if __name__ == "__main__": main()
