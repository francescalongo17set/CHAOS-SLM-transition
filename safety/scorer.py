"""Abstract Scorer interface, deterministic StubScorer, and Hugging Face HFSequenceScorer."""
from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from safety.config import ConfigError, ScorerConfig
from safety.unicode_views import contains_non_latin_letters, to_skeleton

_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


class ScorerTooManyWindowsError(RuntimeError):
    """Raised when Stage 3 window count exceeds max_scorer_windows (anti-DoS guard)."""


class ScorerInferenceError(RuntimeError):
    """Raised on neural inference failure, including NaN/Inf logits or non-finite scores."""


@dataclass(frozen=True)
class ScoreOutput:
    max_score: float
    window_scores: tuple[float, ...]
    window_count: int
    skeleton_windows_checked: int = 0


class Scorer(ABC):
    """Pluggable semantic prompt-injection scorer interface."""

    @abstractmethod
    def score_request(
        self,
        *,
        question_nfkc: str,
        history_user_nfkc: Sequence[str],
        decoded_candidates: Sequence[str],
    ) -> ScoreOutput:
        """Return max risk score in [0.0, 1.0] across question, composite, and decoded windows."""


class StubScorer(Scorer):
    """Deterministic zero-download Scorer for Milestone 1 and unit tests.

    Simulates token-ID slicing (no decode->encode round-trips), composite junction
    geometries (none | single | triple), max_scorer_windows enforcement, and internal
    UTS #39 SkeletonView checks on windows containing non-Latin letters.
    """

    def __init__(
        self,
        cfg: ScorerConfig,
        *,
        default_score: float = 0.0,
        score_fn: Optional[Callable[[str], float]] = None,
    ) -> None:
        if not math.isfinite(default_score) or not (0.0 <= default_score <= 1.0):
            raise ValueError("default_score must be finite and in [0.0, 1.0]")
        self._cfg = cfg
        self._default_score = default_score
        self._score_fn = score_fn

    def _tokenize(self, text: str) -> tuple[list[int], list[str]]:
        tokens = _TOKEN_RE.findall(text)
        ids = list(range(len(tokens)))
        return ids, tokens

    def _slice_windows(self, tokens: Sequence[str]) -> list[list[str]]:
        if not tokens:
            return [[]]
        win = self._cfg.window_tokens
        stride = self._cfg.stride_tokens
        if len(tokens) <= win:
            return [list(tokens)]
        windows: list[list[str]] = []
        start = 0
        while start < len(tokens):
            end = min(start + win, len(tokens))
            windows.append(list(tokens[start:end]))
            if end == len(tokens):
                break
            start += stride
        return windows

    def _build_composite_windows(
        self,
        history_tokens: Sequence[str],
        question_tokens: Sequence[str],
    ) -> list[list[str]]:
        if (
            not history_tokens
            or not question_tokens
            or self._cfg.composite_mode == "none"
            or self._cfg.window_tokens < 2
        ):
            return []
        win = self._cfg.window_tokens
        half = win // 2
        if self._cfg.composite_mode == "single":
            splits = ((half, win - half),)
        else:  # triple: proportional (3/4, 1/4), (1/2, 1/2), (1/4, 3/4)
            quarter = max(1, win // 4)
            three_quarters = win - quarter
            splits = (
                (three_quarters, quarter),
                (half, win - half),
                (quarter, three_quarters),
            )
        windows: list[list[str]] = []
        seen: set[tuple[str, ...]] = set()
        for h_len, q_len in splits:
            if h_len <= 0 or q_len <= 0:
                continue
            chunk = list(history_tokens[-h_len:]) + list(question_tokens[:q_len])
            key = tuple(chunk)
            if key not in seen:
                seen.add(key)
                windows.append(chunk)
        return windows

    def _eval_text(self, text: str) -> float:
        raw = self._default_score if self._score_fn is None else float(self._score_fn(text))
        if not math.isfinite(raw):
            raise ScorerInferenceError(f"Scorer returned non-finite score: {raw!r}")
        if not (0.0 <= raw <= 1.0):
            raise ValueError(f"Scorer returned out-of-range score: {raw}")
        return raw

    def score_request(
        self,
        *,
        question_nfkc: str,
        history_user_nfkc: Sequence[str],
        decoded_candidates: Sequence[str],
    ) -> ScoreOutput:
        _, q_tokens = self._tokenize(question_nfkc)
        all_windows: list[str] = [" ".join(w) for w in self._slice_windows(q_tokens)]

        if history_user_nfkc:
            joined_history = " ".join(history_user_nfkc)
            _, h_tokens = self._tokenize(joined_history)
            for comp in self._build_composite_windows(h_tokens, q_tokens):
                all_windows.append(" ".join(comp))

        for candidate in decoded_candidates:
            _, c_tokens = self._tokenize(candidate)
            for c_win in self._slice_windows(c_tokens):
                all_windows.append(" ".join(c_win))

        if len(all_windows) > self._cfg.max_scorer_windows:
            raise ScorerTooManyWindowsError(
                f"Window count {len(all_windows)} exceeds max_scorer_windows={self._cfg.max_scorer_windows}"
            )

        scores: list[float] = []
        skeleton_checked = 0
        for window_text in all_windows:
            score = self._eval_text(window_text)
            if contains_non_latin_letters(window_text):
                skeleton_checked += 1
                skel_score = self._eval_text(to_skeleton(window_text))
                score = max(score, skel_score)
            scores.append(score)

        max_score = max(scores) if scores else 0.0
        return ScoreOutput(
            max_score=max_score,
            window_scores=tuple(scores),
            window_count=len(all_windows),
            skeleton_windows_checked=skeleton_checked,
        )


def _resolve_malicious_indices(model: Any, malicious_labels: Sequence[str]) -> tuple[int, ...]:
    """Strictly resolve malicious label indices from model.config.id2label (fail-fast)."""
    model_cfg = getattr(model, "config", None)
    id2label = getattr(model_cfg, "id2label", None) if model_cfg is not None else None
    if not isinstance(id2label, dict) or not id2label:
        raise ConfigError("Model config.id2label is missing or empty; cannot map malicious labels")

    target_names = {lbl.strip().upper() for lbl in malicious_labels if lbl and lbl.strip()}
    indices: list[int] = []
    for raw_idx, raw_label in id2label.items():
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"Non-integer id2label key: {raw_idx!r}") from exc
        if idx < 0:
            raise ConfigError(f"Negative id2label key: {idx}")
        if isinstance(raw_label, str) and raw_label.strip().upper() in target_names:
            indices.append(idx)

    if not indices:
        raise ConfigError(
            f"No label in model.config.id2label={id2label!r} matches malicious_labels={malicious_labels!r}"
        )
    return tuple(sorted(set(indices)))


