"""Lightweight server-side security state: SessionStore protocol and InMemorySessionStore.

Conversational history remains owned by the backend/pipeline (Opzione B); this module stores
only session TTL/ownership, suspicious turn flags for multi-turn persistence, and per-broker
sliding-window rate limits.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional, Protocol

from safety.config import SessionConfig


class SessionStatus(str, Enum):
    OK = "OK"
    CREATED = "CREATED"
    EXPIRED_OR_UNKNOWN = "EXPIRED_OR_UNKNOWN"
    OWNER_MISMATCH = "OWNER_MISMATCH"


class SessionNotFoundError(KeyError):
    """Raised when attempting to update a missing or expired session."""


class SessionOwnerMismatchError(PermissionError):
    """Raised when broker_id does not own the target session."""


@dataclass(frozen=True)
class SessionSnapshot:
    """Immutable thread-safe snapshot of lightweight security state returned to SafetyCheck.

    When is_new=True, the session has not been persisted yet (either session_id is None
    or a backend-generated session_id is seen for the first time / after TTL expiry) so
    blocked Turn 1 requests never create zombie sessions.
    """

    session_id: Optional[str]
    broker_id: str
    suspicious_flags: tuple[bool, ...] = ()
    is_new: bool = False

    def count_recent_suspicious(self, last_n: int) -> int:
        """Count suspicious flags in the last `last_n` accepted user turns."""
        if last_n <= 0 or not self.suspicious_flags:
            return 0
        return sum(1 for flag in self.suspicious_flags[-last_n:] if flag)


@dataclass
class _SessionRecord:
    session_id: str
    broker_id: str
    created_at: float
    last_accessed_at: float
    suspicious_flags: list[bool] = field(default_factory=list)


@dataclass(frozen=True)
class SessionLookupResult:
    status: SessionStatus
    session: Optional[SessionSnapshot] = None


class SessionStore(Protocol):
    """Interface for lightweight security session state and per-broker rate limiting."""

    def get_or_create(self, session_id: Optional[str], broker_id: str) -> SessionLookupResult:
        ...

    def is_security_rate_limited(self, broker_id: str) -> bool:
        ...

    def record_security_block(self, broker_id: str) -> None:
        ...

    def record_payload_limit_hit(self, broker_id: str) -> bool:
        ...

    def record_accepted_turn(
        self,
        session_id: Optional[str],
        broker_id: str,
        suspicious: bool,
    ) -> str:
        ...

    def reset_suspicious(self, session_id: str, broker_id: Optional[str] = None) -> None:
        ...


class InMemorySessionStore:
    """Thread-safe in-memory SessionStore isolated by (broker_id, session_id) with bounded LRU."""

    MAX_SESSIONS_PER_BROKER = 64

    def __init__(
        self,
        cfg: SessionConfig,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cfg = cfg
        self._clock = clock
        self._lock = threading.RLock()
        self._sessions: dict[tuple[str, str], _SessionRecord] = {}
        self._security_hits: dict[str, deque[float]] = {}
        self._payload_hits: dict[str, deque[float]] = {}
        self._max_flag_history = max(64, cfg.persistence_window)

    @property
    def active_session_count(self) -> int:
        """Number of persisted sessions currently stored (useful for zombie-session assertions)."""
        with self._lock:
            return len(self._sessions)

    def has_session(self, broker_id: str, session_id: str) -> bool:
        """Return True iff (broker_id, session_id) is currently persisted and active."""
        with self._lock:
            return (broker_id, session_id) in self._sessions

    def _prune(self, dq: deque[float], window_s: int, now: float) -> None:
        cutoff = now - window_s
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def _is_expired(self, record: _SessionRecord, now: float) -> bool:
        return (now - record.last_accessed_at) > self._cfg.ttl_seconds

    def _prune_expired_sessions_locked(self, now: float) -> None:
        """Amortized O(1) eviction from the LRU head (ordered by last_accessed_at ascending)."""
        while self._sessions:
            oldest_key, oldest_rec = next(iter(self._sessions.items()))
            if not self._is_expired(oldest_rec, now):
                break
            del self._sessions[oldest_key]

    def _touch_or_insert_locked(self, key: tuple[str, str], record: _SessionRecord) -> None:
        """Insert or move session to MRU position, protecting flagged sessions against benign churn."""
        if key in self._sessions:
            self._sessions.pop(key)
            self._sessions[key] = record
            return

        broker_id = key[0]
        broker_keys = [k for k in self._sessions if k[0] == broker_id]
        if len(broker_keys) >= self.MAX_SESSIONS_PER_BROKER:
            victim = next(
                (k for k in broker_keys if not any(self._sessions[k].suspicious_flags)),
                broker_keys[0],
            )
            del self._sessions[victim]

        while len(self._sessions) >= self._cfg.max_sessions and self._sessions:
            victim = next(
                (k for k, r in self._sessions.items() if not any(r.suspicious_flags)),
                next(iter(self._sessions)),
            )
            del self._sessions[victim]
        self._sessions[key] = record

    def _prune_rate_limits_locked(self, now: float) -> None:
        """Amortized O(1) head pruning of rate-limit maps bounded by max_sessions."""
        for hits_map, window_s in (
            (self._security_hits, self._cfg.security_rate_limit_window_s),
            (self._payload_hits, self._cfg.payload_rate_limit_window_s),
        ):
            while hits_map:
                oldest_broker, dq = next(iter(hits_map.items()))
                self._prune(dq, window_s, now)
                if dq:
                    break
                del hits_map[oldest_broker]
            while len(hits_map) > self._cfg.max_sessions:
                del hits_map[next(iter(hits_map))]

    def _to_snapshot(self, record: _SessionRecord) -> SessionSnapshot:
        return SessionSnapshot(
            session_id=record.session_id,
            broker_id=record.broker_id,
            suspicious_flags=tuple(record.suspicious_flags),
            is_new=False,
        )

    def get_or_create(self, session_id: Optional[str], broker_id: str) -> SessionLookupResult:
        now = self._clock()
        with self._lock:
            self._prune_expired_sessions_locked(now)
            self._prune_rate_limits_locked(now)

            if session_id is None:
                # Defer persistence until Turn 1 is accepted (OK) to prevent zombie sessions.
                tentative = SessionSnapshot(
                    session_id=None,
                    broker_id=broker_id,
                    suspicious_flags=(),
                    is_new=True,
                )
                return SessionLookupResult(status=SessionStatus.CREATED, session=tentative)

            key = (broker_id, session_id)
            rec = self._sessions.get(key)
            if rec is None:
                # Composite (broker_id, session_id) isolates per-broker namespaces so no broker
                # can pre-register an ID to trigger SESSION_OWNER_MISMATCH / rate-limit DoS on another.
                tentative = SessionSnapshot(
                    session_id=session_id,
                    broker_id=broker_id,
                    suspicious_flags=(),
                    is_new=True,
                )
                return SessionLookupResult(status=SessionStatus.CREATED, session=tentative)

            rec.last_accessed_at = now
            self._touch_or_insert_locked(key, rec)
            return SessionLookupResult(status=SessionStatus.OK, session=self._to_snapshot(rec))

    def is_security_rate_limited(self, broker_id: str) -> bool:
        now = self._clock()
        with self._lock:
            dq = self._security_hits.get(broker_id)
            if not dq:
                return False
            self._prune(dq, self._cfg.security_rate_limit_window_s, now)
            if not dq:
                del self._security_hits[broker_id]
                return False
            return len(dq) >= self._cfg.security_rate_limit_count

    def record_security_block(self, broker_id: str) -> None:
        now = self._clock()
        with self._lock:
            self._prune_rate_limits_locked(now)
            dq = self._security_hits.pop(broker_id, None) or deque()
            self._prune(dq, self._cfg.security_rate_limit_window_s, now)
            dq.append(now)
            max_len = self._cfg.security_rate_limit_count + 1
            while len(dq) > max_len:
                dq.popleft()
            self._security_hits[broker_id] = dq
            self._prune_rate_limits_locked(now)

    def is_payload_rate_limited(self, broker_id: str) -> bool:
        now = self._clock()
        with self._lock:
            dq = self._payload_hits.get(broker_id)
            if not dq:
                return False
            self._prune(dq, self._cfg.payload_rate_limit_window_s, now)
            if not dq:
                del self._payload_hits[broker_id]
                return False
            return len(dq) > self._cfg.payload_rate_limit_count

    def record_payload_limit_hit(self, broker_id: str) -> bool:
        """Record a PAYLOAD_TOO_LONG hit and return True iff operational rate limit is exceeded."""
        now = self._clock()
        with self._lock:
            self._prune_rate_limits_locked(now)
            dq = self._payload_hits.pop(broker_id, None) or deque()
            self._prune(dq, self._cfg.payload_rate_limit_window_s, now)
            dq.append(now)
            max_len = self._cfg.payload_rate_limit_count + 2
            while len(dq) > max_len:
                dq.popleft()
            self._payload_hits[broker_id] = dq
            self._prune_rate_limits_locked(now)
            return len(dq) > self._cfg.payload_rate_limit_count

    def evaluate_and_record_turn(
        self,
        session_id: Optional[str],
        broker_id: str,
        suspicious: bool,
        *,
        persistence_enabled: bool,
        persistence_window: int,
        persistence_count: int,
    ) -> tuple[bool, Optional[str]]:
        """Atomically evaluate multi-turn persistence and record an accepted turn under lock.

        Returns (accumulation_blocked, session_id):
        - If accumulation_blocked is True: clears suspicious_flags on an existing session
          (if any) and returns (True, existing_session_id_or_None) without persisting Turn 1.
        - Otherwise: persists the turn (creating the session on Turn 1 if needed) and returns
          (False, persisted_session_id).
        """
        now = self._clock()
        with self._lock:
            self._prune_expired_sessions_locked(now)
            self._prune_rate_limits_locked(now)

            rec = (
                self._sessions.get((broker_id, session_id))
                if session_id is not None
                else None
            )

            if persistence_enabled:
                prior_flags = rec.suspicious_flags if rec is not None else []
                lookback = persistence_window - 1
                prior_suspicious = (
                    sum(1 for flag in prior_flags[-lookback:] if flag)
                    if lookback > 0 and prior_flags
                    else 0
                )
                if suspicious and (prior_suspicious + 1 >= persistence_count):
                    if rec is not None:
                        rec.suspicious_flags.clear()
                        return True, rec.session_id
                    return True, None

            persisted_id = self.record_accepted_turn(
                session_id=session_id,
                broker_id=broker_id,
                suspicious=suspicious,
            )
            return False, persisted_id

    def record_accepted_turn(
        self,
        session_id: Optional[str],
        broker_id: str,
        suspicious: bool,
    ) -> str:
        """Atomically persist an accepted turn's suspicious flag under (broker_id, session_id)."""
        now = self._clock()
        with self._lock:
            self._prune_expired_sessions_locked(now)

            if session_id is None:
                new_id = str(uuid.uuid4())
                rec = _SessionRecord(
                    session_id=new_id,
                    broker_id=broker_id,
                    created_at=now,
                    last_accessed_at=now,
                    suspicious_flags=[bool(suspicious)],
                )
                self._touch_or_insert_locked((broker_id, new_id), rec)
                return new_id

            key = (broker_id, session_id)
            rec = self._sessions.get(key)
            if rec is None:
                rec = _SessionRecord(
                    session_id=session_id,
                    broker_id=broker_id,
                    created_at=now,
                    last_accessed_at=now,
                    suspicious_flags=[bool(suspicious)],
                )
                self._touch_or_insert_locked(key, rec)
                return session_id

            rec.last_accessed_at = now
            rec.suspicious_flags.append(bool(suspicious))
            if len(rec.suspicious_flags) > self._max_flag_history:
                del rec.suspicious_flags[: -self._max_flag_history]
            self._touch_or_insert_locked(key, rec)
            return session_id

    def reset_suspicious(self, session_id: str, broker_id: Optional[str] = None) -> None:
        """Reset suspicious turn buffer (called ONLY on MULTI_TURN_ACCUMULATION)."""
        with self._lock:
            if broker_id is not None:
                rec = self._sessions.get((broker_id, session_id))
                if rec is not None:
                    rec.suspicious_flags.clear()
                return
            for (_bid, sid), rec in self._sessions.items():
                if sid == session_id:
                    rec.suspicious_flags.clear()
