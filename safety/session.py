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

    def reset_suspicious(self, session_id: str) -> None:
        ...


class InMemorySessionStore:
    """Thread-safe in-memory SessionStore for Milestone 1 with injectable monotonic clock."""

    def __init__(
        self,
        cfg: SessionConfig,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cfg = cfg
        self._clock = clock
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionRecord] = {}
        self._security_hits: dict[str, deque[float]] = {}
        self._payload_hits: dict[str, deque[float]] = {}

    @property
    def active_session_count(self) -> int:
        """Number of persisted sessions currently stored (useful for zombie-session assertions)."""
        with self._lock:
            return len(self._sessions)

    def _prune(self, dq: deque[float], window_s: int, now: float) -> None:
        cutoff = now - window_s
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def _is_expired(self, record: _SessionRecord, now: float) -> bool:
        return (now - record.last_accessed_at) > self._cfg.ttl_seconds

    def _prune_expired_sessions_locked(self, now: float) -> None:
        """Opportunistically evict expired sessions to bound memory growth."""
        expired_ids = [
            sid for sid, rec in self._sessions.items() if self._is_expired(rec, now)
        ]
        for sid in expired_ids:
            del self._sessions[sid]

    def _prune_rate_limits_locked(self, now: float) -> None:
        """Opportunistically evict empty rate-limit buckets to prevent memory leaks."""
        for hits_map, window_s in (
            (self._security_hits, self._cfg.security_rate_limit_window_s),
            (self._payload_hits, self._cfg.payload_rate_limit_window_s),
        ):
            stale_brokers: list[str] = []
            for broker, dq in hits_map.items():
                self._prune(dq, window_s, now)
                if not dq:
                    stale_brokers.append(broker)
            for broker in stale_brokers:
                del hits_map[broker]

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

            rec = self._sessions.get(session_id)
            if rec is None:
                # Opzione B: unknown or TTL-expired backend session_id starts fresh with
                # deferred persistence only on OK (no zombie entry on blocked Turn 1).
                tentative = SessionSnapshot(
                    session_id=session_id,
                    broker_id=broker_id,
                    suspicious_flags=(),
                    is_new=True,
                )
                return SessionLookupResult(status=SessionStatus.CREATED, session=tentative)

            if rec.broker_id != broker_id:
                return SessionLookupResult(status=SessionStatus.OWNER_MISMATCH, session=None)

            rec.last_accessed_at = now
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
            dq = self._security_hits.setdefault(broker_id, deque())
            dq.append(now)

    def record_payload_limit_hit(self, broker_id: str) -> bool:
        """Record a PAYLOAD_TOO_LONG hit and return True iff operational rate limit is exceeded."""
        now = self._clock()
        with self._lock:
            self._prune_rate_limits_locked(now)
            dq = self._payload_hits.setdefault(broker_id, deque())
            dq.append(now)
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

            rec = self._sessions.get(session_id) if session_id is not None else None
            if rec is not None and rec.broker_id != broker_id:
                raise SessionOwnerMismatchError("Session does not belong to broker_id")

            if persistence_enabled:
                prior_flags = rec.suspicious_flags if rec is not None else []
                lookback = persistence_window - 1
                prior_suspicious = (
                    sum(1 for flag in prior_flags[-lookback:] if flag)
                    if lookback > 0 and prior_flags
                    else 0
                )
                if prior_suspicious + int(suspicious) >= persistence_count:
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
        """Atomically persist an accepted turn's suspicious flag (creating session on Turn 1 if needed)."""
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
                self._sessions[new_id] = rec
                return new_id

            rec = self._sessions.get(session_id)
            if rec is None:
                rec = _SessionRecord(
                    session_id=session_id,
                    broker_id=broker_id,
                    created_at=now,
                    last_accessed_at=now,
                    suspicious_flags=[bool(suspicious)],
                )
                self._sessions[session_id] = rec
                return session_id

            if rec.broker_id != broker_id:
                raise SessionOwnerMismatchError("Session does not belong to broker_id")
            rec.last_accessed_at = now
            rec.suspicious_flags.append(bool(suspicious))
            return session_id

    def reset_suspicious(self, session_id: str) -> None:
        """Reset suspicious turn buffer (called ONLY on MULTI_TURN_ACCUMULATION)."""
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is not None:
                rec.suspicious_flags.clear()
