#!/usr/bin/env python3
"""Recompute the metrics of a predictions file from the raw model outputs.

Every reported number must be reproducible from the committed predictions.
This re-scores `generated_answer` with `evaluate.assess` (the current metrics: format,
content accuracy, latency), checks it against the metrics already stored in the file, and
prints the summary. `--write` saves it as `summary_<split>.json` next to the file.

Usage, from the repository root:
    python lightweight/fine-tuning/common/score.py \
        lightweight/fine-tuning/runs/qwen-3.5-4b-lora-a/qwen_lora.jsonl
    python lightweight/fine-tuning/common/score.py \
        lightweight/baselines/runs/llama-3.2-3b/llama_baseline.jsonl --write
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build_data import QA_DIR, build_eval_record, read_jsonl  # noqa: E402
from evaluate import assess, summarize  # noqa: E402
from neighbors import load_corpus  # noqa: E402

METRIC_KEYS = ("valid_json", "predicted_absent", "correct_abstention",
               "exact_answer_match", "valid_chunk_ids", "citation_aligned")


def rescore(predictions: list[dict]) -> list[dict]:
    """Re-score with the current metrics. The split (test or validation) is found from the ids."""
    ids = {p["qa_id"] for p in predictions}
    for split in ("test", "validation"):
        items = {qa["qa_id"]: build_eval_record(qa) for qa in read_jsonl(QA_DIR / split / "qa.jsonl")}
        if ids <= set(items):
            break
    else:
        raise AssertionError("predictions match neither the test nor the validation questions")
    corpus = load_corpus() if any("evidence_chunk_ids" in p for p in predictions) else None
    rescored = []
    for p in predictions:
        row = dict(p)
        item = items[row["qa_id"]]
        if "evidence_chunk_ids" in row:   # neighbour experiment: the evidence actually shown
            item = dict(item, evidence_record=[corpus["chunks"][c] for c in row["evidence_chunk_ids"]])
        if row.get("status") == "ok":
            fresh = assess(row["generated_answer"], item)
            stored = {k: row[k] for k in METRIC_KEYS if k in row}
            assert all(stored[k] == fresh[k] for k in stored), f"{row['qa_id']}: stored metrics differ"
            row.update(fresh)
        rescored.append(row)
    return rescored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--write", action="store_true", help="write summary_test.json next to the file")
    args = parser.parse_args()

    summary = summarize(rescore(read_jsonl(args.predictions)))
    print(json.dumps(summary, indent=2))
    if args.write:
        split = "validation" if "validation" in args.predictions.name else "test"
        out = args.predictions.with_name(f"summary_{split}.json")
        out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print("written:", out)


if __name__ == "__main__":
    main()
