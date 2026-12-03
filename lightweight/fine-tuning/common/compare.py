#!/usr/bin/env python3
"""Compare two models on the same questions, question by question (paired McNemar test).

For each metric, counts the questions that only model B gets right ("B better") and those
that only model A gets right ("A better"); the exact two-sided McNemar p-value says how
likely that split is if the two models were equally good. p < 0.05: the difference is
unlikely to be chance. Questions both get right or both get wrong do not count.

Both files are re-scored first (`score.rescore`), so old and new runs use the same metrics.

Usage, from the repository root:
    python lightweight/fine-tuning/common/compare.py \
        lightweight/baselines/runs/qwen-3.5-4b/qwen_baseline.jsonl \
        lightweight/fine-tuning/runs/qwen-3.5-4b-lora-a/qwen_lora.jsonl
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build_data import read_jsonl  # noqa: E402
from score import rescore  # noqa: E402

METRICS = [  # (key, label, which questions)
    ("correct", "accuracy (headline)", "all"),
    ("content_match", "right fact in the answer", "answer"),
    ("citation_aligned", "quote found in a cited chunk", "answer"),
    ("cites_gold_chunk", "cites a gold chunk", "answer"),
    ("false_abstention", "'Non indicato' on an answerable question (lower is better)", "answer"),
    ("correct_abstention", "correct abstention", "absent"),
    ("valid_json", "valid JSON", "all"),
]


def mcnemar_p(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value for b and c discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def compare(a: list[dict], b: list[dict]) -> list[dict]:
    a_by, b_by = {r["qa_id"]: r for r in a}, {r["qa_id"]: r for r in b}
    assert set(a_by) == set(b_by), "the two files do not cover the same questions"
    rows = []
    for key, label, scope in METRICS:
        ids = [i for i in a_by if scope == "all" or a_by[i]["expected_behavior"] == scope]
        va = [bool(a_by[i].get(key)) for i in ids]
        vb = [bool(b_by[i].get(key)) for i in ids]
        b_only = sum(y and not x for x, y in zip(va, vb))
        a_only = sum(x and not y for x, y in zip(va, vb))
        rows.append({"metric": label, "n": len(ids), "a": sum(va), "b": sum(vb),
                     "b_only": b_only, "a_only": a_only, "p": mcnemar_p(b_only, a_only)})
    return rows


def to_markdown(rows: list[dict], name_a: str, name_b: str) -> str:
    lines = [f"| metric | n | {name_a} | {name_b} | only {name_b} right | only {name_a} right | McNemar p |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        p = "< 0.001" if r["p"] < 0.001 else f"{r['p']:.3f}"
        lines.append(f"| {r['metric']} | {r['n']} | {r['a']} | {r['b']} | {r['b_only']} | {r['a_only']} | {p} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a", type=Path, help="predictions of model A (the reference)")
    parser.add_argument("b", type=Path, help="predictions of model B")
    parser.add_argument("--names", nargs=2, default=None, metavar=("A", "B"))
    args = parser.parse_args()
    names = args.names or [args.a.stem, args.b.stem]
    rows = compare(rescore(read_jsonl(args.a)), rescore(read_jsonl(args.b)))
    print(to_markdown(rows, *names))


if __name__ == "__main__":
    main()
