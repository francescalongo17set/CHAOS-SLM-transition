#!/usr/bin/env python3
"""Parity check: does the Modal endpoint score like the model we evaluated on Kaggle?

Sends the 150 validation prompts (`eval_validation.jsonl`, from `common/build_data.py`) to the endpoint with the
evaluation settings (greedy, 256 new tokens, thinking off by the server), scores them with `common/evaluate.py`,
and prints the summary next to the saved one. Validation only: the test split is run once (run.json).

    export WRITER_URL=https://<workspace>--navisio-lightweight-writer-writer-serve.modal.run   # from `modal deploy`
    export WRITER_API_KEY=...                                  # the VLLM_API_KEY in the Modal secret navisio-vllm-key
    python mlops/parity_check.py --limit 5                     # smoke test (the first call can take minutes: cold start)
    python mlops/parity_check.py                               # all 150; resumes if the output file exists

The saved run used a 4-bit base in float32 on a T4 and the endpoint serves 16 bit, so expect close scores, not identical
text. Compare the accuracy and valid_json lines; the exact-text match is only a hint.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FT = REPO / "lightweight" / "fine-tuning"
sys.path.insert(0, str(FT / "common"))

from build_data import read_jsonl  # noqa: E402
from evaluate import assess, summarize  # noqa: E402

RUN = FT / "runs" / "qwen-3.5-4b-lora-b"
MAX_NEW_TOKENS = 256


def ask(url: str, key: str, model: str, prompt: str, timeout: int = 900) -> dict:
    """One chat completion; the raw JSON of the response. Raises urllib.error.HTTPError on a non-2xx answer."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": MAX_NEW_TOKENS}
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inputs", type=Path, default=FT / "data" / "eval_validation.jsonl")
    p.add_argument("--out", type=Path, default=FT / "runs-local" / "parity" / "qwen_lora_b_modal_validation.jsonl")
    p.add_argument("--reference", type=Path, default=RUN / "qwen_lora_b_validation.jsonl",
                   help="saved Kaggle outputs; only on branch slm: git show origin/slm:<path> > <this path>")
    p.add_argument("--model", default=os.environ.get("WRITER_MODEL", "lightweight-writer"))
    p.add_argument("--limit", type=int, default=None)
    a = p.parse_args()
    url, key = os.environ.get("WRITER_URL"), os.environ.get("WRITER_API_KEY")
    if not (url and key):
        sys.exit("set WRITER_URL and WRITER_API_KEY")

    items = read_jsonl(a.inputs)[: a.limit]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    done = {r["qa_id"]: r for r in read_jsonl(a.out)} if a.out.exists() else {}
    print(f"{len(items)} questions, {len(done)} already done -> {a.out}", flush=True)

    with a.out.open("a", encoding="utf-8") as f:
        for item in items:
            if item["qa_id"] in done:
                continue
            record = {"qa_id": item["qa_id"], "model": "qwen", "variant": "lora_b_modal",
                      "expected_behavior": item["expected_behavior"], "question_type": item["question_type"],
                      "gold_fully_retrieved": item["gold_fully_retrieved"]}
            start = time.perf_counter()
            try:
                resp = ask(url, key, a.model, item["prompt"])
            except urllib.error.HTTPError as e:
                if e.code != 400:  # 400 = prompt + answer longer than the context, as `skipped_context` in the Kaggle run
                    sys.exit(f"{item['qa_id']}: HTTP {e.code} {e.read()[:300]!r}")
                record.update(status="skipped_context", generated_answer=None, generated_tokens=0, elapsed_seconds=0)
            else:
                answer = resp["choices"][0]["message"]["content"].strip()
                record.update(status="ok", generated_answer=answer, prompt_tokens=resp["usage"]["prompt_tokens"],
                              generated_tokens=resp["usage"]["completion_tokens"],
                              elapsed_seconds=round(time.perf_counter() - start, 4))
                record.update(assess(answer, item))
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            done[item["qa_id"]] = record
            print(f"{len(done)}/{len(items)}", end="\r", flush=True)

    records = [done[i["qa_id"]] for i in items]
    summary = summarize(records)
    a.out.with_name("summary_validation.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    saved = json.loads((RUN / "summary_validation.json").read_text(encoding="utf-8"))
    print("\n                      modal    kaggle (saved, 150 questions)")
    for label, get in [("accuracy", lambda s: s["accuracy"]["rate"]), ("valid_json", lambda s: s["valid_json"]),
                       ("correct_abstentions", lambda s: s["correct_abstentions"]),
                       ("skipped_context", lambda s: s["skipped_context"])]:
        print(f"  {label:<20}{get(summary)!s:<9}{get(saved)}")
    if a.reference.exists():
        ref = {r["qa_id"]: r for r in read_jsonl(a.reference)}
        same = sum(r["generated_answer"] == ref[r["qa_id"]]["generated_answer"] for r in records if r["qa_id"] in ref)
        print(f"  identical text      {same}/{len(records)} (a hint only: different numeric precision)")
    else:
        print(f"  (no reference outputs at {a.reference}; see --reference)")
    if a.limit:
        print("  note: with --limit the saved column covers all 150, so it is not comparable.")


if __name__ == "__main__":
    main()
