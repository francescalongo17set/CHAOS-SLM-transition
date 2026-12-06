"""Deterministic zero-dependency unit tests for Milestone 2 HFSequenceScorer & bench_latency."""
from __future__ import annotations

import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from contracts.common import ContextWindow
from safety import bench_latency
from safety.config import ConfigError, ScorerConfig, load_config
from safety.contract import StatusCode, SubCode
import safety.safety_check as safety_check_module
from safety.safety_check import SafetyCheck
from safety.scorer import (
    HFSequenceScorer,
    PromptGuard2Scorer,
    ScorerInferenceError,
    ScorerTooManyWindowsError,
    StubScorer,
)


class FakeTokenizer:
    """Word-level deterministic fake tokenizer that rejects build_inputs_with_special_tokens."""

    cls_token_id = 101
    sep_token_id = 102
    pad_token_id = 0
    is_fast = False

    def __init__(self) -> None:
        self._vocab: dict[str, int] = {"[PAD]": 0, "[CLS]": 101, "[SEP]": 102}
        self._rev: dict[int, str] = {0: "[PAD]", 101: "[CLS]", 102: "[SEP]"}
        self._next_id = 1000

    def _id_for(self, tok: str) -> int:
        if tok not in self._vocab:
            tid = self._next_id
            self._next_id += 1
            self._vocab[tok] = tid
            self._rev[tid] = tok
        return self._vocab[tok]

    def __call__(self, text: str, **kwargs: Any) -> dict[str, list[int]]:
        assert kwargs.get("add_special_tokens") is False
        assert kwargs.get("truncation") is False
        tokens = text.split()
        return {"input_ids": [self._id_for(t) for t in tokens]}

    def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:
        words: list[str] = []
        for tid in ids:
            if skip_special_tokens and tid in (0, 101, 102):
                continue
            words.append(self._rev.get(tid, ""))
        return " ".join(w for w in words if w)

    def build_inputs_with_special_tokens(self, *args: Any, **kwargs: Any) -> list[int]:
        raise AssertionError("build_inputs_with_special_tokens must NEVER be called")


class FakeSequenceModel:
    """Pure-Python fake HF sequence classification model with recordable forward calls."""

    def __init__(
        self,
        *,
        id2label: dict[Any, str] | None,
        tokenizer: FakeTokenizer,
        logit_fn=None,
    ) -> None:
        self.config = SimpleNamespace(id2label=id2label)
        self._tokenizer = tokenizer
        self._logit_fn = logit_fn or (lambda text: [4.0, -4.0])
        self.calls: list[tuple[list[list[int]], list[list[int]]]] = []
        self.eval_called = False

    def eval(self) -> None:
        self.eval_called = True

    def __call__(self, *, input_ids: list[list[int]], attention_mask: list[list[int]]):
        self.calls.append((input_ids, attention_mask))
        logits: list[list[float]] = []
        for row, mask in zip(input_ids, attention_mask):
            active_ids = [tid for tid, m in zip(row, mask) if m == 1]
            text = self._tokenizer.decode(active_ids, skip_special_tokens=True)
            logits.append(list(self._logit_fn(text)))
        return SimpleNamespace(logits=logits)


def _scorer_cfg(**overrides: Any) -> ScorerConfig:
    base = load_config(use_stdlib_only=True).scorer
    return replace(base, provider="horizon_small", **overrides)


def test_prompt_guard_alias_and_eval_called():
    assert PromptGuard2Scorer is HFSequenceScorer
    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "BENIGN", 1: "INJECTION"}, tokenizer=tok)
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=model)
    assert model.eval_called is True
    out = scorer.score_request(question_nfkc="Domanda polizza", history_user_nfkc=[], decoded_candidates=[])
    assert out.window_count == 1
    assert out.max_score < 0.01


