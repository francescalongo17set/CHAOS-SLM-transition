"""Abstract Scorer interface and deterministic StubScorer for Milestone 1."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from safety.config import ScorerConfig
from safety.unicode_views import contains_non_latin_letters, to_skeleton

_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


class ScorerTooManyWindowsError(RuntimeError):
    """Raised when Stage 3 window count exceeds max_scorer_windows (anti-DoS guard)."""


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
        if not (0.0 <= default_score <= 1.0):
            raise ValueError("default_score must be in [0.0, 1.0]")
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
        if not history_tokens or not question_tokens or self._cfg.composite_mode == "none":
            return []
        win = self._cfg.window_tokens
        half = win // 2
        if self._cfg.composite_mode == "single":
            splits = ((half, win - half),)
        else:  # triple: (192, 64), (128, 128), (64, 192) for win=256
            quarter = max(1, win // 4)
            three_quarters = win - quarter
            splits = (
                (three_quarters, quarter),
                (half, win - half),
                (quarter, three_quarters),
            )
        windows: list[list[str]] = []
        for h_len, q_len in splits:
            windows.append(list(history_tokens[-h_len:]) + list(question_tokens[:q_len]))
        return windows

    def _eval_text(self, text: str) -> float:
        raw = self._default_score if self._score_fn is None else float(self._score_fn(text))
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
