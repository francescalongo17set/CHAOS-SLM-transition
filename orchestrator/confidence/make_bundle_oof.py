"""Build the Kaggle Dataset folder for the out-of-fold Laya runs (pattern of fine-tuning/laya/make_bundle_laya.py).

  python make_bundle_oof.py          # -> orchestrator/confidence/dist/laya-oof-bundle/   (dist/ is not committed)

Repo layout, so every path the scripts use resolves unchanged:
  orchestrator/baselines/{common,laya,audit,requirements-common.txt,pytest.ini}   (imported, never edited)
  orchestrator/fine-tuning/{common,laya}                                          (train_laya.py, run_ft_laya.py, build_data.py, split.py)
  orchestrator/confidence/{oof_laya.py,oof_folds.json,test_oof_laya.py,oof_diagnose.py}
  data-generation/data/final_v2/{train,validation,test}/{router.jsonl,manifest.json}
Upload as a PRIVATE Kaggle Dataset. The test split rides along only because baselines' loader needs its manifest; the OOF code
never reads test rows. No weights, no secrets.
"""
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = HERE / "dist" / "laya-oof-bundle"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "*.ipynb_checkpoints")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    base, ft = REPO / "orchestrator" / "baselines", REPO / "orchestrator" / "fine-tuning"
    ob, of, oc = (OUT / "orchestrator" / n for n in ("baselines", "fine-tuning", "confidence"))
    for d in ("common", "laya", "audit"):
        shutil.copytree(base / d, ob / d, ignore=IGNORE)
    for f in ("requirements-common.txt", "pytest.ini"):
        shutil.copy2(base / f, ob / f)
    for d in ("common", "laya"):
        shutil.copytree(ft / d, of / d, ignore=IGNORE)
    oc.mkdir(parents=True)
    for f in ("oof_laya.py", "oof_folds.json", "test_oof_laya.py", "oof_diagnose.py"):
        shutil.copy2(HERE / f, oc / f)
    for split in ("train", "validation", "test"):
        dst = OUT / "data-generation" / "data" / "final_v2" / split
        dst.mkdir(parents=True)
        for f in ("router.jsonl", "manifest.json"):
            shutil.copy2(REPO / "data-generation" / "data" / "final_v2" / split / f, dst / f)
    n = sum(1 for p in OUT.rglob("*") if p.is_file())
    mb = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1e6
    print(f"{OUT}: {n} files, {mb:.1f} MB")


if __name__ == "__main__":
    main()
