"""Step 7 (early): build the label-audit pack from the out-of-fold logs. Read-only on data; writes audit_list.csv and audit_list.md.

  .venv/bin/python oof_audit.py [--top 20]

Two groups, both judged by a human against the query text:
  unsafe_sent    the --top most confident (formula A, the current min) predicted-Lightweight rows whose gold route is not lightweight;
  false_refusal  every row the model refuses (argmax scope = out_of_scope) whose gold route is not refuse.
For each row: is the GOLD label right, is the MODEL right, or is it ambiguous? Verdicts go in audit_list.csv (columns verdict, note).
Gold files are never edited (rule 2); the verdicts only change how we read the measured unsafe rate.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

import confidence as C
import oof_analysis as O
from sanity_check import GOLD, HEADS, route

HERE = Path(__file__).parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    rows, folds = O.load_rows()
    T, _ = O.fit_temperatures(rows, folds)
    rows = O.calibrated(rows, T)
    full = {}
    for sp in ("train", "validation"):
        for line in (GOLD / sp / "router.jsonl").open():
            r = json.loads(line)
            full[r["query_id"]] = r

    items = []
    sent = [r for r in rows if r["pred"] == "lightweight"]
    unsafe = [r for r in sent if r["gold"] != "lightweight"]
    for r in unsafe:
        r["conf_A"] = C.conf_min(r["scope"], r["feat"], r["cx"])
    unsafe.sort(key=lambda r: -r["conf_A"])
    # rank among ALL sent rows, so the reader sees how confident the model was relative to the clean ones
    order = sorted(sent, key=lambda r: -C.conf_min(r["scope"], r["feat"], r["cx"]))
    rank = {r["q"]: i + 1 for i, r in enumerate(order)}
    for r in unsafe[:a.top]:
        items.append(("unsafe_sent", r))
    for r in rows:
        if r["pred"] == "refuse" and r["gold"] != "refuse":
            r["conf_A"] = C.top(r["scope"])
            items.append(("false_refusal", r))
    items[a.top:] = sorted(items[a.top:], key=lambda kr: -kr[1]["conf_A"])

    out = []
    for kind, r in items:
        g = full[r["q"]]
        lab = {h: max(r[k], key=r[k].get) for h, k in zip(HEADS, ("scope", "feat", "cx"))}
        ctx = g["context"]
        out.append(dict(
            kind=kind, query_id=r["q"], family=r["family"], fold=r["fold"],
            rank_among_sent=rank.get(r["q"], ""), confidence=round(r["conf_A"], 4),
            gold_route=r["gold"], pred_route=r["pred"],
            gold_scope=g["labels"]["scope_check"], gold_feature=g["labels"]["feature"], gold_complexity=g["labels"].get("complexity", ""),
            pred_scope=lab[HEADS[0]], pred_feature=lab[HEADS[1]], pred_complexity=lab[HEADS[2]],
            p_scope=round(C.top(r["scope"]), 3), p_out_of_scope=round(r["scope"].get("out_of_scope", 0), 3),
            p_feature=round(C.top(r["feat"]), 3), p_complex=round(r["cx"].get("complex", 0), 3),
            query=g["query"], history=" || ".join(f'{h["role"]}: {h["text"]}' for h in ctx["history"]),
            selected_doc=ctx.get("selected_doc_id", ""), verdict="", note=""))

    with open(HERE / "audit_list.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)

    md = ["# Label audit pack (out-of-fold, formula A)\n",
          "For each row decide: **gold_wrong** (the dataset label is wrong, the model is right), **model_wrong**, or **ambiguous** "
          "(both readings are defensible). Write it in `audit_list.csv`, columns `verdict` and `note`.\n",
          "Route rule: `out_of_scope` -> refuse; `quick_reply` -> quick_reply; otherwise agentic if the feature is "
          "`ibip_screening` or `client_drafting`, or the complexity is `complex`; else lightweight.\n",
          f"Group 1: the {a.top} most confident rows sent to Lightweight whose gold route is not lightweight. "
          f"Group 2: every false refusal ({sum(k == 'false_refusal' for k, _ in items)}).\n"]
    for i, row in enumerate(out, 1):
        md.append(f"\n---\n### {i}. {row['query_id']} · {row['kind']} · fam `{row['family']}`\n"
                  f"**Query:** {row['query']}\n\n" + (f"**History:** {row['history']}\n\n" if row["history"] else "") +
                  f"| | gold | model |\n|---|---|---|\n| route | **{row['gold_route']}** | **{row['pred_route']}** |\n"
                  f"| scope | {row['gold_scope']} | {row['pred_scope']} (p={row['p_scope']}, P(out_of_scope)={row['p_out_of_scope']}) |\n"
                  f"| feature | {row['gold_feature']} | {row['pred_feature']} (p={row['p_feature']}) |\n"
                  f"| complexity | {row['gold_complexity']} | {row['pred_complexity']} (P(complex)={row['p_complex']}) |\n"
                  f"\nconfidence {row['confidence']}" + (f", rank {row['rank_among_sent']} of {len(sent)} sent rows" if row["rank_among_sent"] else "") + "\n")
    (HERE / "audit_list.md").write_text("".join(md), encoding="utf-8")
    n1 = sum(k == "unsafe_sent" for k, _ in items)
    print(f"audit_list.csv / audit_list.md: {n1} unsafe_sent + {len(items) - n1} false_refusal = {len(items)} rows")


if __name__ == "__main__":
    main()
