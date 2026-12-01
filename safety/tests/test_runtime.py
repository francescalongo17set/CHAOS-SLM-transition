"""Tests for safety/runtime.py: timeouts, hung-worker slot accounting, fast-fail queue, circuit breaker."""
from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest

from contracts.common import ContextWindow
from safety.config import RuntimeConfig, load_config
from safety.contract import StatusCode, SubCode
from safety.runtime import (
    BoundedInferenceExecutor,
    CircuitBreakerOpenError,
    CircuitState,
    ExecutorQueueFullError,
    ExecutorTimeoutError,
)
from safety.safety_check import SafetyCheck
from safety.scorer import Scorer, ScoreOutput, ScorerTooManyWindowsError


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class HangingScorer(Scorer):
    def __init__(self, release_event: threading.Event, started_event: threading.Event | None = None) -> None:
        self._release = release_event
        self._started = started_event

    def score_request(self, *, question_nfkc, history_user_nfkc, decoded_candidates) -> ScoreOutput:
        if self._started is not None:
            self._started.set()
        self._release.wait(timeout=5.0)
        return ScoreOutput(max_score=0.0, window_scores=(0.0,), window_count=1)


def test_timeout_keeps_hung_worker_slot_occupied_until_worker_finally():
    release = threading.Event()
    started = threading.Event()
    clk = FakeClock()
    cfg = RuntimeConfig(
        max_workers=1,
        max_pending_tasks=0,  # total capacity = 1 (active worker only)
        timeout_ms=50,
        circuit_breaker_failures=5,
        circuit_breaker_reset_s=30,
    )
    executor = BoundedInferenceExecutor(cfg, clock=clk)
    try:
        def slow():
            started.set()
            release.wait(timeout=5.0)
            return 42

        with pytest.raises(ExecutorTimeoutError):
            executor.submit(slow)

        assert started.wait(timeout=1.0)
        # Worker is still hung inside slow(), so slot MUST still be occupied!
        assert executor.in_flight == 1

        # A second call must immediately fail-fast with ExecutorQueueFullError (not accumulate)
        with pytest.raises(ExecutorQueueFullError):
            executor.submit(lambda: 1)

        # Release the hung worker and wait briefly for its finally block to run
        release.set()
        deadline = time.monotonic() + 2.0
        while executor.in_flight != 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert executor.in_flight == 0

        # Next call succeeds once slot is released
        assert executor.submit(lambda: 99) == 99
    finally:
        release.set()
        executor.shutdown(wait=True)


def test_queue_full_fast_fail_without_blocking():
    release = threading.Event()
    started = threading.Event()
    cfg = RuntimeConfig(
        max_workers=1,
        max_pending_tasks=1,  # capacity = 2 (1 running + 1 queued)
        timeout_ms=500,
        circuit_breaker_failures=10,
        circuit_breaker_reset_s=30,
    )
    executor = BoundedInferenceExecutor(cfg)
    results: list[object] = []

    def bg_call(fn):
        try:
            results.append(executor.submit(fn))
        except Exception as exc:
            results.append(exc)

    try:
        t1 = threading.Thread(target=bg_call, args=(lambda: (started.set(), release.wait(5.0), 1)[-1],))
        t1.start()
        assert started.wait(timeout=1.0)

        t2 = threading.Thread(target=bg_call, args=(lambda: 2,))
        t2.start()
        deadline = time.monotonic() + 1.0
        while executor.in_flight < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert executor.in_flight == 2

        # 3rd task exceeds max_workers + max_pending_tasks -> immediate fast-fail
        t0 = time.monotonic()
        with pytest.raises(ExecutorQueueFullError):
            executor.submit(lambda: 3)
        assert (time.monotonic() - t0) < 0.2

        release.set()
        t1.join(timeout=2.0)
        t2.join(timeout=2.0)
        assert sorted(r for r in results if isinstance(r, int)) == [1, 2]
    finally:
        release.set()
        executor.shutdown(wait=True)