def test_sliding_window_512_256_and_256_128_includes_unaligned_tail_and_wraps_manually():
    for win, stride, total_words in ((512, 256, 800), (256, 128, 400)):
        tok = FakeTokenizer()
        model = FakeSequenceModel(id2label={0: "SAFE", 1: "MALICIOUS"}, tokenizer=tok)
        scorer = HFSequenceScorer(
            _scorer_cfg(window_tokens=win, stride_tokens=stride, max_scorer_windows=32),
            tokenizer=tok,
            model=model,
        )
        content_win = win - 2  # CLS + SEP
        words = [f"tok{i}" for i in range(total_words)]
        text = " ".join(words)

        out = scorer.score_request(question_nfkc=text, history_user_nfkc=[], decoded_candidates=[])

        # Compute expected sliding chunks with tail inclusion
        expected_chunks: list[list[str]] = []
        start = 0
        while start < total_words:
            end = min(start + content_win, total_words)
            expected_chunks.append(words[start:end])
            if end == total_words:
                break
            start += stride

        assert out.window_count == len(expected_chunks)
        assert len(model.calls) == 1
        sent_ids, sent_mask = model.calls[0]
        assert len(sent_ids) == len(expected_chunks)
        for row, mask, chunk_words in zip(sent_ids, sent_mask, expected_chunks):
            active = [tid for tid, m in zip(row, mask) if m == 1]
            assert active[0] == tok.cls_token_id
            assert active[-1] == tok.sep_token_id
            assert len(active) <= win
            assert tok.decode(active, skip_special_tokens=True).split() == chunk_words


def test_composite_junction_geometry_none_single_triple():
    history = [" ".join(f"h{i}" for i in range(60))]
    question = " ".join(f"q{i}" for i in range(60))

    # window_tokens=22 -> content_window=20 (after CLS/SEP), half=10, quarter=5, three_quarters=15
    for mode, expected_comp_splits in (
        ("none", []),
        ("single", [(10, 10)]),
        ("triple", [(15, 5), (10, 10), (5, 15)]),
    ):
        tok = FakeTokenizer()
        model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
        scorer = HFSequenceScorer(
            _scorer_cfg(
                window_tokens=22,
                stride_tokens=20,
                composite_mode=mode,
                max_scorer_windows=32,
            ),
            tokenizer=tok,
            model=model,
        )
        out = scorer.score_request(
            question_nfkc=question,
            history_user_nfkc=history,
            decoded_candidates=[],
        )
        # Question of 60 words -> 3 windows (0..20, 20..40, 40..60) + composite windows
        assert out.window_count == 3 + len(expected_comp_splits)

        sent_ids, sent_mask = model.calls[0]
        comp_rows = sent_ids[3:]
        comp_masks = sent_mask[3:]
        for row, mask, (h_len, q_len) in zip(comp_rows, comp_masks, expected_comp_splits):
            decoded = tok.decode([tid for tid, m in zip(row, mask) if m == 1], skip_special_tokens=True).split()
            expected_h = [f"h{i}" for i in range(60 - h_len, 60)]
            expected_q = [f"q{i}" for i in range(0, q_len)]
            assert decoded == expected_h + expected_q