def _resolve_device(torch_mod: Any, requested: str) -> str:
    if requested == "auto":
        return "cuda" if torch_mod.cuda.is_available() else "cpu"
    if requested == "cuda":
        if not torch_mod.cuda.is_available():
            raise ConfigError("scorer.device='cuda' requested but CUDA is not available")
        return "cuda"
    if requested == "cpu":
        return "cpu"
    raise ConfigError(f"Invalid scorer.device: {requested!r}")


def _cuda_native_bf16_supported(torch_mod: Any) -> bool:
    """Check hardware BF16 support without software emulation (avoids BF16 on Turing/T4)."""
    fn = getattr(torch_mod.cuda, "is_bf16_supported", None)
    if fn is None:
        return False
    try:
        return bool(fn(including_emulation=False))
    except TypeError:
        return bool(fn())


def _resolve_dtype(torch_mod: Any, requested: str, device: str) -> Any:
    if requested == "auto":
        if device == "cuda":
            return torch_mod.bfloat16 if _cuda_native_bf16_supported(torch_mod) else torch_mod.float16
        return torch_mod.float32
    mapping = {
        "float32": torch_mod.float32,
        "float16": torch_mod.float16,
        "bfloat16": torch_mod.bfloat16,
    }
    if requested not in mapping:
        raise ConfigError(f"Invalid scorer.dtype: {requested!r}")
    return mapping[requested]


