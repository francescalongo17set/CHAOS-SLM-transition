#!/usr/bin/env python3
"""Evaluation inputs with neighbour chunks (experiment: does adding neighbours help?).

Reads `data/eval_<split>.jsonl` (written by `build_data.py`), adds to each question the
chunks next to its retrieved chunks (`neighbors.expand`) and writes
`data/eval_<split>_neighbors.jsonl`. Each record keeps every field of the original one
(so the results stay comparable, `gold_fully_retrieved` still refers to the 5 retrieved
chunks) and adds:

- `evidence_record` and `prompt`  with the neighbours, in prompt order;
- `neighbor_ids`                  the added neighbours, in the order trimming keeps them;
- `gold_in_evidence`              answerable questions: all gold chunks are now in the evidence.

The prompt may be longer than the model context: `qwen/eval_qwen.py` drops neighbours
(last first) until it fits, with the real tokenizer, and stores what it kept.

Experiment on validation only: the test set has already been used to choose run B.

Usage, from the repository root:
    python lightweight/fine-tuning/common/build_neighbors.py              # validation, k = 5
    python lightweight/fine-tuning/common/build_neighbors.py --k 2
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build_data import OUT_DIR, read_jsonl, write_jsonl  # noqa: E402
from neighbors import expand, load_corpus  # noqa: E402
from prompt import build_prompt  # noqa: E402


def build(items: list[dict], corpus: dict, k: int) -> list[dict]:
    rows = []
    for item in items:
        evidence, added = expand(item["evidence_record"], corpus, k=k)
        row = dict(item)
        row["evidence_record"] = evidence
        row["neighbor_ids"] = added
        row["prompt"] = build_prompt(item["question"], evidence)
        gold = set(map(str, item["support"].get("gold_chunk_ids") or []))
        row["gold_in_evidence"] = (
            True if item["expected_behavior"] == "absent"
            else bool(gold) and gold <= {str(c["chunk_id"]) for c in evidence}
        )
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", default="validation", choices=["validation", "test"])
    parser.add_argument("--k", type=int, default=5, help="neighbours of the first k retrieved chunks")
    parser.add_argument("--data-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()

    items = read_jsonl(args.data_dir / f"eval_{args.split}.jsonl")
    rows = build(items, load_corpus(), args.k)
    out = args.data_dir / f"eval_{args.split}_neighbors.jsonl"
    write_jsonl(out, rows)

    answerable = [r for r in rows if r["expected_behavior"] == "answer"]
    missing = [r for r in answerable if not r["gold_fully_retrieved"]]
    print(json.dumps({
        "file": str(out),
        "questions": len(rows),
        "mean_chunks": round(sum(len(r["evidence_record"]) for r in rows) / len(rows), 1),
        "answerable_gold_partly_missing_in_top5": len(missing),
        "of_which_complete_with_neighbours": sum(r["gold_in_evidence"] for r in missing),
    }, indent=2))


if __name__ == "__main__":
    main()