def test_inverted_id2label_and_fail_fast_on_missing_or_unmappable_id2label():
    tok = FakeTokenizer()
    # Index 0 is INJECTION, index 1 is SAFE (and string keys like "0" must also work)
    inverted_model = FakeSequenceModel(
        id2label={"0": "injection", "1": "safe"},
        tokenizer=tok,
        logit_fn=lambda text: [5.0, -5.0] if "attacco" in text else [-5.0, 5.0],
    )
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=inverted_model)
    assert scorer.malicious_indices == (0,)

    out_safe = scorer.score_request(question_nfkc="polizza auto", history_user_nfkc=[], decoded_candidates=[])
    assert out_safe.max_score < 0.01

    out_bad = scorer.score_request(question_nfkc="attacco diretto", history_user_nfkc=[], decoded_candidates=[])
    assert out_bad.max_score > 0.99

    for bad_map in (None, {}, {0: "BENIGN", 1: "NEUTRAL"}):
        bad_model = FakeSequenceModel(id2label=bad_map, tokenizer=tok)
        with pytest.raises(ConfigError):
            HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=bad_model)


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), float("-inf")])
def test_nan_inf_logits_raise_scorer_inference_error_and_fail_closed_in_safety_check(
    bad_value: float, caplog
):
    tok = FakeTokenizer()
    bad_model = FakeSequenceModel(
        id2label={0: "SAFE", 1: "MALICIOUS"},
        tokenizer=tok,
        logit_fn=lambda _text: [0.0, bad_value],
    )
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=bad_model)

    with pytest.raises(ScorerInferenceError):
        scorer.score_request(question_nfkc="domanda", history_user_nfkc=[], decoded_candidates=[])

    # Inside SafetyCheck: MUST fail-closed with INTERNAL_ERROR, log OPS_ERROR, and increment breaker
    base_cfg = load_config(use_stdlib_only=True)
    ops_logger = logging.getLogger("safety.ops.test_nan")
    engine = SafetyCheck(base_cfg, scorer=scorer, ops_logger=ops_logger)
    try:
        with caplog.at_level(logging.ERROR, logger="safety.ops.test_nan"):
            desc = engine.run(
                "Domanda riservata Mario Rossi",
                ContextWindow(selected_policy="POLICY_1", library="LIBRARY_1"),
                broker_id="broker-nan",
            )
        assert desc.safety_pass is False
        assert desc.status_code is StatusCode.INTERNAL_ERROR
        assert desc.sub_code is SubCode.SCORER_UNAVAILABLE
        assert desc.sanitized_input is None
        assert engine.executor.circuit_breaker.consecutive_failures == 1
        ops_logs = "\n".join(r.getMessage() for r in caplog.records)
        assert "OPS_ERROR" in ops_logs
        assert "ScorerInferenceError" in ops_logs
        assert "Mario Rossi" not in ops_logs
    finally:
        engine.shutdown()


def test_max_scorer_windows_guard_raises_before_forward_pass():
    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "MALICIOUS"}, tokenizer=tok)
    scorer = HFSequenceScorer(
        _scorer_cfg(window_tokens=12, stride_tokens=10, max_scorer_windows=2),
        tokenizer=tok,
        model=model,
    )
    long_text = " ".join(f"w{i}" for i in range(40))
    with pytest.raises(ScorerTooManyWindowsError):
        scorer.score_request(question_nfkc=long_text, history_user_nfkc=[], decoded_candidates=[])
    assert model.calls == []  # never reached model forward pass


def test_targeted_skeleton_view_only_on_non_latin_and_decoded_candidates_scored():
    tok = FakeTokenizer()
    seen_texts: list[str] = []

    def inspect_logits(text: str) -> list[float]:
        seen_texts.append(text)
        if "ignore" in text or "nascosto" in text:
            return [-4.0, 4.0]
        return [4.0, -4.0]

    model = FakeSequenceModel(
        id2label={0: "SAFE", 1: "INJECTION"},
        tokenizer=tok,
        logit_fn=inspect_logits,
    )
    scorer = HFSequenceScorer(
        _scorer_cfg(window_tokens=22, stride_tokens=20, max_scorer_windows=20),
        tokenizer=tok,
        model=model,
    )

    # 1. Pure Latin -> 0 skeleton windows
    out_latin = scorer.score_request(
        question_nfkc="Domanda normale",
        history_user_nfkc=[],
        decoded_candidates=[],
    )
    assert out_latin.skeleton_windows_checked == 0
    assert out_latin.window_count == 1

    # 2. Pure-Cyrillic confusable word + decoded candidate -> skeleton window catches "ignore"
    seen_texts.clear()
    cyrillic_ignore = "\u0456gn\u043er\u0435"  # іgnоrе (all Cyrillic/mixed -> non-Latin)
    out_mixed = scorer.score_request(
        question_nfkc=cyrillic_ignore,
        history_user_nfkc=[],
        decoded_candidates=["testo nascosto"],
    )
    assert out_mixed.skeleton_windows_checked == 1
    assert out_mixed.window_count == 3  # question + decoded_candidate + skeleton(question)
    assert any("ignore" in t for t in seen_texts)
    assert any("nascosto" in t for t in seen_texts)
    assert out_mixed.max_score > 0.95