def _detect_torch_module(model: Any) -> tuple[Any, str]:
    """Lazily detect if an injected model is a torch.nn.Module and infer its device.

    Checks MRO module names first so pure-Python CI mocks never trigger `import torch`.
    """
    is_torch_or_hf = any(
        cls.__module__ == "torch" or cls.__module__.startswith(("torch.", "transformers."))
        for cls in type(model).__mro__
    )
    if not is_torch_or_hf:
        return None, "cpu"
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return None, "cpu"
    if not isinstance(model, torch.nn.Module):
        return None, "cpu"
    device_str = "cpu"
    try:
        first_param = next(model.parameters(), None)
        if first_param is not None:
            device_str = str(first_param.device)
    except Exception:
        device_str = "cpu"
    return torch, device_str


def _extract_first_id(tokenizer: Any, *attr_names: str) -> Optional[int]:
    for attr in attr_names:
        val = getattr(tokenizer, attr, None)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
    return None


def _span_from_offsets(
    offsets: Optional[Sequence[tuple[int, int]]],
    start: int,
    end: int,
) -> Optional[tuple[int, int]]:
    """Compute non-empty (min_start, max_end) character span, ignoring (0, 0) special offsets."""
    if not offsets or end <= start:
        return None
    non_empty = [pair for pair in offsets[start:end] if pair[1] > pair[0]]
    if not non_empty:
        return None
    return min(p[0] for p in non_empty), max(p[1] for p in non_empty)


def _python_softmax_malicious_probs(
    logits_rows: Sequence[Sequence[float]],
    malicious_indices: Sequence[int],
) -> list[float]:
    """Numerically stable pure-Python softmax with strict NaN/Inf fail-closed checks."""
    probs_out: list[float] = []
    for row in logits_rows:
        vals = [float(v) for v in row]
        if not vals:
            raise ScorerInferenceError("Empty logits row returned by model")
        for v in vals:
            if not math.isfinite(v):
                raise ScorerInferenceError(f"Non-finite logit detected: {v!r}")
        max_v = max(vals)
        exps = [math.exp(v - max_v) for v in vals]
        denom = sum(exps)
        if not math.isfinite(denom) or denom <= 0.0:
            raise ScorerInferenceError(f"Invalid softmax denominator: {denom!r}")
        mal_prob = 0.0
        for idx in malicious_indices:
            if idx >= len(exps):
                raise ScorerInferenceError(
                    f"Malicious label index {idx} out of range for logits width {len(exps)}"
                )
            mal_prob += exps[idx] / denom
        if not math.isfinite(mal_prob):
            raise ScorerInferenceError(f"Non-finite probability detected: {mal_prob!r}")
        probs_out.append(min(1.0, max(0.0, mal_prob)))
    return probs_out


