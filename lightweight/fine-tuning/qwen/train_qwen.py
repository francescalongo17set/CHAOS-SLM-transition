#!/usr/bin/env python3
"""Run B: LoRA fine-tuning of Qwen3.5-4B as the answer writer, on a Kaggle T4.

What changes from run A (the saved adapter, `runs/qwen-3.5-4b-lora-a/`):
- evidence: the 5 retrieved chunks, exactly as at test time and in the pipeline
  (run A showed only the gold chunks);
- length: 3 full epochs (run A stopped after 60 steps, about 1/3 of an epoch);
- checkpoints: one at the end of every epoch, each with its validation loss; the best one
  is the final adapter, and a crashed run resumes from the last saved epoch.
Everything else (LoRA size, learning rate, optimizer, seed, 4-bit base) stays as in run A,
so the comparison shows the effect of these three changes.

Inputs (from the bundle built by `qwen/make_bundle.py`): `data/train_retrieved.jsonl`,
`data/validation_retrieved.jsonl`.
Outputs in `--out`: `checkpoints/checkpoint-<step>/` (one per epoch, all kept),
`checkpoint_zips/checkpoint-<step>.zip` (the same, zipped right after saving: download it
to keep it if the Kaggle session might be lost), `adapter/` (best LoRA weights),
`training_summary.json`, `log_history.json`, `excluded_ids.json` (rows over `max_length`
tokens), and `<run_id>.zip` with everything except checkpoints and weights.

Usage on Kaggle (GPU T4 x1 or x2; only one GPU is used):
    python qwen/train_qwen.py --dry-run         # counts and config, no GPU
    python qwen/train_qwen.py --max-steps 6 --out /kaggle/working/smoke   # smoke test, ~10 min
    python qwen/train_qwen.py                   # full run, about 7 hours (estimate)
    python qwen/train_qwen.py --resume-from /kaggle/input/<dataset>/checkpoint-378.zip
                                                # new session: continue from a saved epoch
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))

from build_data import read_jsonl  # noqa: E402

CONFIG = {
    "run_id": "qwen-3.5-4b-lora-b",
    "base_model": "unsloth/Qwen3.5-4B",
    "load_in_4bit": True,
    "max_length": 4096,            # prompt + answer; longest 5-chunk prompt is about 3,400 tokens
    "lora_r": 8,
    "lora_alpha": 16,
    "lora_dropout": 0,
    "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    "epochs": 3,
    "per_device_batch": 1,
    "gradient_accumulation": 4,    # 4 examples per optimizer step, as in run A
    "learning_rate": 1e-4,
    "warmup_steps": 10,
    "scheduler": "linear",
    "optimizer": "adamw_8bit",
    "weight_decay": 0.01,
    "seed": 3407,
    "logging_steps": 10,
}


def default_out() -> Path:
    base = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else HERE.parent / "runs-local"
    return base / CONFIG["run_id"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def zip_outputs(out: Path) -> Path:
    archive = out / f"{CONFIG['run_id']}.zip"
    tmp = archive.with_suffix(".tmp.zip")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in out.rglob("*"):
            if p.is_file() and not {"checkpoints", "checkpoint_zips", "adapter"} & set(p.parts) \
                    and not p.name.endswith(".zip"):
                z.write(p, p.relative_to(out))
    os.replace(tmp, archive)
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=HERE.parent / "data")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--max-steps", type=int, default=-1, help="stop early (smoke test); -1 = full epochs")
    parser.add_argument("--dry-run", action="store_true", help="check data and config without a GPU")
    parser.add_argument("--resume-from", type=Path, default=None,
                        help="checkpoint folder or zip from an earlier session (e.g. attached as a Kaggle Dataset)")
    args = parser.parse_args()
    out = args.out or default_out()

    train_rows = read_jsonl(args.data_dir / "train_retrieved.jsonl")
    val_rows = read_jsonl(args.data_dir / "validation_retrieved.jsonl")
    print(f"train rows: {len(train_rows)} | validation rows: {len(val_rows)}")
    print(json.dumps(CONFIG, indent=2))
    if args.dry_run:
        steps = -(-len(train_rows) // (CONFIG["per_device_batch"] * CONFIG["gradient_accumulation"]))
        print(f"DRY RUN: about {steps} steps per epoch, {steps * CONFIG['epochs']} in total, "
              f"{CONFIG['epochs']} checkpoints (one per epoch)")
        return

    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")  # one T4: two GPUs do not pool memory
    os.environ["WANDB_DISABLED"] = "true"
    out.mkdir(parents=True, exist_ok=True)

    import unsloth  # noqa: F401  (must be imported before transformers / trl)
    import torch
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastModel

    assert torch.cuda.is_available(), "Enable a Kaggle GPU (T4) first."

    model, processor = FastModel.from_pretrained(
        model_name=CONFIG["base_model"],
        max_seq_length=CONFIG["max_length"],
        load_in_4bit=CONFIG["load_in_4bit"],
    )
    tokenizer = processor.tokenizer if hasattr(processor, "tokenizer") else processor

    def n_tokens(row: dict) -> int:
        return len(tokenizer.apply_chat_template(
            [row["prompt"][0], row["completion"][0]],
            tokenize=True, add_generation_prompt=False, enable_thinking=False, return_dict=False,
        ))

    def keep_short(rows: list[dict], split: str) -> tuple[list[dict], list[str]]:
        kept, dropped = [], []
        for row in rows:
            (kept if n_tokens(row) <= CONFIG["max_length"] else dropped).append(row)
        print(f"{split}: kept {len(kept)}, dropped {len(dropped)} over {CONFIG['max_length']} tokens", flush=True)
        return kept, [r["qa_id"] for r in dropped]

    smoke = args.max_steps > 0
    if smoke:                               # smoke test: tiny validation, evaluate and save twice
        val_rows = val_rows[:8]
    strategy = "steps" if smoke else "epoch"
    every = max(1, args.max_steps // 2) if smoke else None

    train_rows, train_dropped = keep_short(train_rows, "train")
    val_rows, val_dropped = keep_short(val_rows, "validation")
    (out / "excluded_ids.json").write_text(
        json.dumps({"train": train_dropped, "validation": val_dropped}, indent=2), encoding="utf-8")

    def to_dataset(rows: list[dict]) -> Dataset:
        return Dataset.from_list([{"prompt": r["prompt"], "completion": r["completion"]} for r in rows])

    model = FastModel.get_peft_model(
        model,
        r=CONFIG["lora_r"],
        lora_alpha=CONFIG["lora_alpha"],
        lora_dropout=CONFIG["lora_dropout"],
        target_modules=CONFIG["target_modules"],
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=CONFIG["seed"],
    )

    training_args = SFTConfig(
        output_dir=str(out / "checkpoints"),
        max_length=CONFIG["max_length"],
        completion_only_loss=True,          # learn the JSON answer, not the prompt
        packing=False,
        per_device_train_batch_size=CONFIG["per_device_batch"],
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=CONFIG["gradient_accumulation"],
        num_train_epochs=CONFIG["epochs"],
        max_steps=args.max_steps,
        learning_rate=CONFIG["learning_rate"],
        warmup_steps=CONFIG["warmup_steps"],
        lr_scheduler_type=CONFIG["scheduler"],
        optim=CONFIG["optimizer"],
        weight_decay=CONFIG["weight_decay"],
        fp16=False,
        bf16=False,
        logging_steps=CONFIG["logging_steps"],
        eval_strategy=strategy,               # validation loss at the end of every epoch
        eval_steps=every,
        prediction_loss_only=True,          # keep only the loss: full logits do not fit in memory
        save_strategy=strategy,               # one checkpoint per epoch
        save_steps=every or 500,              # ignored with the epoch strategy
        save_total_limit=None,                # keep every epoch (each is small: LoRA + optimizer)
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        report_to="none",
        seed=CONFIG["seed"],
    )
    from transformers import TrainerCallback

    class ZipCheckpoint(TrainerCallback):
        """Zip each checkpoint as soon as it is saved, ready to download."""
        def on_save(self, args_, state, control, **kwargs):
            src = Path(args_.output_dir) / f"checkpoint-{state.global_step}"
            if src.is_dir():
                dst = out / "checkpoint_zips"
                dst.mkdir(exist_ok=True)
                shutil.make_archive(str(dst / src.name), "zip", src)
                print(f"Checkpoint saved and zipped: {dst / src.name}.zip (epoch {state.epoch:.2f})", flush=True)

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=to_dataset(train_rows),
        eval_dataset=to_dataset(val_rows),
        processing_class=tokenizer,
        callbacks=[ZipCheckpoint()],
    )

    if args.resume_from:                    # checkpoint brought from an earlier session
        src = args.resume_from
        dst = out / "checkpoints" / src.name.removesuffix(".zip")
        if not dst.exists():
            if src.suffix == ".zip":
                shutil.unpack_archive(str(src), str(dst))
            else:
                shutil.copytree(src, dst)
    checkpoints = sorted((out / "checkpoints").glob("checkpoint-*"), key=lambda p: int(p.name.split("-")[1]))
    resume = str(checkpoints[-1]) if checkpoints else None
    if resume:
        print("Resuming from", resume, flush=True)

    start = time.time()
    result = trainer.train(resume_from_checkpoint=resume)
    minutes = round((time.time() - start) / 60, 2)

    adapter_dir = out / "adapter"
    trainer.model.save_pretrained(str(adapter_dir))   # best checkpoint (load_best_model_at_end)
    processor.save_pretrained(str(adapter_dir))
    (out / "log_history.json").write_text(json.dumps(trainer.state.log_history, indent=2), encoding="utf-8")

    import peft
    import transformers
    import trl
    summary = {
        "run_id": CONFIG["run_id"],
        "config": CONFIG,
        "max_steps_override": args.max_steps,
        "train_rows": len(train_rows),
        "validation_rows": len(val_rows),
        "dropped_too_long": {"train": len(train_dropped), "validation": len(val_dropped)},
        "data_sha256": {name: sha256(args.data_dir / name)
                        for name in ("train_retrieved.jsonl", "validation_retrieved.jsonl")},
        "global_steps": trainer.state.global_step,
        "train_loss": float(result.training_loss),
        "best_checkpoint": trainer.state.best_model_checkpoint,
        "best_eval_loss": trainer.state.best_metric,
        "training_minutes": minutes,
        "adapter_model.safetensors_sha256": sha256(adapter_dir / "adapter_model.safetensors"),
        "environment": {
            "gpu": torch.cuda.get_device_name(0),
            "unsloth": unsloth.__version__, "transformers": transformers.__version__,
            "trl": trl.__version__, "peft": peft.__version__, "torch": torch.__version__,
        },
    }
    (out / "training_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print("Saved:", zip_outputs(out))


if __name__ == "__main__":
    main()