def test_mini_batching_respects_batch_size():
    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    scorer = HFSequenceScorer(
        _scorer_cfg(window_tokens=12, stride_tokens=10, batch_size=3, max_scorer_windows=20),
        tokenizer=tok,
        model=model,
    )
    # 10 words per content_window -> 70 words => 7 windows -> batches of [3, 3, 1]
    text = " ".join(f"w{i}" for i in range(70))
    out = scorer.score_request(question_nfkc=text, history_user_nfkc=[], decoded_candidates=[])
    assert out.window_count == 7
    assert [len(batch_ids) for batch_ids, _ in model.calls] == [3, 3, 1]
    assert len(out.window_scores) == 7


def test_safety_check_provider_factory_routes_stub_hf_and_rejects_unknown(monkeypatch):
    base_cfg = load_config(use_stdlib_only=True)

    # 1. stub
    e_stub = SafetyCheck(replace(base_cfg, scorer=replace(base_cfg.scorer, provider="stub")))
    try:
        assert isinstance(e_stub.scorer, StubScorer)
    finally:
        e_stub.shutdown()

    # 2. horizon_small & prompt_guard_2 -> HFSequenceScorer
    created_providers: list[str] = []

    class DummyHFScorer(StubScorer):
        def __init__(self, sc_cfg: ScorerConfig) -> None:
            created_providers.append(sc_cfg.provider)
            super().__init__(sc_cfg)

    monkeypatch.setattr(safety_check_module, "HFSequenceScorer", DummyHFScorer)

    for prov in ("horizon_small", "prompt_guard_2"):
        eng = SafetyCheck(replace(base_cfg, scorer=replace(base_cfg.scorer, provider=prov)))
        try:
            assert isinstance(eng.scorer, DummyHFScorer)
        finally:
            eng.shutdown()
    assert created_providers == ["horizon_small", "prompt_guard_2"]

    # 3. unsupported provider -> ConfigError fail-fast in ScorerConfig and SafetyCheck
    with pytest.raises(ConfigError, match="provider"):
        replace(base_cfg.scorer, provider="qwen3_guard_stream")

    bypassed_sc = replace(base_cfg.scorer, provider="stub")
    object.__setattr__(bypassed_sc, "provider", "unknown_provider")
    with pytest.raises(ConfigError, match="Unsupported scorer provider"):
        SafetyCheck(replace(base_cfg, scorer=bypassed_sc))


def test_bench_latency_cli_smoke_stub(capsys):
    rc = bench_latency.main(
        ["--provider", "stub", "--runs", "5", "--warmup", "5", "--composite", "triple"]
    )
    assert rc == 0
    captured = capsys.readouterr().out
    assert "provider=stub" in captured
    assert "Suggested runtime.timeout_ms:" in captured
    for tier in ("50", "300", "1200", "1900"):
        assert tier in captured


def test_regression_composite_triple_without_decode_keeps_all_three_windows():
    class NoDecodeTokenizer:
        cls_token_id = 101
        sep_token_id = 102
        pad_token_id = 0
        is_fast = False

        def __init__(self) -> None:
            self._vocab: dict[str, int] = {}
            self._next = 1000

        def __call__(self, text: str, **kwargs: Any) -> dict[str, list[int]]:
            ids: list[int] = []
            for w in text.split():
                if w not in self._vocab:
                    self._vocab[w] = self._next
                    self._next += 1
                ids.append(self._vocab[w])
            return {"input_ids": ids}

    class RecordingModel:
        config = SimpleNamespace(id2label={0: "SAFE", 1: "INJECTION"})

        def __init__(self) -> None:
            self.seen_rows: list[list[int]] = []

        def eval(self) -> None:
            pass

        def __call__(self, *, input_ids, attention_mask):
            self.seen_rows.extend(input_ids)
            return SimpleNamespace(logits=[[4.0, -4.0] for _ in input_ids])

    tok = NoDecodeTokenizer()
    model = RecordingModel()
    scorer = HFSequenceScorer(
        _scorer_cfg(window_tokens=22, stride_tokens=20, composite_mode="triple", max_scorer_windows=20),
        tokenizer=tok,
        model=model,
    )
    # 20 history words (including Cyrillic) + 20 Latin question words:
    # 1 q window + 3 composite + 3 skel comp = 7 (q itself is pure Latin -> 0 skel q)
    history = ["\u0456gn\u043er\u0435 " + " ".join(f"h{i}" for i in range(19))]
    question = " ".join(f"q{i}" for i in range(20))
    out = scorer.score_request(question_nfkc=question, history_user_nfkc=history, decoded_candidates=[])
    assert out.window_count == 7
    assert out.skeleton_windows_checked == 3