def test_circuit_breaker_opens_after_n_timeouts_and_closes_after_reset():
    clk = FakeClock()
    cfg = RuntimeConfig(
        max_workers=1,
        max_pending_tasks=2,
        timeout_ms=30,
        circuit_breaker_failures=3,
        circuit_breaker_reset_s=30,
    )
    executor = BoundedInferenceExecutor(cfg, clock=clk)
    try:
        # Trigger 3 consecutive timeouts (each finishes shortly after timeout so slots free up)
        for _ in range(3):
            with pytest.raises(ExecutorTimeoutError):
                executor.submit(lambda: time.sleep(0.06))
            deadline = time.monotonic() + 1.0
            while executor.in_flight > 0 and time.monotonic() < deadline:
                time.sleep(0.005)

        assert executor.circuit_breaker.state is CircuitState.OPEN

        # While OPEN, calls fail immediately with CircuitBreakerOpenError
        called = False

        def probe():
            nonlocal called
            called = True
            return "ok"

        with pytest.raises(CircuitBreakerOpenError):
            executor.submit(probe)
        assert called is False

        # Advance mock clock past circuit_breaker_reset_s -> HALF_OPEN -> probe succeeds -> CLOSED
        clk.advance(30.5)
        assert executor.circuit_breaker.state is CircuitState.HALF_OPEN
        assert executor.submit(probe) == "ok"
        assert called is True
        assert executor.circuit_breaker.state is CircuitState.CLOSED
    finally:
        executor.shutdown(wait=True)


def test_safety_check_maps_scorer_timeout_to_internal_error_fail_closed():
    release = threading.Event()
    base = load_config(use_stdlib_only=True)
    cfg = replace(base, runtime=replace(base.runtime, timeout_ms=40, circuit_breaker_failures=2))
    executor = BoundedInferenceExecutor(cfg.runtime)
    engine = SafetyCheck(cfg, scorer=HangingScorer(release), executor=executor)
    try:
        desc = engine.run(
            "Domanda normale",
            ContextWindow(selected_policy="POLICY_1", library="LIBRARY_1"),
            broker_id="broker-1",
        )
        assert desc.safety_pass is False
        assert desc.status_code is StatusCode.INTERNAL_ERROR
        assert desc.sub_code is SubCode.SCORER_UNAVAILABLE
        assert desc.sanitized_input is None
        assert desc.target_route == "static_response"
        assert desc.user_message
    finally:
        release.set()
        executor.shutdown(wait=True)


def test_regression_half_open_single_probe_and_release_on_too_many_windows():
    clk = FakeClock()
    cfg = RuntimeConfig(
        max_workers=2,
        max_pending_tasks=2,
        timeout_ms=500,
        circuit_breaker_failures=1,
        circuit_breaker_reset_s=10,
    )
    executor = BoundedInferenceExecutor(cfg, clock=clk)
    probe_started = threading.Event()
    probe_release = threading.Event()
    probe_result: list[object] = []

    try:
        # Trip circuit breaker to OPEN
        with pytest.raises(RuntimeError):
            executor.submit(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        assert executor.circuit_breaker.state is CircuitState.OPEN

        # Advance clock past reset -> HALF_OPEN
        clk.advance(11.0)
        assert executor.circuit_breaker.state is CircuitState.HALF_OPEN

        # 1. If a HALF_OPEN probe fails with ScorerTooManyWindowsError (non-infra),
        #    the probe slot MUST be released while staying HALF_OPEN.
        with pytest.raises(ScorerTooManyWindowsError):
            executor.submit(lambda: (_ for _ in ()).throw(ScorerTooManyWindowsError("too many")))
        assert executor.circuit_breaker.state is CircuitState.HALF_OPEN
        assert executor.circuit_breaker.half_open_probe_in_flight is False

        # 2. Only ONE probe may run in flight while HALF_OPEN; concurrent callers fail fast.
        def slow_probe():
            probe_started.set()
            probe_release.wait(timeout=5.0)
            return "recovered"

        t = threading.Thread(target=lambda: probe_result.append(executor.submit(slow_probe)))
        t.start()
        assert probe_started.wait(timeout=1.0)
        assert executor.circuit_breaker.half_open_probe_in_flight is True

        with pytest.raises(CircuitBreakerOpenError):
            executor.submit(lambda: "second-caller-must-be-blocked")

        probe_release.set()
        t.join(timeout=2.0)
        assert probe_result == ["recovered"]
        assert executor.circuit_breaker.state is CircuitState.CLOSED
        assert executor.circuit_breaker.half_open_probe_in_flight is False
    finally:
        probe_release.set()
        executor.shutdown(wait=True)
