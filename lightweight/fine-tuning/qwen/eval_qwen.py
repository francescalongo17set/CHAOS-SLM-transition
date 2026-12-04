#!/usr/bin/env python3
"""Generate and score Qwen3.5-4B answers on the validation or test inputs (Kaggle T4).

Same settings as the run A evaluation: 4-bit base, greedy decoding, 256 new tokens,
4096-token context, thinking disabled, no silent truncation (too-long prompts are
logged as `skipped_context`). Scoring uses `common/evaluate.py`: format, citations,
content accuracy (right fact, gold chunk, false "Non indicato", word F1), the headline
`accuracy`, and latency (mean, median, p90, p95 per answer).

Writes `<model>_<variant>_<split>.jsonl` (one line per question, raw answer + metrics)
and `summary_<split>.json` in `--out`. Resumes if the predictions file already exists.

Rule: the test split is run once per frozen configuration. Compare and choose on validation.

Neighbour experiment: `--inputs eval_validation_neighbors.jsonl` (from `common/build_neighbors.py`).
For those inputs the neighbour chunks are dropped, last added first, until the prompt fits
`--max-context` (exact token count); each record stores the evidence it kept.

Usage:
    python qwen/eval_qwen.py --split validation --adapter /kaggle/working/qwen-3.5-4b-lora-b/adapter --variant lora_b
    python qwen/eval_qwen.py --split test       --adapter /kaggle/working/qwen-3.5-4b-lora-b/adapter --variant lora_b
    python qwen/eval_qwen.py --split validation --variant baseline      # base model, no adapter
    python qwen/eval_qwen.py --split validation --variant lora_b --adapter ... --limit 10   # smoke test
    python qwen/eval_qwen.py --split validation --variant lora_b_nb8k --adapter ... \
        --inputs eval_validation_neighbors.jsonl --max-context 8192 --out /kaggle/working/nb8k
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))

from build_data import read_jsonl  # noqa: E402
from evaluate import assess, summarize  # noqa: E402
from neighbors import trim_to_fit  # noqa: E402
from prompt import build_prompt  # noqa: E402

BASE_MODEL = "unsloth/Qwen3.5-4B"
MAX_CONTEXT = 4096
MAX_NEW_TOKENS = 256


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=["validation", "test"], required=True)
    parser.add_argument("--variant", required=True, help="name in the output file, e.g. baseline, lora_b")
    parser.add_argument("--adapter", type=Path, default=None, help="LoRA adapter folder; omit for the base model")
    parser.add_argument("--data-dir", type=Path, default=HERE.parent / "data")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=None, help="first N questions only (smoke test)")
    parser.add_argument("--inputs", default=None, help="inputs file in --data-dir (default eval_<split>.jsonl)")
    parser.add_argument("--max-context", type=int, default=MAX_CONTEXT, help="prompt + answer tokens (default 4096)")
    args = parser.parse_args()

    out = args.out or (args.adapter.parent if args.adapter else Path("/kaggle/working/qwen-3.5-4b-baseline"))
    out.mkdir(parents=True, exist_ok=True)
    items = read_jsonl(args.data_dir / (args.inputs or f"eval_{args.split}.jsonl"))[: args.limit]
    pred_path = out / f"qwen_{args.variant}_{args.split}.jsonl"

    done = {r["qa_id"]: r for r in read_jsonl(pred_path)} if pred_path.exists() else {}
    print(f"{args.split}: {len(items)} questions, {len(done)} already done -> {pred_path}", flush=True)

    if len(done) < len(items):
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
        import unsloth  # noqa: F401
        import torch
        from unsloth import FastModel

        assert torch.cuda.is_available(), "Enable a Kaggle GPU (T4) first."
        if args.adapter:
            assert (args.adapter / "adapter_config.json").exists(), f"no adapter in {args.adapter}"
        model, processor = FastModel.from_pretrained(
            model_name=str(args.adapter or BASE_MODEL),   # an adapter folder loads base + LoRA
            max_seq_length=args.max_context,
            load_in_4bit=True,
        )
        if args.adapter:
            assert hasattr(model, "peft_config"), "LoRA adapter was not activated."
        tokenizer = processor.tokenizer if hasattr(processor, "tokenizer") else processor
        FastModel.for_inference(model)
        model.eval()

        with pred_path.open("a", encoding="utf-8") as f:
            for i, item in enumerate(items, start=1):
                if item["qa_id"] in done:
                    continue
                if "neighbor_ids" in item:   # neighbour experiment: keep what fits
                    def fits(evidence, question=item["question"]):
                        t = processor.apply_chat_template(
                            [{"role": "user", "content": build_prompt(question, evidence)}],
                            tokenize=False, add_generation_prompt=True, enable_thinking=False)
                        n = len(tokenizer(t, add_special_tokens=False)["input_ids"])
                        return n + MAX_NEW_TOKENS <= args.max_context
                    evidence, kept = trim_to_fit(item["evidence_record"], item["neighbor_ids"], fits)
                    item = dict(item, evidence_record=evidence, neighbor_ids=kept,
                                prompt=build_prompt(item["question"], evidence))
                text = processor.apply_chat_template(
                    [{"role": "user", "content": item["prompt"]}],
                    tokenize=False, add_generation_prompt=True, enable_thinking=False,
                )
                inputs = processor(text=[text], return_tensors="pt", add_special_tokens=False).to("cuda:0")
                prompt_tokens = inputs["input_ids"].shape[-1]
                record = {
                    "qa_id": item["qa_id"],
                    "model": "qwen",
                    "variant": args.variant,
                    "expected_behavior": item["expected_behavior"],
                    "question_type": item["question_type"],
                    "gold_fully_retrieved": item["gold_fully_retrieved"],
                    "prompt_tokens": int(prompt_tokens),
                }
                if "neighbor_ids" in item:
                    record.update(evidence_chunk_ids=[str(c["chunk_id"]) for c in item["evidence_record"]],
                                  neighbors_kept=len(item["neighbor_ids"]),
                                  gold_in_evidence=item["gold_in_evidence"] and all(
                                      g in {str(c["chunk_id"]) for c in item["evidence_record"]}
                                      for g in map(str, item["support"].get("gold_chunk_ids") or [])))
                if prompt_tokens + MAX_NEW_TOKENS > args.max_context:
                    record.update(status="skipped_context", generated_answer=None,
                                  generated_tokens=0, elapsed_seconds=0)
                else:
                    torch.cuda.synchronize()
                    start = time.perf_counter()
                    with torch.inference_mode():
                        generated = model.generate(
                            **inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False,
                            pad_token_id=tokenizer.eos_token_id,
                        )
                    torch.cuda.synchronize()
                    new_tokens = generated[0][prompt_tokens:]
                    answer = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
                    record.update(status="ok", generated_answer=answer, generated_tokens=len(new_tokens),
                                  elapsed_seconds=round(time.perf_counter() - start, 4))
                    record.update(assess(answer, item))
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                f.flush()
                done[item["qa_id"]] = record
                if len(done) % 25 == 0:
                    print(f"{len(done)}/{len(items)}", flush=True)

    summary = summarize([done[i["qa_id"]] for i in items])
    (out / f"summary_{args.split}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
