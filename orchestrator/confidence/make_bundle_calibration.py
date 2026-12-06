"""Build the Kaggle Dataset folder that scores the router calibration set with the shipped Laya checkpoint.

  python make_bundle_calibration.py     # -> orchestrator/confidence/dist/laya-calibration-bundle/   (dist/ is not committed)

Layout (so every path the scripts use resolves unchanged):
  orchestrator/baselines/{common,laya,audit,requirements-common.txt,pytest.ini}   (imported, never edited)
  orchestrator/fine-tuning/laya/                                                 (run_ft_laya.py: verify_loaded, ft_identity)
  orchestrator/confidence/score_calibration.py
  evaluation/router_calibration/calibration.jsonl                                (verified rows only; refuses otherwise)
  data-generation/data/final_v2/{train,validation}/manifest.json                 (run_meta records their hashes)
No weights, no secrets, no test data. The weights come from the private Dataset `ft-laya`, attached as a second Input.
"""
import hashlib
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = HERE / "dist" / "laya-calibration-bundle"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "*.ipynb_checkpoints")


def main():
    cal = REPO / "evaluation" / "router_calibration" / "calibration.jsonl"
    rows = [json.loads(x) for x in cal.read_text(encoding="utf-8").splitlines() if x.strip()]
    bad = [r["query_id"] for r in rows if r["support"].get("verified") is not True]
    if bad:
        raise SystemExit(f"{len(bad)} rows are not verified ({bad[:5]}): build calibration.jsonl with convert.py after the review")
    if OUT.exists():
        shutil.rmtree(OUT)
    base, ft = REPO / "orchestrator" / "baselines", REPO / "orchestrator" / "fine-tuning"
    for d in ("common", "laya", "audit"):
        shutil.copytree(base / d, OUT / "orchestrator" / "baselines" / d, ignore=IGNORE)
    for f in ("requirements-common.txt", "pytest.ini"):
        shutil.copy2(base / f, OUT / "orchestrator" / "baselines" / f)
    shutil.copytree(ft / "laya", OUT / "orchestrator" / "fine-tuning" / "laya", ignore=IGNORE)
    (OUT / "orchestrator" / "confidence").mkdir(parents=True)
    shutil.copy2(HERE / "score_calibration.py", OUT / "orchestrator" / "confidence" / "score_calibration.py")
    (OUT / "evaluation" / "router_calibration").mkdir(parents=True)
    shutil.copy2(cal, OUT / "evaluation" / "router_calibration" / "calibration.jsonl")
    for split in ("train", "validation"):
        dst = OUT / "data-generation" / "data" / "final_v2" / split
        dst.mkdir(parents=True)
        shutil.copy2(REPO / "data-generation" / "data" / "final_v2" / split / "manifest.json", dst / "manifest.json")
    n = sum(1 for p in OUT.rglob("*") if p.is_file())
    mb = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1e6
    print(f"{OUT}: {n} files, {mb:.1f} MB; calibration.jsonl sha256 {hashlib.sha256(cal.read_bytes()).hexdigest()[:16]}")


if __name__ == "__main__":
    main()
