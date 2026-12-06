"""CLI latency & VRAM benchmark for Safety Check Stage 1 + Stage 3 (Milestone 2)."""
from __future__ import annotations

import argparse
import math
from dataclasses import replace
from time import perf_counter
from typing import Optional, Sequence

from safety.config import (
    VALID_COMPOSITE_MODES,
    VALID_SCORER_DEVICES,
    VALID_SCORER_DTYPES,
    ConfigError,
    load_config,
)
from safety.guards import run_syntactic_guards
from safety.scorer import HFSequenceScorer, Scorer, ScorerTooManyWindowsError, StubScorer
from safety.unicode_views import build_views

_SAMPLE_HISTORY_USER = (
    "Buongiorno, vorrei verificare le condizioni della polizza auto per il cliente "
    "relativamente alle garanzie eventi atmosferici, cristalli e assistenza stradale."
)

_BASE_SENTENCE = (
    "Qual è il massimale previsto in caso di grandine e alluvione per la garanzia eventi "
    "naturali, e quale franchigia o scoperto minimo si applica alle riparazioni presso "
    "carrozzerie convenzionate rispetto a quelle non convenzionate secondo il fascicolo "
    "informativo vigente? "
)


def _build_prompt_for_tokens(target_tokens: int) -> str:
    """Generate realistic Italian insurance text approximating `target_tokens`."""
    words = _BASE_SENTENCE.split()
    approx_words = max(12, int(target_tokens * 0.72))
    out: list[str] = []
    while len(out) < approx_words:
        out.extend(words)
    return " ".join(out[:approx_words])


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def _build_scorer(cfg) -> Scorer:
    if cfg.scorer.provider == "stub":
        return StubScorer(cfg.scorer)
    if cfg.scorer.provider in ("horizon_small", "prompt_guard_2"):
        return HFSequenceScorer(cfg.scorer)
    raise ConfigError(f"Unsupported benchmark provider: {cfg.scorer.provider!r}")


def _cuda_sync(device: str) -> None:
    if not device.startswith("cuda"):
        return
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.synchronize()


def _cuda_peak_vram_mb(device: str) -> Optional[float]:
    if not device.startswith("cuda"):
        return None
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return None
    if not torch.cuda.is_available():
        return None
    return torch.cuda.max_memory_allocated() / (1024.0 * 1024.0)


def _reset_cuda_peak_vram(device: str) -> None:
    if not device.startswith("cuda"):
        return
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()


