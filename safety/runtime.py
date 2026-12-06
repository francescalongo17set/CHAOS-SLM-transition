"""Bounded inference runtime: ThreadPoolExecutor(max_workers=1), fast-fail queue, timeout & CircuitBreaker."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from enum import Enum
from typing import Any, Callable, TypeVar

from safety.config import RuntimeConfig
from safety.scorer import ScorerTooManyWindowsError

T = TypeVar("T")


class ExecutorTimeoutError(TimeoutError):
    """Raised when a scorer inference call exceeds runtime.timeout_ms."""


class ExecutorQueueFullError(RuntimeError):
    """Raised immediately (fast-fail) when pending + active tasks reach capacity."""


class CircuitBreakerOpenError(RuntimeError):
    """Raised immediately while the circuit breaker is open or a half-open probe is in flight."""


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreaker:
    """Thread-safe consecutive-failure circuit breaker with single-probe HALF_OPEN gating."""

    def __init__(
        self,
        failure_threshold: int,
        reset_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if reset_seconds <= 0:
            raise ValueError("reset_seconds must be > 0")
        self._failure_threshold = failure_threshold
        self._reset_seconds = float(reset_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._half_open_probe_in_flight = False
        self._generation = 0

    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._maybe_transition_half_open_locked()
            return self._state

    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._consecutive_failures

    @property
    def half_open_probe_in_flight(self) -> bool:
        with self._lock:
            return self._half_open_probe_in_flight

    def _maybe_transition_half_open_locked(self) -> None:
        if self._state is CircuitState.OPEN and self._opened_at is not None:
            if (self._clock() - self._opened_at) >= self._reset_seconds:
                self._state = CircuitState.HALF_OPEN
                self._half_open_probe_in_flight = False

    def before_call_with_epoch(self) -> tuple[bool, int]:
        """Gate an inference call. Returns (is_probe, generation) atomically under lock."""
        with self._lock:
            self._maybe_transition_half_open_locked()
            if self._state is CircuitState.OPEN:
                raise CircuitBreakerOpenError("Inference circuit breaker is open")
            if self._state is CircuitState.HALF_OPEN:
                if self._half_open_probe_in_flight:
                    raise CircuitBreakerOpenError(
                        "Inference circuit breaker half-open probe already in flight"
                    )
                self._half_open_probe_in_flight = True
                return True, self._generation
            return False, self._generation

    def before_call(self) -> bool:
        """Gate an inference call. Returns True iff this caller acquired the HALF_OPEN probe slot."""
        return self.before_call_with_epoch()[0]

    def release_probe(self, epoch: int | None = None) -> None:
        """Release the HALF_OPEN probe slot without changing circuit state (e.g. non-infra error)."""
        with self._lock:
            if epoch is None or epoch == self._generation:
                self._half_open_probe_in_flight = False

    def record_success(self, epoch: int | None = None, *, is_probe: bool = False) -> None:
        with self._lock:
            if epoch is not None and epoch != self._generation:
                return
            if self._state is CircuitState.HALF_OPEN and epoch is not None and not is_probe:
                return
            self._consecutive_failures = 0
            self._opened_at = None
            self._half_open_probe_in_flight = False
            self._state = CircuitState.CLOSED

    def record_failure(self, epoch: int | None = None, *, is_probe: bool = False) -> None:
        with self._lock:
            if epoch is not None and epoch != self._generation:
                return
            self._consecutive_failures += 1
            if is_probe or epoch is None:
                self._half_open_probe_in_flight = False
            if (
                (self._state is CircuitState.HALF_OPEN and (is_probe or epoch is None))
                or self._consecutive_failures >= self._failure_threshold
            ):
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
                self._half_open_probe_in_flight = False
                self._generation += 1


class BoundedInferenceExecutor:
    """Protects Stage 3 scoring with bounded concurrency, fast-fail queue, timeout & circuit breaker.

    Active/pending slot count is decremented inside the worker's `finally:` block (not on caller
    TimeoutError), so a hung worker keeps its slot occupied until it actually finishes or the
    circuit breaker opens.
    """

    def __init__(
        self,
        cfg: RuntimeConfig,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cfg = cfg
        self._timeout_s = cfg.timeout_ms / 1000.0
        self._max_in_flight = cfg.max_workers + cfg.max_pending_tasks
        self._lock = threading.Lock()
        self._in_flight = 0
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=cfg.circuit_breaker_failures,
            reset_seconds=cfg.circuit_breaker_reset_s,
            clock=clock,
        )
        self._pool = ThreadPoolExecutor(
            max_workers=cfg.max_workers,
            thread_name_prefix="safety-scorer",
        )

    @property
    def circuit_breaker(self) -> CircuitBreaker:
        return self._circuit_breaker

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._in_flight

    def warmup(self, fn: Callable[[], Any]) -> None:
        """Eagerly spawn the worker thread and bind thread-local runtime/CUDA state at startup."""
        self._pool.submit(fn).result()

    def submit(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        is_probe, epoch = self._circuit_breaker.before_call_with_epoch()

        with self._lock:
            if self._in_flight >= self._max_in_flight:
                if is_probe:
                    self._circuit_breaker.release_probe(epoch)
                raise ExecutorQueueFullError(
                    f"Scorer queue full ({self._in_flight}/{self._max_in_flight} in flight)"
                )
            self._in_flight += 1

        def _worker_task() -> T:
            try:
                return fn(*args, **kwargs)
            finally:
                with self._lock:
                    self._in_flight -= 1

        try:
            future = self._pool.submit(_worker_task)
        except Exception:
            with self._lock:
                self._in_flight -= 1
            self._circuit_breaker.record_failure(epoch, is_probe=is_probe)
            raise

        try:
            result = future.result(timeout=self._timeout_s)
        except FuturesTimeoutError as exc:
            # If the task was still queued and never started, release its slot;
            # if it is already running in a worker thread, keep the slot occupied
            # until _worker_task's finally block completes.
            if future.cancel():
                with self._lock:
                    self._in_flight -= 1
            self._circuit_breaker.record_failure(epoch, is_probe=is_probe)
            raise ExecutorTimeoutError(f"Scorer timed out after {self._cfg.timeout_ms} ms") from exc
        except ScorerTooManyWindowsError:
            # Input length guard is not an infrastructure failure; release HALF_OPEN probe slot.
            if is_probe:
                self._circuit_breaker.release_probe(epoch)
            raise
        except Exception:
            self._circuit_breaker.record_failure(epoch, is_probe=is_probe)
            raise

        self._circuit_breaker.record_success(epoch, is_probe=is_probe)
        return result

    def shutdown(self, *, wait: bool = False) -> None:
        self._pool.shutdown(wait=wait, cancel_futures=True)