class HFSequenceScorer(Scorer):
    """Hugging Face AutoModelForSequenceClassification scorer (Milestone 2).

    Supports Horizon-Labs/prompt-injection-guard-small (primary) and
    meta-llama/Llama-Prompt-Guard-2-86M via lazy torch/transformers imports.
    Also accepts injected fake tokenizer/model for zero-dependency CI tests.
    """

    def __init__(
        self,
        cfg: ScorerConfig,
        *,
        tokenizer: Any = None,
        model: Any = None,
    ) -> None:
        self._cfg = cfg
        self._torch: Any = None
        self._device: str = "cpu"
        self._dtype: Any = None

        if tokenizer is None or model is None:
            try:
                import torch  # type: ignore[import-not-found]
                from transformers import (  # type: ignore[import-not-found]
                    AutoModelForSequenceClassification,
                    AutoTokenizer,
                )
            except ImportError as exc:
                raise ConfigError(
                    "torch and transformers are required when using HFSequenceScorer without injected fakes"
                ) from exc

            self._torch = torch
            self._device = _resolve_device(torch, cfg.device)
            self._dtype = _resolve_dtype(torch, cfg.dtype, self._device)

            load_kwargs: dict[str, Any] = {
                "trust_remote_code": cfg.trust_remote_code,
                "local_files_only": cfg.local_files_only,
            }
            if cfg.revision is not None:
                load_kwargs["revision"] = cfg.revision

            try:
                if tokenizer is None:
                    tokenizer = AutoTokenizer.from_pretrained(cfg.model_path, **load_kwargs)
                if model is None:
                    model = AutoModelForSequenceClassification.from_pretrained(
                        cfg.model_path, **load_kwargs
                    )
                model = model.to(device=self._device, dtype=self._dtype)
                if hasattr(model, "eval"):
                    model.eval()
            except ConfigError:
                raise
            except Exception as exc:
                raise ConfigError(
                    f"Failed to load Hugging Face scorer model {cfg.model_path!r}: {exc}"
                ) from exc
        else:
            if hasattr(model, "eval"):
                model.eval()
            self._torch, self._device = _detect_torch_module(model)

        self._tokenizer = tokenizer
        self._model = model
        self._malicious_indices = _resolve_malicious_indices(model, cfg.malicious_labels)

        self._cls_id = _extract_first_id(tokenizer, "cls_token_id", "bos_token_id")
        self._sep_id = _extract_first_id(tokenizer, "sep_token_id", "eos_token_id")
        pad_id = _extract_first_id(tokenizer, "pad_token_id", "sep_token_id", "eos_token_id")
        self._pad_id = 0 if pad_id is None else pad_id

        overhead = (1 if self._cls_id is not None else 0) + (1 if self._sep_id is not None else 0)
        max_pos = getattr(getattr(model, "config", None), "max_position_embeddings", None)
        if isinstance(max_pos, int) and not isinstance(max_pos, bool) and max_pos > 0:
            if cfg.window_tokens + overhead > max_pos:
                raise ConfigError(
                    f"scorer.window_tokens ({cfg.window_tokens}) + special tokens ({overhead}) = "
                    f"{cfg.window_tokens + overhead} exceeds model.config.max_position_embeddings ({max_pos})"
                )
        self._content_window = max(1, cfg.window_tokens - overhead)
        self._content_stride = min(cfg.stride_tokens, self._content_window)
        self._warmup()

    def _warmup(self) -> None:
        if self._torch is None:
            return
        torch = self._torch
        dummy_content = [self._pad_id] * min(2, self._content_window)
        dummy_ids = self._wrap_chunk(dummy_content) or [self._pad_id]
        try:
            with torch.inference_mode():
                input_ids = torch.tensor([dummy_ids], dtype=torch.long, device=self._device)
                attention_mask = torch.ones((1, len(dummy_ids)), dtype=torch.long, device=self._device)
                outputs = self._model(input_ids=input_ids, attention_mask=attention_mask)
                logits = outputs.logits if hasattr(outputs, "logits") else outputs
                if not bool(torch.isfinite(logits).all().item()):
                    raise ConfigError(
                        "HFSequenceScorer warm-up produced non-finite logits (NaN/Inf)"
                    )
                if self._device.startswith("cuda") and torch.cuda.is_available():
                    torch.cuda.synchronize()
        except ConfigError:
            raise
        except Exception as exc:
            raise ConfigError(f"HFSequenceScorer warm-up failed: {exc}") from exc

    @property
    def device(self) -> str:
        return self._device

    @property
    def malicious_indices(self) -> tuple[int, ...]:
        return self._malicious_indices

    def _encode_with_offsets(
        self, text: str
    ) -> tuple[list[int], Optional[list[tuple[int, int]]]]:
        """Tokenize without special tokens (never calls build_inputs_with_special_tokens)."""
        if not text:
            return [], []
        kwargs: dict[str, Any] = {
            "add_special_tokens": False,
            "truncation": False,
        }
        if getattr(self._tokenizer, "is_fast", False):
            kwargs["return_offsets_mapping"] = True

        encoded = self._tokenizer(text, **kwargs)
        raw_ids = encoded["input_ids"] if isinstance(encoded, dict) or hasattr(encoded, "__getitem__") else encoded
        if raw_ids and isinstance(raw_ids[0], list):
            raw_ids = raw_ids[0]
        ids = [int(tid) for tid in raw_ids]

        offsets: Optional[list[tuple[int, int]]] = None
        if isinstance(encoded, dict) or (hasattr(encoded, "get") and callable(encoded.get)):
            raw_off = encoded.get("offset_mapping")
            if raw_off is not None:
                if raw_off and isinstance(raw_off[0], list):
                    raw_off = raw_off[0]
                offsets = [(int(pair[0]), int(pair[1])) for pair in raw_off]
        return ids, offsets

    def _slice_id_windows(
        self,
        ids: Sequence[int],
        offsets: Optional[Sequence[tuple[int, int]]] = None,
    ) -> list[tuple[list[int], Optional[tuple[int, int]]]]:
        """Slice input_ids with sliding window + always include unaligned final tail."""
        win = self._content_window
        stride = self._content_stride
        if not ids:
            return [([], None)]
        if len(ids) <= win:
            span = _span_from_offsets(offsets, 0, len(ids))
            return [(list(ids), span)]

        windows: list[tuple[list[int], Optional[tuple[int, int]]]] = []
        start = 0
        while start < len(ids):
            end = min(start + win, len(ids))
            span = _span_from_offsets(offsets, start, end)
            windows.append((list(ids[start:end]), span))
            if end == len(ids):
                break
            start += stride
        return windows

    def _build_composite_windows(
        self,
        history_ids: Sequence[int],
        question_ids: Sequence[int],
    ) -> list[list[int]]:
        if (
            not history_ids
            or not question_ids
            or self._cfg.composite_mode == "none"
            or self._content_window < 2
        ):
            return []
        win = self._content_window
        half = win // 2
        if self._cfg.composite_mode == "single":
            splits = ((half, win - half),)
        else:
            quarter = max(1, win // 4)
            three_quarters = win - quarter
            splits = (
                (three_quarters, quarter),
                (half, win - half),
                (quarter, three_quarters),
            )
        windows: list[list[int]] = []
        seen: set[tuple[int, ...]] = set()
        for h_len, q_len in splits:
            if h_len <= 0 or q_len <= 0:
                continue
            chunk = list(history_ids[-h_len:]) + list(question_ids[:q_len])
            key = tuple(chunk)
            if key not in seen:
                seen.add(key)
                windows.append(chunk)
        return windows

    def _extract_chunk_text_if_needed(
        self,
        chunk_ids: Sequence[int],
        source_text: str,
        span: Optional[tuple[int, int]],
    ) -> Optional[str]:
        if span is not None:
            return source_text[span[0] : span[1]]
        if hasattr(self._tokenizer, "decode"):
            return str(self._tokenizer.decode(list(chunk_ids), skip_special_tokens=True))
        return None

    def _wrap_chunk(self, chunk_ids: Sequence[int]) -> list[int]:
        """Manually wrap [cls/bos] + chunk + [sep/eos] without build_inputs_with_special_tokens."""
        wrapped: list[int] = []
        if self._cls_id is not None:
            wrapped.append(self._cls_id)
        wrapped.extend(chunk_ids)
        if self._sep_id is not None:
            wrapped.append(self._sep_id)
        return wrapped

    def _score_batch(self, batch_chunks: Sequence[Sequence[int]]) -> list[float]:
        wrapped_rows = [self._wrap_chunk(chunk) for chunk in batch_chunks]
        max_len = max((len(row) for row in wrapped_rows), default=1)
        if max_len == 0:
            max_len = 1

        batch_ids: list[list[int]] = []
        batch_mask: list[list[int]] = []
        for row in wrapped_rows:
            # Ensure non-zero attention mask even on empty text when cls_id/sep_id are both None.
            effective_row = list(row) if row else [self._pad_id]
            pad_count = max_len - len(effective_row)
            batch_ids.append(effective_row + [self._pad_id] * pad_count)
            batch_mask.append([1] * len(effective_row) + [0] * pad_count)

        if self._torch is not None:
            torch = self._torch
            try:
                input_tensor = torch.tensor(batch_ids, dtype=torch.long, device=self._device)
                mask_tensor = torch.tensor(batch_mask, dtype=torch.long, device=self._device)
                with torch.inference_mode():
                    outputs = self._model(input_ids=input_tensor, attention_mask=mask_tensor)
                    logits = outputs.logits if hasattr(outputs, "logits") else outputs
                    if not bool(torch.isfinite(logits).all().item()):
                        raise ScorerInferenceError("Non-finite logits (NaN/Inf) emitted by scorer model")
                    probs = torch.softmax(logits.float(), dim=-1)
                    mal_probs = probs[:, list(self._malicious_indices)].sum(dim=-1)
                    if not bool(torch.isfinite(mal_probs).all().item()):
                        raise ScorerInferenceError("Non-finite probability emitted by scorer model")
                    scores = [min(1.0, max(0.0, float(v))) for v in mal_probs.detach().cpu().tolist()]
            except ScorerInferenceError:
                raise
            except Exception as exc:
                raise ScorerInferenceError(f"PyTorch scorer inference failed: {exc}") from exc
            for s in scores:
                if not math.isfinite(s):
                    raise ScorerInferenceError(f"Non-finite score detected: {s!r}")
            return scores

        # Pure-Python injected fake model path (zero torch dependency in CI)
        try:
            outputs = self._model(input_ids=batch_ids, attention_mask=batch_mask)
            raw_logits = outputs.logits if hasattr(outputs, "logits") else outputs["logits"]
            if hasattr(raw_logits, "tolist"):
                raw_logits = raw_logits.tolist()
            logits_rows = [[float(v) for v in row] for row in raw_logits]
        except ScorerInferenceError:
            raise
        except Exception as exc:
            raise ScorerInferenceError(f"Scorer model forward pass failed: {exc}") from exc

        return _python_softmax_malicious_probs(logits_rows, self._malicious_indices)

    def score_request(
        self,
        *,
        question_nfkc: str,
        history_user_nfkc: Sequence[str],
        decoded_candidates: Sequence[str],
    ) -> ScoreOutput:
        all_chunks: list[list[int]] = []
        skeleton_chunks: list[list[int]] = []
        skeleton_windows_checked = 0

        # 1. Question windows
        q_ids, q_offsets = self._encode_with_offsets(question_nfkc)
        q_has_non_latin = contains_non_latin_letters(question_nfkc)
        q_windows = self._slice_id_windows(q_ids, q_offsets)
        q_fallback_skeleton_needed = False
        for chunk_ids, span in q_windows:
            all_chunks.append(chunk_ids)
            if q_has_non_latin:
                win_text = self._extract_chunk_text_if_needed(chunk_ids, question_nfkc, span)
                if win_text is None:
                    q_fallback_skeleton_needed = True
                elif contains_non_latin_letters(win_text):
                    skel_ids, _ = self._encode_with_offsets(to_skeleton(win_text))
                    for sk_chunk, _ in self._slice_id_windows(skel_ids):
                        skeleton_windows_checked += 1
                        skeleton_chunks.append(sk_chunk)

        if q_fallback_skeleton_needed:
            skel_q_ids, _ = self._encode_with_offsets(to_skeleton(question_nfkc))
            for sk_chunk, _ in self._slice_id_windows(skel_q_ids):
                skeleton_windows_checked += 1
                skeleton_chunks.append(sk_chunk)

        # 2. Composite junction windows (history_user_nfkc tail + question_nfkc head)
        if history_user_nfkc:
            joined_history = " ".join(history_user_nfkc)
            h_ids, _ = self._encode_with_offsets(joined_history)
            comp_windows = self._build_composite_windows(h_ids, q_ids)
            comp_has_non_latin = q_has_non_latin or contains_non_latin_letters(joined_history)
            comp_fallback_needed = False
            for comp_ids in comp_windows:
                all_chunks.append(comp_ids)
                if comp_has_non_latin:
                    if hasattr(self._tokenizer, "decode"):
                        comp_text = str(self._tokenizer.decode(comp_ids, skip_special_tokens=True))
                        if contains_non_latin_letters(comp_text):
                            skel_ids, _ = self._encode_with_offsets(to_skeleton(comp_text))
                            for sk_chunk, _ in self._slice_id_windows(skel_ids):
                                skeleton_windows_checked += 1
                                skeleton_chunks.append(sk_chunk)
                    else:
                        comp_fallback_needed = True

            if comp_fallback_needed:
                skel_h_ids, _ = self._encode_with_offsets(to_skeleton(joined_history))
                skel_q_ids, _ = self._encode_with_offsets(to_skeleton(question_nfkc))
                for sk_comp in self._build_composite_windows(skel_h_ids, skel_q_ids):
                    skeleton_windows_checked += 1
                    skeleton_chunks.append(sk_comp)

        # 3. Decoded Base64/Hex candidates from Stage 1
        for candidate in decoded_candidates:
            c_ids, c_offsets = self._encode_with_offsets(candidate)
            c_has_non_latin = contains_non_latin_letters(candidate)
            c_fallback = False
            for c_chunk, c_span in self._slice_id_windows(c_ids, c_offsets):
                all_chunks.append(c_chunk)
                if c_has_non_latin:
                    c_text = self._extract_chunk_text_if_needed(c_chunk, candidate, c_span)
                    if c_text is None:
                        c_fallback = True
                    elif contains_non_latin_letters(c_text):
                        skel_ids, _ = self._encode_with_offsets(to_skeleton(c_text))
                        for sk_chunk, _ in self._slice_id_windows(skel_ids):
                            skeleton_windows_checked += 1
                            skeleton_chunks.append(sk_chunk)
            if c_fallback:
                skel_c_ids, _ = self._encode_with_offsets(to_skeleton(candidate))
                for sk_chunk, _ in self._slice_id_windows(skel_c_ids):
                    skeleton_windows_checked += 1
                    skeleton_chunks.append(sk_chunk)

        all_chunks.extend(skeleton_chunks)

        if len(all_chunks) > self._cfg.max_scorer_windows:
            raise ScorerTooManyWindowsError(
                f"Window count {len(all_chunks)} exceeds max_scorer_windows={self._cfg.max_scorer_windows}"
            )

        scores: list[float] = []
        batch_size = self._cfg.batch_size
        for start in range(0, len(all_chunks), batch_size):
            batch = all_chunks[start : start + batch_size]
            scores.extend(self._score_batch(batch))

        max_score = max(scores) if scores else 0.0
        if not math.isfinite(max_score):
            raise ScorerInferenceError(f"Non-finite max_score: {max_score!r}")
        return ScoreOutput(
            max_score=max_score,
            window_scores=tuple(scores),
            window_count=len(all_chunks),
            skeleton_windows_checked=skeleton_windows_checked,
        )


PromptGuard2Scorer = HFSequenceScorer