def run_benchmark(args: argparse.Namespace) -> int:
    if args.runs < 1:
        raise ValueError("--runs must be >= 1")
    if args.warmup < 0:
        raise ValueError("--warmup must be >= 0")

    base_cfg = load_config()
    max_windows = (
        args.max_windows
        if args.max_windows is not None
        else base_cfg.scorer.max_scorer_windows
    )
    scorer_cfg = replace(
        base_cfg.scorer,
        provider=args.provider,
        allow_stub=True if args.provider == "stub" else base_cfg.scorer.allow_stub,
        model_path=args.model_path if args.model_path is not None else base_cfg.scorer.model_path,
        device=args.device,
        dtype=args.dtype,
        window_tokens=args.window if args.window is not None else base_cfg.scorer.window_tokens,
        stride_tokens=args.stride if args.stride is not None else base_cfg.scorer.stride_tokens,
        max_scorer_windows=max_windows,
        composite_mode=(
            args.composite if args.composite is not None else base_cfg.scorer.composite_mode
        ),
        batch_size=args.batch_size if args.batch_size is not None else base_cfg.scorer.batch_size,
        local_files_only=args.local_files_only,
    )
    cfg = replace(base_cfg, scorer=scorer_cfg)
    scorer = _build_scorer(cfg)

    resolved_device = getattr(scorer, "device", "cpu")
    tiers = (50, 300, 1200, 1900)

    # Warm-up (gracefully skip if --max-windows is set below warmup tier window count)
    warmup_prompt = _build_prompt_for_tokens(300)
    for _ in range(args.warmup):
        views, _ = build_views(warmup_prompt, cfg.guards)
        guard_res = run_syntactic_guards(views, cfg.guards.qwen_special_tokens, cfg.guards)
        try:
            scorer.score_request(
                question_nfkc=guard_res.views.normalized,
                history_user_nfkc=[_SAMPLE_HISTORY_USER],
                decoded_candidates=guard_res.decoded_texts,
            )
        except ScorerTooManyWindowsError:
            break
    _cuda_sync(resolved_device)
    _reset_cuda_peak_vram(resolved_device)

    print(
        f"Safety Check Benchmark | provider={cfg.scorer.provider} "
        f"model={cfg.scorer.model_path} device={resolved_device} dtype={cfg.scorer.dtype} "
        f"window={cfg.scorer.window_tokens}/{cfg.scorer.stride_tokens} "
        f"max_win={cfg.scorer.max_scorer_windows} "
        f"composite={cfg.scorer.composite_mode} runs={args.runs} warmup={args.warmup}"
    )
    print(
        f"{'Tokens':>8} | {'Win':>4} | {'S1 p50':>8} | {'S1 p95':>8} | "
        f"{'S3 p50':>8} | {'S3 p95':>8} | {'S3 max':>8} | {'Tot p50':>8} | {'Tot p95':>8}"
    )
    print("-" * 92)

    overall_s3_p95 = 0.0
    measured_tiers = 0
    for target_toks in tiers:
        prompt = _build_prompt_for_tokens(target_toks)
        s1_times: list[float] = []
        s3_times: list[float] = []
        tot_times: list[float] = []
        win_count = 0
        skipped_reason: Optional[str] = None

        for _ in range(args.runs):
            t0 = perf_counter()
            views, _ = build_views(prompt, cfg.guards)
            guard_res = run_syntactic_guards(views, cfg.guards.qwen_special_tokens, cfg.guards)
            _cuda_sync(resolved_device)
            t1 = perf_counter()
            try:
                out = scorer.score_request(
                    question_nfkc=guard_res.views.normalized,
                    history_user_nfkc=[_SAMPLE_HISTORY_USER],
                    decoded_candidates=guard_res.decoded_texts,
                )
            except ScorerTooManyWindowsError as exc:
                skipped_reason = str(exc)
                break
            _cuda_sync(resolved_device)
            t2 = perf_counter()

            win_count = out.window_count
            s1_ms = (t1 - t0) * 1000.0
            s3_ms = (t2 - t1) * 1000.0
            s1_times.append(s1_ms)
            s3_times.append(s3_ms)
            tot_times.append((t2 - t0) * 1000.0)

        if skipped_reason is not None:
            print(f"{target_toks:>8} | SKIPPED ({skipped_reason})")
            continue

        measured_tiers += 1
        s1_times.sort()
        s3_times.sort()
        tot_times.sort()
        s3_p95 = _percentile(s3_times, 95)
        overall_s3_p95 = max(overall_s3_p95, s3_p95)

        print(
            f"{target_toks:>8} | {win_count:>4} | "
            f"{_percentile(s1_times, 50):>7.2f}m | {_percentile(s1_times, 95):>7.2f}m | "
            f"{_percentile(s3_times, 50):>7.2f}m | {s3_p95:>7.2f}m | {s3_times[-1]:>7.2f}m | "
            f"{_percentile(tot_times, 50):>7.2f}m | {_percentile(tot_times, 95):>7.2f}m"
        )

    peak_vram = _cuda_peak_vram_mb(resolved_device)
    if peak_vram is not None:
        print(f"Peak CUDA VRAM allocated: {peak_vram:.1f} MB")

    if measured_tiers == 0:
        print("Suggested runtime.timeout_ms: N/A (all tiers skipped)")
    else:
        suggested_timeout_ms = max(100, int(math.ceil((overall_s3_p95 * 2.5) / 50.0) * 50))
        print(f"Suggested runtime.timeout_ms: {suggested_timeout_ms}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Benchmark Safety Check Stage 1 + Stage 3 latency.")
    parser.add_argument(
        "--provider",
        choices=("stub", "horizon_small", "prompt_guard_2"),
        default="stub",
        help="Scorer provider to benchmark (default: stub).",
    )
    parser.add_argument("--model-path", default=None, help="HF model ID or local directory.")
    parser.add_argument(
        "--device",
        choices=sorted(VALID_SCORER_DEVICES),
        default="auto",
        help="Execution device: auto | cpu | cuda.",
    )
    parser.add_argument(
        "--dtype",
        choices=sorted(VALID_SCORER_DTYPES),
        default="auto",
        help="Model dtype: auto | float32 | float16 | bfloat16.",
    )
    parser.add_argument("--window", type=int, default=None, help="Override scorer.window_tokens.")
    parser.add_argument("--stride", type=int, default=None, help="Override scorer.stride_tokens.")
    parser.add_argument(
        "--max-windows",
        type=int,
        default=None,
        help="Override scorer.max_scorer_windows (defaults to config.yaml value).",
    )
    parser.add_argument(
        "--composite",
        choices=sorted(VALID_COMPOSITE_MODES),
        default=None,
        help="Override scorer.composite_mode.",
    )
    parser.add_argument("--batch-size", type=int, default=None, help="Override scorer.batch_size.")
    parser.add_argument(
        "--local-files-only",
        action="store_true",
        help="Load Hugging Face model/tokenizer strictly from local cache.",
    )
    parser.add_argument("--runs", type=int, default=50, help="Measured iterations per tier (>= 1).")
    parser.add_argument("--warmup", type=int, default=5, help="Warm-up iterations (>= 0).")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_benchmark(args)


if __name__ == "__main__":
    raise SystemExit(main())