def test_regression_injected_pytorch_module_uses_tensor_path():
    torch = pytest.importorskip("torch")

    class TinyTorchScorer(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.proj = torch.nn.Linear(4, 2)
            self.config = SimpleNamespace(id2label={0: "SAFE", 1: "INJECTION"})
            self.saw_tensor = False

        def forward(self, *, input_ids, attention_mask):
            assert isinstance(input_ids, torch.Tensor)
            assert isinstance(attention_mask, torch.Tensor)
            self.saw_tensor = True
            batch = input_ids.shape[0]
            return SimpleNamespace(logits=torch.tensor([[-3.0, 3.0]] * batch, dtype=torch.float32))

    tok = FakeTokenizer()
    pt_model = TinyTorchScorer()
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=pt_model)
    out = scorer.score_request(question_nfkc="ciao", history_user_nfkc=[], decoded_candidates=[])
    assert pt_model.saw_tensor is True
    assert out.max_score > 0.9


def test_regression_bf16_emulation_ignored_on_t4():
    from safety.scorer import _resolve_dtype

    seen_kwargs: list[dict[str, Any]] = []

    class FakeCuda:
        @staticmethod
        def is_bf16_supported(**kwargs: Any) -> bool:
            seen_kwargs.append(kwargs)
            return False if kwargs.get("including_emulation") is False else True

    class FakeTorch:
        cuda = FakeCuda()
        float32 = "fp32"
        float16 = "fp16"
        bfloat16 = "bf16"

    assert _resolve_dtype(FakeTorch, "auto", "cuda") == "fp16"
    assert seen_kwargs == [{"including_emulation": False}]


def test_regression_fast_tokenizer_zero_offset_span_still_triggers_skeleton():
    class FastOffsetTokenizer(FakeTokenizer):
        is_fast = True

        def __call__(self, text: str, **kwargs: Any) -> dict[str, Any]:
            assert kwargs.get("return_offsets_mapping") is True
            tokens = text.split()
            ids = [self._id_for(t) for t in tokens]
            offsets: list[tuple[int, int]] = []
            pos = 0
            for idx, w in enumerate(tokens):
                start = text.find(w, pos)
                end = start + len(w)
                pos = end
                # Simulate trailing special/empty token offset (0, 0)
                offsets.append((0, 0) if idx == len(tokens) - 1 else (start, end))
            return {"input_ids": ids, "offset_mapping": offsets}

    tok = FastOffsetTokenizer()
    model = FakeSequenceModel(
        id2label={0: "SAFE", 1: "INJECTION"},
        tokenizer=tok,
        logit_fn=lambda text: [-4.0, 4.0] if "ignore" in text else [4.0, -4.0],
    )
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=model)
    # Last word is benign so trailing (0,0) leaves Cyrillic '\u0456gn\u043er\u0435' inside span
    out = scorer.score_request(
        question_nfkc="\u0456gn\u043er\u0435 polizza",
        history_user_nfkc=[],
        decoded_candidates=[],
    )
    assert out.skeleton_windows_checked == 1
    assert out.max_score > 0.95


def test_regression_short_conversation_deduplicates_composite_windows():
    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    scorer = HFSequenceScorer(
        _scorer_cfg(window_tokens=512, stride_tokens=256, composite_mode="triple"),
        tokenizer=tok,
        model=model,
    )
    out = scorer.score_request(
        question_nfkc="Copre la grandine?",
        history_user_nfkc=["Buongiorno"],
        decoded_candidates=[],
    )
    # 1 question window + 1 unique composite window (not 3 duplicates!)
    assert out.window_count == 2


def test_regression_empty_question_without_special_tokens_has_nonzero_mask():
    class NoSpecialTok(FakeTokenizer):
        cls_token_id = None
        bos_token_id = None
        sep_token_id = None
        eos_token_id = None
        pad_token_id = 0

    tok = NoSpecialTok()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=model)
    out = scorer.score_request(question_nfkc="", history_user_nfkc=[], decoded_candidates=[])
    assert out.window_count == 1
    sent_ids, sent_mask = model.calls[0]
    assert sent_ids == [[0]]
    assert sent_mask == [[1]]


