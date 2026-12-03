"""Step 4a: grouped, route-stratified 5-fold split of train+validation for out-of-fold Laya runs.

Groups = connected components (union-find) over the keys in KEYS, by default support.family only, which mirrors the
family-disjoint official splits. Joining on bundle_id and pair_id as well collapses train+validation into 9 components
(151 bundles span several families), so those two can straddle folds; the leakage is printed on every run.
Components are assigned greedily (largest first) to the fold with the smallest increase in deviation from the
per-fold route targets; ties are broken by a seeded shuffle. Reads gold only, writes oof_folds.json.

    python3 build_oof_folds.py [--k 5] [--seed 0] [--keys family]
"""
import argparse
import json
import random
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "data-generation/data/final_v2"
OUT = Path(__file__).parent / "oof_folds.json"
KEYS = ("family",)   # adding bundle_id/pair_id collapses train+validation into 9 components


def load(splits=("train", "validation")):
    rows = []
    for s in splits:
        for line in (GOLD / s / "router.jsonl").open():
            r = json.loads(line)
            r["_split"] = s
            rows.append(r)
    return rows


def components(rows):
    parent = list(range(len(rows)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for key in KEYS:
        first = {}
        for i, r in enumerate(rows):
            k = r["support"].get(key)
            if k is None:
                continue
            if k in first:
                parent[find(i)] = find(first[k])
            else:
                first[k] = i
    comps = {}
    for i in range(len(rows)):
        comps.setdefault(find(i), []).append(i)
    return list(comps.values())


def assign(rows, comps, k, seed):
    route = [r["support"]["expected_route"] for r in rows]
    total = Counter(route)
    rng = random.Random(seed)
    comps = comps[:]
    rng.shuffle(comps)
    comps.sort(key=len, reverse=True)                       # stable: shuffle only breaks ties
    folds = [[] for _ in range(k)]
    counts = [Counter() for _ in range(k)]
    size = [0] * k
    for c in comps:
        cc = Counter(route[i] for i in c)

        def cost(f):                                        # increase in squared relative deviation from the per-fold target
            def d(have, add, tgt):
                return ((have + add) / tgt - 1) ** 2 - (have / tgt - 1) ** 2
            return sum(d(counts[f][rt], n, total[rt] / k) for rt, n in cc.items()) + d(size[f], len(c), len(rows) / k)
        f = min(range(k), key=cost)
        folds[f].extend(c)
        counts[f].update(cc)
        size[f] += len(c)
    return folds, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--keys", default="family", help="comma-separated grouping keys")
    a = ap.parse_args()
    global KEYS
    KEYS = tuple(a.keys.split(","))
    rows = load()
    comps = components(rows)
    folds, counts = assign(rows, comps, a.k, a.seed)

    fold_of = {i: f for f, idx in enumerate(folds) for i in idx}
    assert len(fold_of) == len(rows)
    for key in ("family", "bundle_id", "pair_id"):      # leakage report; grouping keys must be 0
        seen = {}
        for i, r in enumerate(rows):
            v = r["support"].get(key)
            if v is not None:
                seen.setdefault(v, set()).add(fold_of[i])
        n = sum(len(f) > 1 for f in seen.values())
        assert key not in KEYS or n == 0, f"{key} straddles folds"
        print(f"{key}: {n} of {len(seen)} values straddle folds" + (" (grouping key)" if key in KEYS else ""))

    sizes = sorted((len(c) for c in comps), reverse=True)
    print(f"{len(rows)} rows (train+validation), {len(comps)} components, largest {sizes[:5]}")
    for f in range(a.k):
        print(f"fold {f}: n={len(folds[f])} {dict(sorted(counts[f].items()))}")
    out = {"k": a.k, "seed": a.seed, "grouping_keys": list(KEYS), "n_rows": len(rows),
           "folds": [{"fold": f, "heldout": [rows[i]["query_id"] for i in sorted(folds[f])]} for f in range(a.k)]}
    OUT.write_text(json.dumps(out, indent=1))
    print("wrote", OUT.name)


if __name__ == "__main__":
    main()
