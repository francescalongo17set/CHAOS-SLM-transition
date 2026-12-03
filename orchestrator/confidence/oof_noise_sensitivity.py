"""What if some of the measured unsafe rows are label errors? (reads oof_runs and audit_list.csv; test never opened)

  .venv/bin/python oof_noise_sensitivity.py [--draws 300]

1. Literal: rows you marked gold_wrong in audit_list.csv count as safe (the model was right); everything else is unchanged.
2. What-if: a random share f of ALL unsafe sent rows is assumed to be label errors and counted as safe. This is NOT a result: the
   audited rows are the most confident ones and only 7 were judged, so the true share is unknown. It shows how much noise would
   be needed before 5% (or 7.5%) becomes certifiable. Temperatures, scores and tau selection are the same as oof_analysis.py.
"""
import argparse
import csv

import numpy as np

import oof_analysis as O


def certify(s, unsafe, tol):
    c = O.choose_tau(s, unsafe, tol, O.wilson_ub)
    return None if c is None else (c[0], c[1], c[2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", type=int, default=300)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rows, folds = O.load_rows()
    T, _ = O.fit_temperatures(rows, folds)
    rows = O.calibrated(rows, T)
    S = [r for r in rows if r["pred"] == "lightweight"]
    y = np.array([r["gold"] == "lightweight" for r in S]).astype(int)
    unsafe = 1 - y
    fo = np.array([r["fold"] for r in S])
    sc, _ = O.strategy_scores(S, y, fo)
    verdict = {r["query_id"]: r["verdict"].strip().lower() for r in csv.DictReader(open(O.HERE / "audit_list.csv", encoding="utf-8"))}
    flipped = unsafe.copy()
    for i, r in enumerate(S):
        if verdict.get(r["q"]) == "gold_wrong":
            flipped[i] = 0
    print(f"measured unsafe {int(unsafe.sum())}/{len(S)}; after your gold_wrong verdicts {int(flipped.sum())}")
    names = ("A_min", "D_wgeo_3:1:2")
    for tol in (0.05, 0.075):
        print(f"\n== tolerance {tol:.1%}: certified tau (Wilson 95%) on all folds pooled")
        for lab, u in (("as measured", unsafe), ("your verdicts applied", flipped)):
            for n in names:
                c = certify(sc[n], u, tol)
                print(f"  {lab:22} {n:14}", "not certifiable" if c is None else f"tau {c[0]:.4f} sent {c[1]} ({c[1]/len(S):.0%}) unsafe {c[2]}")
    rng = np.random.RandomState(a.seed)
    idx = np.where(unsafe == 1)[0]
    print(f"\nwhat-if: share f of the {len(idx)} unsafe rows are label errors ({a.draws} random draws each)")
    for tol in (0.05, 0.075):
        print(f"  tolerance {tol:.1%}: share of draws where a tau is certifiable / median coverage when it is")
        for f in (0.0, 0.1, 0.2, 0.3, 0.43):
            line = []
            for n in names:
                ok, cov = 0, []
                for _ in range(a.draws):
                    u = unsafe.copy()
                    u[rng.choice(idx, int(round(f * len(idx))), replace=False)] = 0
                    c = certify(sc[n], u, tol)
                    if c: ok += 1; cov.append(c[1] / len(S))
                line.append(f"{n}: {ok/a.draws:4.0%} / {np.median(cov):.0%}" if cov else f"{n}:   0% / -")
            print(f"    f={f:4.0%}  " + "   ".join(line))


if __name__ == "__main__":
    main()