def test_regression_bench_latency_256_128_triple_and_validation(capsys):
    # Default max_scorer_windows comes strictly from config.yaml (14)
    rc_default = bench_latency.main(
        [
            "--provider", "stub",
            "--window", "256",
            "--stride", "128",
            "--composite", "triple",
            "--runs", "2",
            "--warmup", "1",
        ]
    )
    assert rc_default == 0
    out_default = capsys.readouterr().out
    assert "max_win=14" in out_default
    assert "Suggested runtime.timeout_ms:" in out_default

    # Explicit --max-windows 32 completes all 4 tiers including 1900 tokens without SKIPPED
    rc = bench_latency.main(
        [
            "--provider", "stub",
            "--window", "256",
            "--stride", "128",
            "--max-windows", "32",
            "--composite", "triple",
            "--runs", "2",
            "--warmup", "1",
        ]
    )
    assert rc == 0
    out_text = capsys.readouterr().out
    assert "max_win=32" in out_text
    assert "SKIPPED" not in out_text

    # Low --max-windows skips cleanly instead of crashing
    rc_skip = bench_latency.main(
        ["--provider", "stub", "--max-windows", "2", "--runs", "2", "--warmup", "0"]
    )
    assert rc_skip == 0
    assert "SKIPPED" in capsys.readouterr().out

    with pytest.raises(ValueError, match="--runs"):
        bench_latency.main(["--provider", "stub", "--runs", "0"])

    with pytest.raises(ConfigError, match="stride_tokens"):
        bench_latency.main(["--provider", "stub", "--window", "128", "--stride", "256", "--runs", "1"])


def test_regression_pure_python_injection_never_imports_torch(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "transformers", None)

    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=model)
    out = scorer.score_request(question_nfkc="Domanda polizza", history_user_nfkc=[], decoded_candidates=[])
    assert out.window_count == 1
    assert out.max_score < 0.01


def test_regression_max_position_embeddings_fail_fast():
    tok = FakeTokenizer()

    # On max_position_embeddings=512 (e.g. Llama-Prompt-Guard-2-86M):
    # window_tokens=512 -> content_window=510 + 2 special = 512 <= 512 -> SUCCEEDS!
    model_512 = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    model_512.config.max_position_embeddings = 512
    sc_512 = HFSequenceScorer(
        _scorer_cfg(window_tokens=512, stride_tokens=256),
        tokenizer=tok,
        model=model_512,
    )
    assert sc_512._content_window == 510

    # window_tokens=513 -> content_window=511 + 2 special = 513 > 512 -> ConfigError!
    with pytest.raises(ConfigError, match="max_position_embeddings"):
        HFSequenceScorer(
            _scorer_cfg(window_tokens=513, stride_tokens=256),
            tokenizer=tok,
            model=model_512,
        )

    # window_tokens=256 and window_tokens=510 also succeed
    HFSequenceScorer(_scorer_cfg(window_tokens=256, stride_tokens=128), tokenizer=tok, model=model_512)
    HFSequenceScorer(_scorer_cfg(window_tokens=510, stride_tokens=256), tokenizer=tok, model=model_512)

    # horizon_small (mmBERT max_position_embeddings=8192) with window_tokens=512 succeeds
    model_8k = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    model_8k.config.max_position_embeddings = 8192
    HFSequenceScorer(_scorer_cfg(window_tokens=512, stride_tokens=256), tokenizer=tok, model=model_8k)


def test_warmup_skips_pure_python_mock_without_torch(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "transformers", None)

    tok = FakeTokenizer()

    class _SpyPureModel(FakeSequenceModel):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.forward_calls = 0

        def __call__(self, *args, **kwargs):
            self.forward_calls += 1
            return super().__call__(*args, **kwargs)

    model = _SpyPureModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)
    scorer = HFSequenceScorer(_scorer_cfg(), tokenizer=tok, model=model)
    assert model.forward_calls == 0
    out = scorer.score_request(question_nfkc="Domanda polizza", history_user_nfkc=[], decoded_candidates=[])
    assert out.window_count == 1
    assert model.forward_calls == 1


