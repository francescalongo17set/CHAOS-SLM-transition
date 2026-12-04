#!/usr/bin/env python3
"""Turn the golden-set sheet into `golden_set.jsonl`, checking every row.

The team writes the golden set in the Sheet "Navisio golden set - end-to-end validation"
(tabs "Golden set" and "Conversations"). Download it as .xlsx (or each tab as .csv) and run,
from the repository root:

    python evaluation/golden_set/convert.py golden_set.xlsx
    python evaluation/golden_set/convert.py --golden golden.csv --conversations conversations.csv

What it does:
- reads both tabs by column name (the letters may move);
- turns "Broker: ... / Assistant: ..." lines into context-window turns, lists into lists;
- finds the chunk ids of every exact quote in `data-generation/data/chunks/chunks.jsonl`;
- checks every row (complete for its group, quote found, personal data in the question,
  status "Reviewed"...) and lists all problems with the row id.

It writes `evaluation/golden_set/golden_set.jsonl` only when there is no problem.
`--draft` writes anyway and accepts rows that are not "Reviewed" yet: for checking a sheet
while it is being written. The frozen golden set is the file written without `--draft`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from golden import build, load_chunks, read_csv, read_xlsx  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("xlsx", type=Path, nargs="?", help="the sheet downloaded as .xlsx")
    parser.add_argument("--golden", type=Path, help="the 'Golden set' tab as .csv")
    parser.add_argument("--conversations", type=Path, help="the 'Conversations' tab as .csv")
    parser.add_argument("--out", type=Path, default=HERE / "golden_set.jsonl")
    parser.add_argument("--draft", action="store_true", help="accept unreviewed rows and write despite problems")
    args = parser.parse_args()

    if args.xlsx:
        single, turns = read_xlsx(args.xlsx)
    elif args.golden or args.conversations:
        single = read_csv(args.golden) if args.golden else []
        turns = read_csv(args.conversations) if args.conversations else []
    else:
        parser.error("give the .xlsx, or --golden and --conversations .csv files")

    records, problems = build(single, turns, load_chunks(), require_reviewed=not args.draft)
    n_turns = sum(len(r["turns"]) for r in records if r["kind"] == "conversation")
    n_conv = sum(r["kind"] == "conversation" for r in records)
    print(f"read {len(single)} single questions and {n_conv} conversations ({n_turns} turns)")

    if problems:
        print(f"\n{len(problems)} problem(s):")
        for p in problems:
            print("  -", p)
        if not args.draft:
            print("\nNothing written. Fix the sheet, download it again and re-run (or use --draft).")
            return 1

    with args.out.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    print(f"\nwritten: {args.out} ({len(records)} records){' [DRAFT]' if args.draft else ''}")
    print(f"sha256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
