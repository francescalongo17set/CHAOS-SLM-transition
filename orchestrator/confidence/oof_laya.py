"""Step 4b: train one Laya model per out-of-fold fold and score its held-out rows.

  python oof_laya.py prepare --fold 0 --out runs/oof          # data only, runs anywhere (no GPU, no laya)
  python oof_laya.py run     --fold 0 --out runs/oof          # prepare + train + score (Kaggle T4, about 15 min per fold)
  python oof_laya.py run     --fold all --out runs/oof        # folds 0..4; finished folds are skipped

Recipe = `laya-ft-multilingual-a`: train_laya.py unchanged (CONFIG: 4 epochs, seed 0, same learning rates). Differences, all
on purpose:
  * train rows  = train+validation minus the fold's held-out rows (family-disjoint, see build_oof_folds.py), minus a
                  10% group-disjoint calibration part (build_data's `calibration_split`, used only to fit temperatures);
  * development = that calibration part (the original run used validation). It is only used for the sanity floor;
  * epoch       = fixed at 4, not selected: the held-out fold is never read before scoring, so it cannot leak into the choice.
Scoring reuses the round-1 harness (`run_split`, same predict() path, same log schema) with split name "oof".

Output per fold: <out>/fold-K/{data/, checkpoint/, train_report.json, epochs.jsonl, oof.jsonl, run.json, oof_note.json}.
Nothing outside <out> is written. Gold files are only read.
"""
import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FT = ROOT / "orchestrator" / "fine-tuning"
FOLDS_FILE = HERE / "oof_folds.json"
EPOCHS = 4
sys.path[:0] = [str(ROOT), str(FT / "common"), str(FT / "laya")]

from orchestrator.baselines.common import data                          # noqa: E402
from orchestrator.baselines.common.questions import QuestionConfig      # noqa: E402
import build_data                                                       # noqa: E402  (fine-tuning/common)
import split as split_mod                                               # noqa: E402  (fine-tuning/common)


def load_folds():
    f = json.loads(FOLDS_FILE.read_text())
    return {x["fold"]: x["heldout"] for x in f["folds"]}, f


def all_rows():
    return data.load_split("train") + data.load_split("validation")


def prepare(fold, out):
    """Write train/calibration/development.jsonl (laya format) and heldout ids for one fold. Returns counts."""
    folds, meta = load_folds()
    held = set(folds[fold])
    rows = all_rows()
    assert len(rows) == meta["n_rows"], "gold data changed since oof_folds.json was built: rebuild the folds"
    by_id = {r.query_id: r for r in rows}
    assert held <= set(by_id)
    pool = [r for r in rows if r.query_id not in held]
    train_ids, calib_ids = split_mod.calibration_split(pool, seed=build_data.SEED)
    pool_by_id = {r.query_id: r for r in pool}
    parts = {"train": [pool_by_id[i] for i in train_ids],
             "calibration": [pool_by_id[i] for i in calib_ids],
             "development": [pool_by_id[i] for i in calib_ids]}
    ids = {k: {r.query_id for r in v} for k, v in parts.items()}
    assert not (ids["train"] & ids["calibration"]) and not (held & (ids["train"] | ids["calibration"]))
    fam = {k: {r.support["family"] for r in v} for k, v in parts.items()}
    assert not (fam["train"] & {by_id[i].support["family"] for i in held}) or meta["grouping_keys"] != ["family"], \
        "a held-out family also appears in training"
    qc = QuestionConfig()
    d = Path(out) / f"fold-{fold}" / "data"
    for name, rs in parts.items():
        build_data.write_jsonl(d / f"{name}.jsonl", [build_data.to_laya_record(e) for e in build_data.build_examples(rs, qc)])
    counts = {**{k: len(v) for k, v in parts.items()}, "heldout": len(held),
              "route_counts": {k: split_mod.route_counts(v) for k, v in parts.items()}}
    counts["route_counts"]["heldout"] = split_mod.route_counts([by_id[i] for i in folds[fold]])
    (d.parent / "oof_note.json").write_text(json.dumps(
        {"fold": fold, "recipe": "laya-ft-multilingual-a, epoch fixed at 4, development = calibration part",
         "grouping_keys": meta["grouping_keys"], "folds_seed": meta["seed"], "counts": counts}, indent=1))
    print(f"fold {fold}: {json.dumps({k: v for k, v in counts.items() if k != 'route_counts'})}")
    return counts