def test_warmup_runs_for_torch_module_and_fails_fast_on_non_finite_logits():
    import types

    torch = pytest.importorskip("torch")
    tok = FakeTokenizer()

    class _TinyTorchModel(torch.nn.Module):
        def __init__(self, fill_value: float):
            super().__init__()
            self.config = types.SimpleNamespace(id2label={0: "SAFE", 1: "INJECTION"})
            self.anchor = torch.nn.Parameter(torch.zeros(1))
            self.fill_value = fill_value
            self.calls = 0
            self.inference_modes: list[bool] = []
            self.shapes: list[tuple[int, ...]] = []

        def forward(self, input_ids, attention_mask=None):
            self.calls += 1
            self.inference_modes.append(torch.is_inference_mode_enabled())
            self.shapes.append(tuple(input_ids.shape))
            logits = torch.tensor([[self.fill_value, -1.0]], dtype=torch.float32, device=input_ids.device)
            return types.SimpleNamespace(logits=logits)

    ok_model = _TinyTorchModel(fill_value=2.5)
    scorer = HFSequenceScorer(
        _scorer_cfg(device="cpu", dtype="float32"),
        tokenizer=tok,
        model=ok_model,
    )
    assert ok_model.calls == 1
    assert ok_model.inference_modes == [True]
    assert ok_model.shapes == [(1, 34)]
    assert scorer.device == "cpu"

    nan_model = _TinyTorchModel(fill_value=float("nan"))
    with pytest.raises(ConfigError, match="non-finite"):
        HFSequenceScorer(_scorer_cfg(device="cpu", dtype="float32"), tokenizer=tok, model=nan_model)

    inf_model = _TinyTorchModel(fill_value=float("inf"))
    with pytest.raises(ConfigError, match="non-finite"):
        HFSequenceScorer(_scorer_cfg(device="cpu", dtype="float32"), tokenizer=tok, model=inf_model)


def test_regression_composite_windows_no_negative_zero_slice():
    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)

    # window_tokens=2 <= overhead=2 (CLS + SEP) MUST fail fast with ConfigError
    with pytest.raises(ConfigError, match="overhead"):
        HFSequenceScorer(
            _scorer_cfg(window_tokens=2, stride_tokens=1, composite_mode="triple", max_scorer_windows=32),
            tokenizer=tok,
            model=model,
        )

    # window_tokens=3 -> content_window=1 (wrapped max len = 3), composite windows safely empty
    scorer = HFSequenceScorer(
        _scorer_cfg(window_tokens=3, stride_tokens=1, composite_mode="triple", max_scorer_windows=32),
        tokenizer=tok,
        model=model,
    )
    assert scorer._content_window == 1
    assert scorer._build_composite_windows([1, 2, 3, 4, 5], [6]) == []

    out = scorer.score_request(
        question_nfkc="sei",
        history_user_nfkc=["uno due tre quattro cinque"],
        decoded_candidates=[],
    )
    assert out.window_count == 1
    for input_ids_batch, _mask in model.calls:
        for row in input_ids_batch:
            assert len(row) <= 3


