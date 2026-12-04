#!/usr/bin/env python3
"""Router calibration set: reviewed sheet -> calibration.jsonl in the router.jsonl format.

The set recalibrates the Laya confidence (temperatures, head weights and τ, see
`orchestrator/confidence/RESULTS.md`). It is separate from the golden set, which stays the
final end-to-end check and is never used to tune anything.

Input: the sheet "Router calibration set - review" downloaded as .xlsx (tab "Calibration set"),
or that tab downloaded as .csv. The route is recomputed here from the three labels with the
v2 dispatcher rules: the sheet's formula column is only a help for the reviewers.

Output (one line per row, same fields as data-generation/data/final_v2/*/router.jsonl):
    {"query_id", "query",
     "context": {"history": [{"role", "text"}], "selected_doc_id", "available_docs", "resolved_slots"},
     "labels": {"scope_check", "feature", "complexity", "missing_info"},
     "support": {"expected_route", "verified", "reviewer", "scenario", "split": "calibration", ...}}

Usage, from the repository root:
    python evaluation/router_calibration/convert.py calibration.xlsx            # reviewed rows only, stops on problems
    python evaluation/router_calibration/convert.py calibration.xlsx --draft    # every row, verified false
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "calibration.jsonl"

SCOPES = {"in_scope", "out_of_scope", "quick_reply"}
FEATURES = {"product_policy_analysis", "comparison", "regulatory_consultation", "client_drafting", "ibip_screening"}
COMPLEXITY = {"simple", "complex"}
DOCS = {"zurich_salute", "generali_immagina_adesso", "italiana_ri_plus", "allianz_periodical4life",
        "zurich_impresa", "decoy_01", "decoy_02"}
COLUMNS = {  # sheet header prefix -> field
    "ID": "id", "Query": "query", "Scope": "scope", "Feature": "feature", "Complexity": "complexity",
    "Conversation before": "history", "Policy selected": "selected", "Scenario": "scenario",
    "Reviewer": "reviewer", "Status": "status", "Notes": "notes", "Available docs": "docs",
}


def dispatch(scope: str, feature: str, complexity: str | None) -> str:
    """v2 dispatcher, as in orchestrator/src/orch/dispatcher.py (no confidence)."""
    if scope == "out_of_scope":
        return "refuse"
    if scope == "quick_reply":
        return "quick_reply"
    if feature in ("ibip_screening", "client_drafting") or complexity == "complex":
        return "agentic"
    return "lightweight"


def _clean(value) -> str:
    text = "" if value is None else str(value).strip()
    return text[1:] if text.startswith("'") else text


def _rows(values: list[list]) -> list[dict]:
    header = [_clean(h) for h in values[0]]
    keys = [next((f for p, f in COLUMNS.items() if h.startswith(p)), None) for h in header]
    return [{k: _clean(v) for k, v in zip(keys, row) if k} for row in values[1:] if any(_clean(v) for v in row)]


def read(path: Path) -> list[dict]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            return _rows(list(csv.reader(f)))
    import openpyxl  # only for .xlsx
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet = book["Calibration set"] if "Calibration set" in book.sheetnames else book.worksheets[0]
    return _rows([list(r) for r in sheet.iter_rows(values_only=True)])


def parse_history(text: str) -> list[dict]:
    turns = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Broker:"):
            turns.append({"role": "user", "text": line[7:].strip()})
        elif line.startswith("Assistant:"):
            turns.append({"role": "assistant", "text": line[10:].strip()})
        elif line and turns:
            turns[-1]["text"] += " " + line
        elif line:
            raise ValueError(f"history line without 'Broker:' or 'Assistant:': {line[:40]}")
    return turns


def build(rows: list[dict], draft: bool) -> tuple[list[dict], list[str]]:
    records, problems, seen = [], [], set()
    for n, row in enumerate(rows, start=2):
        where = f"row {n} ({row.get('id') or 'no ID'})"
        status = row.get("status", "")
        if not draft and status != "Reviewed":
            problems.append(f"{where}: Status is '{status}', not Reviewed")
            continue
        scope, feature, complexity = row.get("scope", ""), row.get("feature", "") or "none", row.get("complexity", "") or None
        if not row.get("id") or row["id"] in seen:
            problems.append(f"{where}: ID missing or repeated")
        seen.add(row.get("id"))
        if not row.get("query"):
            problems.append(f"{where}: Query is empty")
        if scope not in SCOPES:
            problems.append(f"{where}: Scope '{scope}' is not one of {sorted(SCOPES)}")
        if scope == "in_scope":
            if feature not in FEATURES:
                problems.append(f"{where}: in_scope needs a Feature, got '{feature}'")
            if complexity not in COMPLEXITY:
                problems.append(f"{where}: in_scope needs Complexity simple or complex")
        elif feature != "none" or complexity:
            problems.append(f"{where}: {scope} takes Feature 'none' and an empty Complexity")
        docs = [d.strip() for d in row.get("docs", "").split(",") if d.strip()]
        selected = row.get("selected") or None
        for d in docs + ([selected] if selected else []):
            if d not in DOCS:
                problems.append(f"{where}: unknown document '{d}'")
        try:
            history = parse_history(row.get("history", ""))
        except ValueError as e:
            problems.append(f"{where}: Conversation before: {e}")
            history = []
        labels = {"scope_check": scope, "feature": feature}
        if scope == "in_scope":
            labels.update(complexity=complexity, missing_info=[])
        records.append({
            "query_id": row.get("id"),
            "query": row.get("query"),
            "context": {"history": history, "selected_doc_id": selected,
                        "available_docs": sorted(set(docs + ([selected] if selected else []))),
                        "resolved_slots": {"product": selected} if history and selected else {}},
            "labels": labels,
            "support": {"expected_route": dispatch(scope, feature, complexity),
                        "verified": status == "Reviewed", "reviewer": row.get("reviewer") or None,
                        "scenario": row.get("scenario") or None, "notes": row.get("notes") or None,
                        "split": "calibration", "language": "it",
                        "generator": "claude-opus-5-5 draft, human review"},
        })
    return records, problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sheet", type=Path, help=".xlsx of the whole sheet, or .csv of the tab")
    parser.add_argument("--draft", action="store_true", help="take every row, reviewed or not")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    records, problems = build(read(args.sheet), args.draft)
    if problems:
        print(f"{len(problems)} problem(s), nothing written:")
        print("\n".join("  - " + p for p in problems))
        sys.exit(1)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    args.out.write_text(text, encoding="utf-8")
    routes = {}
    for r in records:
        routes[r["support"]["expected_route"]] = routes.get(r["support"]["expected_route"], 0) + 1
    print(f"{len(records)} rows -> {args.out}  routes {routes}")
    print("sha256:", hashlib.sha256(text.encode("utf-8")).hexdigest())


if __name__ == "__main__":
    main()