def _import(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def train(fold, out):
    import train_laya
    assert train_laya.CONFIG["epochs"] == EPOCHS and train_laya.CONFIG["seed"] == 0, "recipe differs from laya-ft-multilingual-a"
    run = Path(out) / f"fold-{fold}"
    if (run / "train_report.json").exists():
        print(f"fold {fold}: already trained, skipping")
        return
    # Fixed epoch: the development part is not held-out data, but choosing by it would still differ from the fixed recipe.
    train_laya.select_epoch = lambda history: next(h for h in history if h["epoch"] == EPOCHS)
    argv = sys.argv
    sys.argv = ["train_laya.py", "--data-dir", str(run / "data"), "--out", str(run)]
    try:
        rc = train_laya.main()
    finally:
        sys.argv = argv
    if rc:
        raise SystemExit(f"fold {fold}: train_laya.py returned {rc} (3 = sanity floor failed, 2 = blocked): stop and report")


def score(fold, out):
    import laya
    run = Path(out) / f"fold-{fold}"
    log_path = run / "oof.jsonl"
    folds, _ = load_folds()
    rows_by_id = {r.query_id: r for r in all_rows()}
    rows = [rows_by_id[i] for i in folds[fold]]
    rft = _import(FT / "laya" / "run_ft_laya.py", "run_ft_laya")
    R = rft.load_baseline_runner()
    from orchestrator.baselines.common.tokens import RefTokenizer
    ck = run / "checkpoint"
    t0 = time.perf_counter()
    agent = laya.load(str(ck.resolve()), device=None)
    load_s = time.perf_counter() - t0
    rft.verify_loaded(agent, ck)
    qcfg, ref = QuestionConfig(), RefTokenizer()
    sha = rft.sha256(ck / "model.safetensors")
    meta = R.run_meta(agent, sha, load_s, 0, qcfg, ["train", "validation"], f"laya-oof-fold-{fold}")
    meta["model_id"], meta["model_revision"] = rft.ft_identity(run / "train_report.json", sha, f"laya-oof-fold-{fold}")
    (run / "run.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    R.run_split(agent, qcfg, ref, meta, "oof", rows, run)
    recs = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
    got = {r["query_id"] for r in recs}
    errors = sum(1 for r in recs if r.get("error"))
    missing = set(folds[fold]) - got
    print(f"fold {fold}: scored {len(got)}/{len(folds[fold])} rows, {errors} error rows, weights {sha[:12]}")
    if missing or errors:
        raise SystemExit(f"fold {fold}: {len(missing)} rows missing, {errors} error rows: stop and report")


def fold_done(fold, out):
    run = Path(out) / f"fold-{fold}"
    folds, _ = load_folds()
    log = run / "oof.jsonl"
    return log.exists() and sum(1 for line in log.read_text().splitlines() if line.strip()) == len(folds[fold])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "train", "score", "run"])
    ap.add_argument("--fold", required=True, help="0..k-1, a comma list such as 2,3,4, or 'all'")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    folds, meta = load_folds()
    todo = list(folds) if a.fold == "all" else [int(x) for x in a.fold.split(",")]
    failed = {}
    for f in todo:
        if a.cmd == "run" and fold_done(f, a.out):
            print(f"fold {f}: finished, skipping")
            continue
        try:                      # one blocked fold (collapse guard, sanity floor, missing rows) must not waste the others
            if a.cmd in ("prepare", "run"):
                prepare(f, a.out)
            if a.cmd in ("train", "run"):
                train(f, a.out)
            if a.cmd in ("score", "run"):
                score(f, a.out)
        except (SystemExit, Exception) as e:    # noqa: BLE001  recorded and reported below, never swallowed
            failed[f] = f"{type(e).__name__}: {e}"
            (Path(a.out) / f"fold-{f}").mkdir(parents=True, exist_ok=True)
            (Path(a.out) / f"fold-{f}" / "BLOCKED.txt").write_text(failed[f] + "\n")
            print(f"fold {f}: BLOCKED, continuing with the next fold: {failed[f]}", flush=True)
    if failed:
        print("FAILED FOLDS:", json.dumps(failed, indent=1))
        sys.exit(1)


if __name__ == "__main__":
    main()