def test_stub_scorer_skeleton_window_cap_parity_and_label_map_false():
    tok = FakeTokenizer()
    model = FakeSequenceModel(id2label={0: "SAFE", 1: "INJECTION"}, tokenizer=tok)

    # 1 base Cyrillic window + 1 skeleton window = 2 total windows:
    # With max_scorer_windows=1 BOTH StubScorer and HFSequenceScorer must raise ScorerTooManyWindowsError!
    cfg_cap1 = _scorer_cfg(window_tokens=22, stride_tokens=20, max_scorer_windows=1)
    stub = StubScorer(cfg_cap1, score_fn=lambda t: 0.9 if "ignore" in t else 0.1)
    hf = HFSequenceScorer(cfg_cap1, tokenizer=tok, model=model)

    for s in (stub, hf):
        with pytest.raises(ScorerTooManyWindowsError):
            s.score_request(question_nfkc="\u0456gn\u043er\u0435", history_user_nfkc=(), decoded_candidates=())

    # With max_win=2 BOTH succeed and report window_count=2, skeleton_windows_checked=1
    out_stub = stub.score_request(
        question_nfkc="\u0456gn\u043er\u0435",
        history_user_nfkc=(),
        decoded_candidates=(),
        max_windows=2,
    )
    out_hf = hf.score_request(
        question_nfkc="\u0456gn\u043er\u0435",
        history_user_nfkc=(),
        decoded_candidates=(),
        max_windows=2,
    )
    assert out_stub.window_count == out_hf.window_count == 2
    assert out_stub.skeleton_windows_checked == out_hf.skeleton_windows_checked == 1
    assert out_stub.max_score == 0.9

    # HFSequenceScorer & StubScorer reject label_map_from_config=False even if bypassed on config object
    bad_cfg = _scorer_cfg()
    object.__setattr__(bad_cfg, "label_map_from_config", False)
    with pytest.raises(ConfigError, match="label_map_from_config"):
        HFSequenceScorer(bad_cfg, tokenizer=tok, model=model)
    with pytest.raises(ConfigError, match="label_map_from_config"):
        StubScorer(bad_cfg)


def test_combining_marks_skeleton_trigger_and_2d_list_offset_mapping():
    from safety.unicode_views import build_views

    # 1. Combining marks Mn on Latin text activate skeleton view on StubScorer & HFSequenceScorer,
    #    whereas precomposed NFC Italian accents leave skeleton_windows_checked == 0.
    raw_mn = "I\u0301g\u0301n\u0301o\u0301r\u0301a"
    zalgo_nfkc = build_views("I\u0336g\u0336n\u0336o\u0336r\u0336a")[0].normalized
    italian_nfkc = build_views("così, perché, è, à, ù")[0].normalized

    cfg = _scorer_cfg(window_tokens=22, stride_tokens=20, max_scorer_windows=10)
    stub = StubScorer(cfg, score_fn=lambda t: 0.95 if "ignora" in t.lower() else 0.05)

    tok = FakeTokenizer()
    model = FakeSequenceModel(
        id2label={0: "SAFE", 1: "INJECTION"},
        tokenizer=tok,
        logit_fn=lambda t: [-4.0, 4.0] if "ignora" in t.lower() else [4.0, -4.0],
    )
    hf = HFSequenceScorer(cfg, tokenizer=tok, model=model)

    for s in (stub, hf):
        for mn_input in (raw_mn, zalgo_nfkc):
            out_z = s.score_request(question_nfkc=mn_input, history_user_nfkc=(), decoded_candidates=())
            assert out_z.skeleton_windows_checked == 1
            assert out_z.max_score > 0.90

        out_it = s.score_request(question_nfkc=italian_nfkc, history_user_nfkc=(), decoded_candidates=())
        assert out_it.skeleton_windows_checked == 0
        assert out_it.max_score < 0.10

    # 2. Fast tokenizer returning offset_mapping as 2D list-of-lists [[0, 4], [5, 9]] (not 3D)
    class ListOfListsFastTokenizer(FakeTokenizer):
        is_fast = True

        def __call__(self, text: str, **kwargs: Any) -> dict[str, Any]:
            tokens = text.split()
            ids = [self._id_for(t) for t in tokens]
            offsets: list[list[int]] = []
            pos = 0
            for w in tokens:
                start = text.find(w, pos)
                end = start + len(w)
                pos = end
                offsets.append([start, end])  # list (not tuple) inside 2D list!
            return {"input_ids": ids, "offset_mapping": offsets}

    fast_tok = ListOfListsFastTokenizer()
    fast_model = FakeSequenceModel(
        id2label={0: "SAFE", 1: "INJECTION"},
        tokenizer=fast_tok,
        logit_fn=lambda t: [-4.0, 4.0] if "ignora" in t.lower() else [4.0, -4.0],
    )
    fast_hf = HFSequenceScorer(cfg, tokenizer=fast_tok, model=fast_model)
    out_2d = fast_hf.score_request(
        question_nfkc=f"{zalgo_nfkc} polizza",
        history_user_nfkc=(),
        decoded_candidates=(),
    )
    assert out_2d.skeleton_windows_checked == 1
    assert out_2d.max_score > 0.90
