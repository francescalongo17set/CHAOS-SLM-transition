#!/usr/bin/env python3
"""Shared data step of the answer writer: dataset v2 QA -> training pairs and test inputs.

Reads `data-generation/data/final_v2/{train,validation,test}/qa.jsonl` and writes to
`lightweight/fine-tuning/data/` (git-ignored, only `manifest.json` is committed):

- `train.jsonl`                 run A: 746 pairs, the exact rows the saved Qwen LoRA saw (gold chunks only)
- `train_retrieved.jsonl`       run B: 753 pairs with the 5 retrieved chunks, as at test time
- `validation_retrieved.jsonl`  run B: 133 pairs, for the validation loss during training
- `eval_validation.jsonl`       150 validation inputs with the prompt (generation check)
- `eval_test.jsonl`             493 test inputs with the prompt, as used in the Kaggle evaluation
- `manifest.json`               counts and sha256 of the inputs and outputs

Run A training rows (842 train QA -> 746):
1. drop answerable rows whose gold chunks were not all retrieved in the top 5 (89 multi_fact);
2. evidence = the gold chunks only, in retrieval order; absent rows get the first 2 chunks;
3. drop the 7 rows listed in `qwen/excluded_ids.json`: longer than 1536 tokens with the
   Qwen3.5-4B tokenizer (measured in the training notebook, which needs the tokenizer);
4. completion = the gold `target` ({risposta, fonte, chunk_ids}) as JSON.

Test inputs keep all 5 retrieved chunks: run A is trained on clean evidence and
tested on real retrieval (a known limit, see the handbook).

Run B training rows use the same evidence as the test and the pipeline: all 5 retrieved
chunks in rank order, evaluation prompt form. Answerable rows whose gold chunks were not all
retrieved are still dropped (their gold `chunk_ids` would point outside the evidence).
Rows too long for the model are dropped in `qwen/train_qwen.py`, which has the tokenizer.
Run B rows carry a `qa_id` column so the dropped rows can be listed.

Usage, from the repository root:
    python lightweight/fine-tuning/common/build_data.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from prompt import build_prompt  # noqa: E402

REPO = HERE.parents[2]
QA_DIR = REPO / "data-generation" / "data" / "final_v2"
OUT_DIR = HERE.parent / "data"
EXCLUDED_IDS = HERE.parent / "qwen" / "excluded_ids.json"


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def training_evidence(qa: dict) -> list[dict] | None:
    """Evidence shown in training, or None when the row is not used."""
    support = qa["support"]
    evidence = qa["evidence_record"]
    if support["expected_behavior"] == "absent":
        return evidence[:2]
    if not support.get("retrieval_all_gold"):
        return None
    gold = set(map(str, support.get("gold_chunk_ids") or []))
    selected = [c for c in evidence if str(c["chunk_id"]) in gold]
    if not gold or {str(c["chunk_id"]) for c in selected} != gold:
        return None
    return selected


def build_training_pairs(train_qa: list[dict], excluded_ids: set[str]) -> list[dict]:
    """Run A: gold chunks only (the rows of the saved adapter)."""
    rows = []
    for qa in train_qa:
        chunks = training_evidence(qa)
        if chunks is None or qa["qa_id"] in excluded_ids:
            continue
        rows.append({
            "prompt": [{"role": "user", "content": build_prompt(qa["question"], chunks, training=True)}],
            "completion": [{"role": "assistant", "content": json.dumps(qa["target"], ensure_ascii=False)}],
        })
    return rows


def build_retrieved_pairs(qa_rows: list[dict]) -> list[dict]:
    """Run B: the 5 retrieved chunks, as at test time and in the pipeline."""
    rows = []
    for qa in qa_rows:
        support = qa["support"]
        if support["expected_behavior"] == "answer" and not support.get("retrieval_all_gold"):
            continue
        rows.append({
            "qa_id": qa["qa_id"],
            "prompt": [{"role": "user", "content": build_prompt(qa["question"], qa["evidence_record"])}],
            "completion": [{"role": "assistant", "content": json.dumps(qa["target"], ensure_ascii=False)}],
        })
    return rows


def build_eval_record(qa: dict) -> dict:
    support = qa["support"]
    return {
        "qa_id": qa["qa_id"],
        "question": qa["question"],
        "prompt": build_prompt(qa["question"], qa["evidence_record"]),
        "expected_behavior": support["expected_behavior"],
        "question_type": support["question_type"],
        "gold_fully_retrieved": (
            True if support["expected_behavior"] == "absent"
            else bool(support.get("retrieval_all_gold", False))
        ),
        "target": qa["target"],
        "support": support,
        "evidence_record": qa["evidence_record"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    train_qa = read_jsonl(QA_DIR / "train" / "qa.jsonl")
    validation_qa = read_jsonl(QA_DIR / "validation" / "qa.jsonl")
    test_qa = read_jsonl(QA_DIR / "test" / "qa.jsonl")
    excluded = set(json.loads(EXCLUDED_IDS.read_text(encoding="utf-8")))

    outputs = {
        "train.jsonl": build_training_pairs(train_qa, excluded),
        "train_retrieved.jsonl": build_retrieved_pairs(train_qa),
        "validation_retrieved.jsonl": build_retrieved_pairs(validation_qa),
        "eval_validation.jsonl": [build_eval_record(qa) for qa in validation_qa],
        "eval_test.jsonl": [build_eval_record(qa) for qa in test_qa],
    }
    for name, rows in outputs.items():
        write_jsonl(args.out / name, rows)

    manifest = {
        "source": {
            split: {"path": f"data-generation/data/final_v2/{split}/qa.jsonl",
                    "sha256": sha256(QA_DIR / split / "qa.jsonl")}
            for split in ("train", "validation", "test")
        },
        "counts": {
            "train_qa": len(train_qa),
            "dropped_partial_gold": sum(
                q["support"]["expected_behavior"] == "answer" and not q["support"].get("retrieval_all_gold")
                for q in train_qa
            ),
            "run_a_dropped_too_long": len(excluded),
            "run_a_train_pairs": len(outputs["train.jsonl"]),
            "run_b_train_pairs_before_length_filter": len(outputs["train_retrieved.jsonl"]),
            "run_b_validation_pairs": len(outputs["validation_retrieved.jsonl"]),
            "validation": len(validation_qa),
            "test": len(test_qa),
        },
        "files": {
            name: {"rows": len(rows), "sha256": sha256(args.out / name)}
            for name, rows in outputs.items()
        },
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
