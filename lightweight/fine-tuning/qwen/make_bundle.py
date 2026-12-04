#!/usr/bin/env python3
"""Build the zip to upload to Kaggle as a private Dataset (no git clone on Kaggle).

Rebuilds the data with `common/build_data.py`, then packs the code and the data with the
repository layout kept, so the scripts find each other on Kaggle as they do here:

    lightweight-qwen-bundle.zip
      common/   prompt.py build_data.py evaluate.py score.py neighbors.py build_neighbors.py
      qwen/     train_qwen.py eval_qwen.py
      data/     train_retrieved.jsonl validation_retrieved.jsonl eval_validation.jsonl eval_test.jsonl
                eval_validation_neighbors.jsonl manifest.json

Usage, from the repository root:
    python lightweight/fine-tuning/qwen/make_bundle.py
Then upload `lightweight/fine-tuning/dist/lightweight-qwen-bundle.zip` to Kaggle
(Datasets -> New Dataset, private) and attach it to the notebook with "Add Input".
After any code change, upload a new version of the Dataset.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FT = HERE.parent
DIST = FT / "dist"
FILES = [
    "common/prompt.py", "common/build_data.py", "common/evaluate.py", "common/score.py",
    "common/neighbors.py", "common/build_neighbors.py",
    "qwen/train_qwen.py", "qwen/eval_qwen.py",
    "data/train_retrieved.jsonl", "data/validation_retrieved.jsonl",
    "data/eval_validation.jsonl", "data/eval_test.jsonl", "data/eval_validation_neighbors.jsonl",
    "data/manifest.json",
]


def main() -> None:
    subprocess.run([sys.executable, str(FT / "common" / "build_data.py")], check=True)
    subprocess.run([sys.executable, str(FT / "common" / "build_neighbors.py")], check=True)
    DIST.mkdir(exist_ok=True)
    archive = DIST / "lightweight-qwen-bundle.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            z.write(FT / name, name)
    print("Bundle:", archive)
    print("sha256:", hashlib.sha256(archive.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
