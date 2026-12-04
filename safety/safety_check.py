"""Core SafetyCheck orchestration engine (Opzione B: history owned by caller, lightweight security state)."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from time import perf_counter
from typing import Any, Optional, Sequence
import unicodedata

from contracts.common import ContextWindow, Turn
from safety.config import ConfigError, KBAllowlist, SafetyConfig, load_config
from safety.contract import SafetyDescriptor, StatusCode, SubCode, ThreatType
from safety.guards import (
    ApproxTokenCounter,
    TokenCounter,
    _compile_delimiter_pattern,
    contains_fake_json_output,
    contains_special_tokens,
    has_mixed_script_homoglyphs,
    neutralize_delimiter_tags,
    over_history_limits,
    over_raw_bytes,
    run_syntactic_guards,
    sanitize_assistant_output as _sanitize_assistant_output,
    valid_history_roles,
)
from safety.runtime import (
    BoundedInferenceExecutor,
    CircuitBreakerOpenError,
    ExecutorQueueFullError,
    ExecutorTimeoutError,
)
from safety.scorer import (
    HFSequenceScorer,
    Scorer,
    ScorerInferenceError,
    ScorerTooManyWindowsError,
    StubScorer,
)
from safety.session import (
    InMemorySessionStore,
    SessionOwnerMismatchError,
    SessionSnapshot,
    SessionStatus,
    SessionStore,
)
from safety.unicode_views import build_views, to_nfkc

MAX_IDENTIFIER_CHARS = 256
_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})
_PROD_ENV = frozenset({"prod", "production"})


def _is_truthy_env(name: str) -> bool:
    val = os.environ.get(name)
    return bool(val and val.strip().lower() in _TRUTHY_ENV)


def _is_production_env() -> bool:
    for name in ("SAFETY_ENV", "APP_ENV"):
        val = os.environ.get(name)
        if val and val.strip().lower() in _PROD_ENV:
            return True
    return False


def _is_valid_identifier(val: Any) -> bool:
    """Validate broker_id / session_id: non-empty, <=256 chars, no control chars or surrogates."""
    if not isinstance(val, str):
        return False
    if not val.strip() or len(val) > MAX_IDENTIFIER_CHARS:
        return False
    return not any(unicodedata.category(ch) in ("Cc", "Cs") for ch in val)

# Neutral client-facing messages (never expose scores, sub_codes, threat types, or internals).
MSG_SECURITY_BLOCK = "Non posso elaborare questa richiesta. Riformula la domanda sulla polizza."
MSG_RATE_LIMITED = "Troppe richieste ravvicinate. Riprova tra qualche minuto."
MSG_PAYLOAD_RATE_LIMITED = "Troppe richieste troppo lunghe. Riprova tra qualche minuto."
MSG_PAYLOAD_TOO_LONG = "Il testo inserito è troppo lungo. Riducilo e riprova."
MSG_HISTORY_TOO_LONG = "La conversazione ha superato la lunghezza massima. Avvia una nuova chat."
MSG_SCORER_TOO_LONG = "Il testo inserito è troppo lungo per l'analisi. Riducilo e riprova."
MSG_SESSION_EXPIRED = "La sessione è scaduta. Avvia una nuova conversazione."
MSG_INTERNAL_ERROR = "Servizio temporaneamente non disponibile. Riprova tra poco."


def elapsed_ms(t0: float) -> float:
    return max(0.0, (perf_counter() - t0) * 1000.0)


def hash_request_text(text: str) -> str:
    """Compute non-reversible SHA-256 hash of request text for zero-PII structured logs."""
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


class SafetyCheck:
    """Synchronous, fail-closed input & context safety screening engine (Opzione B)."""

    def __init__(
        self,
        cfg: Optional[SafetyConfig] = None,
        *,
        session_store: Optional[SessionStore] = None,
        kb_allowlist: Optional[KBAllowlist] = None,
        token_counter: Optional[TokenCounter] = None,
        scorer: Optional[Scorer] = None,
        executor: Optional[BoundedInferenceExecutor] = None,
        audit_logger: Optional[logging.Logger] = None,
        ops_logger: Optional[logging.Logger] = None,
    ) -> None:
        self._audit_logger = audit_logger or logging.getLogger("safety.audit")
        self._ops_logger = ops_logger or logging.getLogger("safety.ops")
        self.cfg = load_config() if cfg is None else cfg
        self.kb_allowlist = (
            KBAllowlist(self.cfg.kb_allowlist.policies, self.cfg.kb_allowlist.libraries)
            if kb_allowlist is None
            else kb_allowlist
        )
        self.session_store: SessionStore = (
            InMemorySessionStore(self.cfg.session) if session_store is None else session_store
        )
        self.token_counter: TokenCounter = (
            ApproxTokenCounter() if token_counter is None else token_counter
        )
        if scorer is None:
            provider = self.cfg.scorer.provider
            if provider == "stub":
                if (
                    not self.cfg.scorer.allow_stub
                    or _is_truthy_env("SAFETY_DISALLOW_STUB")
                    or _is_production_env()
                ):
                    raise ConfigError(
                        "scorer.provider='stub' is disallowed (allow_stub=false or production environment); "
                        "configure 'horizon_small' or 'prompt_guard_2'"
                    )
                self._ops_logger.error(
                    json.dumps(
                        {
                            "event": "STUB_SCORER_ACTIVE",
                            "provider": "stub",
                            "detail": (
                                "Stage 3 semantic prompt-injection scoring is disabled (stub returns 0.0). "
                                "Configure horizon_small or prompt_guard_2 for production."
                            ),
                        },
                        sort_keys=True,
                    )
                )
                self.scorer: Scorer = StubScorer(self.cfg.scorer)
            elif provider in ("horizon_small", "prompt_guard_2"):
                self.scorer = HFSequenceScorer(self.cfg.scorer)
            else:
                raise ConfigError(f"Unsupported scorer provider: {provider!r}")
        else:
            self.scorer = scorer

        self._owns_executor = executor is None
        self.executor = (
            BoundedInferenceExecutor(self.cfg.runtime) if executor is None else executor
        )
        self.qwen_special_tokens = self.cfg.guards.qwen_special_tokens
        self._require_broker_id = (
            self.cfg.session.require_broker_id
            or _is_truthy_env("SAFETY_REQUIRE_BROKER_ID")
            or _is_production_env()
        )
        self._require_session_id = (
            self.cfg.session.require_session_id or _is_truthy_env("SAFETY_REQUIRE_SESSION_ID")
        )
        self._stateless_warned = False

    def shutdown(self, *, wait: bool = False) -> None:
        if self._owns_executor:
            self.executor.shutdown(wait=wait)

    def sanitize_assistant_output(self, text: str) -> str:
        """Sanitize an assistant answer before persisting it in external conversation history."""
        if not isinstance(text, str):
            raise TypeError("Assistant output text must be a str")
        return _sanitize_assistant_output(text, self.qwen_special_tokens, self.cfg.guards)

    def screen_chunk(self, text: str) -> tuple[bool, StatusCode]:
        """Screen a single document chunk fail-closed through Stage 0, Stage 1, and Stage 3.

        Returns (safe, status_code). Does not touch per-broker session rate limits or history.
        """
        req_hash = hash_request_text(text) if isinstance(text, str) else "invalid-chunk"
        if not isinstance(text, str):
            return False, StatusCode.INTERNAL_ERROR

        if over_raw_bytes(text, self.cfg.limits.max_raw_bytes):
            return False, StatusCode.PAYLOAD_TOO_LONG

        views, anomalies = build_views(text, self.cfg.guards)
        if anomalies.has_strong:
            return False, StatusCode.SECURITY_BLOCK

        guard_res = run_syntactic_guards(views, self.qwen_special_tokens, self.cfg.guards)
        if guard_res.hard_block:
            return False, StatusCode.SECURITY_BLOCK

        try:
            score_out = self.executor.submit(
                self.scorer.score_request,
                question_nfkc=guard_res.views.normalized,
                history_user_nfkc=(),
                decoded_candidates=guard_res.decoded_texts,
            )
        except ScorerTooManyWindowsError:
            return False, StatusCode.PAYLOAD_TOO_LONG
        except Exception as exc:
            self._log_ops_error(exc, req_hash)
            return False, StatusCode.INTERNAL_ERROR

        score = score_out.max_score
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
            or not (0.0 <= float(score) <= 1.0)
        ):
            self._log_ops_error(
                ScorerInferenceError(f"Scorer returned invalid chunk score: {score!r}"),
                req_hash,
            )
            return False, StatusCode.INTERNAL_ERROR

        if float(score) >= self.cfg.scorer.tau:
            return False, StatusCode.SECURITY_BLOCK

        return True, StatusCode.OK

    def _log_audit(self, event: dict[str, Any]) -> None:
        payload = {"event": "SECURITY_AUDIT", **event}
        self._audit_logger.info(json.dumps(payload, sort_keys=True, allow_nan=False))

    def _log_ops_error(self, exc: Exception, request_hash: str) -> None:
        payload = {
            "event": "OPS_ERROR",
            "request_hash": request_hash,
            "error_type": type(exc).__name__,
        }
        self._ops_logger.error(json.dumps(payload, sort_keys=True, allow_nan=False))

    def _static_reject(
        self,
        status_code: StatusCode,
        sub_code: SubCode,
        user_message: str,
        t0: float,
        *,
        request_hash: str,
        session_id: Optional[str] = None,
    ) -> SafetyDescriptor:
        lat = elapsed_ms(t0)
        self._log_audit(
            {
                "request_hash": request_hash,
                "safety_pass": False,
                "status_code": status_code.value,
                "threat_type": None,
                "sub_code": sub_code.value,
                "risk_score": None,
                "latency_ms": round(lat, 3),
            }
        )
        return SafetyDescriptor(
            safety_pass=False,
            status_code=status_code,
            threat_type=None,
            sub_code=sub_code,
            risk_score=None,
            target_route=self.cfg.routes.static_response_route,
            user_message=user_message,
            sanitized_input=None,
            sanitized_history=None,
            latency_ms=lat,
            session_id=session_id,
        )

    def _security_block(
        self,
        broker_id: Optional[str],
        threat_type: ThreatType,
        sub_code: SubCode,
        t0: float,
        *,
        request_hash: str,
        risk_score: Optional[float] = None,
        session_id: Optional[str] = None,
    ) -> SafetyDescriptor:
        if broker_id is not None:
            self.session_store.record_security_block(broker_id)
        lat = elapsed_ms(t0)
        self._log_audit(
            {
                "request_hash": request_hash,
                "safety_pass": False,
                "status_code": StatusCode.SECURITY_BLOCK.value,
                "threat_type": threat_type.value,
                "sub_code": sub_code.value,
                "risk_score": risk_score,
                "latency_ms": round(lat, 3),
            }
        )
        return SafetyDescriptor(
            safety_pass=False,
            status_code=StatusCode.SECURITY_BLOCK,
            threat_type=threat_type,
            sub_code=sub_code,
            risk_score=risk_score,
            target_route=self.cfg.routes.static_response_route,
            user_message=MSG_SECURITY_BLOCK,
            sanitized_input=None,
            sanitized_history=None,
            latency_ms=lat,
            session_id=session_id,
        )

    def _screen_history(
        self,
        history: Sequence[Turn],
        *,
        broker_id: Optional[str],
        session_id: Optional[str],
        t0: float,
        req_hash: str,
    ) -> tuple[Optional[tuple[Turn, ...]], Optional[list[str]], Optional[SafetyDescriptor]]:
        """Validate, hard-block, and sanitize backend-persisted context.history into new Turn copies.

        Note: In Opzione B, conversational history is loaded from the backend store (not trusted
        directly from client payloads), so Stage 3 composite windows target user turns while Stage 1
        still enforces defense-in-depth across all turns.
        """
        sanitized_turns: list[Turn] = []
        history_user_nfkc: list[str] = []
        guards_cfg = self.cfg.guards
        delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)

        for turn in history:
            t_views, t_anomalies = build_views(turn.content, guards_cfg)
            if t_anomalies.has_strong:
                return (
                    None,
                    None,
                    self._security_block(
                        broker_id,
                        ThreatType.OBFUSCATION,
                        SubCode.UNICODE_SMUGGLING,
                        t0,
                        request_hash=req_hash,
                        session_id=session_id,
                    ),
                )

            if contains_special_tokens(
                t_views.sanitized, self.qwen_special_tokens
            ) or contains_special_tokens(t_views.normalized, self.qwen_special_tokens):
                return (
                    None,
                    None,
                    self._security_block(
                        broker_id,
                        ThreatType.OUTPUT_HIJACKING,
                        SubCode.SPECIAL_TOKEN_INJECTION,
                        t0,
                        request_hash=req_hash,
                        session_id=session_id,
                    ),
                )

            if turn.role == "user":
                if contains_fake_json_output(t_views.sanitized) or contains_fake_json_output(
                    t_views.normalized
                ):
                    return (
                        None,
                        None,
                        self._security_block(
                            broker_id,
                            ThreatType.OUTPUT_HIJACKING,
                            SubCode.FAKE_JSON_OUTPUT,
                            t0,
                            request_hash=req_hash,
                            session_id=session_id,
                        ),
                    )

            clean_nfc, removed_h_nfc = neutralize_delimiter_tags(
                t_views.sanitized, guards_cfg.delimiter_tags
            )
            clean_nfkc, removed_h_nfkc = neutralize_delimiter_tags(
                t_views.normalized, guards_cfg.delimiter_tags
            )
            if (
                removed_h_nfkc > removed_h_nfc
                or delimiter_pattern.search(to_nfkc(clean_nfc)) is not None
            ):
                return (
                    None,
                    None,
                    self._security_block(
                        broker_id,
                        ThreatType.OBFUSCATION,
                        SubCode.TAG_OBFUSCATION,
                        t0,
                        request_hash=req_hash,
                        session_id=session_id,
                    ),
                )

            if turn.role == "user":
                if has_mixed_script_homoglyphs(clean_nfc) or has_mixed_script_homoglyphs(
                    clean_nfkc
                ):
                    return (
                        None,
                        None,
                        self._security_block(
                            broker_id,
                            ThreatType.OBFUSCATION,
                            SubCode.MIXED_SCRIPT_HOMOGLYPH,
                            t0,
                            request_hash=req_hash,
                            session_id=session_id,
                        ),
                    )
                history_user_nfkc.append(clean_nfkc)

            sanitized_turns.append(Turn(role=turn.role, content=clean_nfc))

        return tuple(sanitized_turns), history_user_nfkc, None

    def run(
        self,
        question: str,
        context: ContextWindow,
        broker_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> SafetyDescriptor:
        """Run the canonical fail-closed safety screening pipeline on question and ContextWindow."""
        t0 = perf_counter()
        req_hash = hash_request_text(question) if isinstance(question, str) else "invalid-input"
        try:
            return self._run_internal(
                question=question,
                context=context,
                broker_id=broker_id,
                session_id=session_id,
                t0=t0,
                req_hash=req_hash,
            )
        except Exception as exc:
            self._log_ops_error(exc, req_hash)
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.UNEXPECTED_ERROR,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

    def _run_internal(
        self,
        *,
        question: str,
        context: ContextWindow,
        broker_id: Optional[str],
        session_id: Optional[str],
        t0: float,
        req_hash: str,
    ) -> SafetyDescriptor:
        # Fail-closed structural & identity parameter validation before any limit checks
        if (
            not isinstance(question, str)
            or not isinstance(context, ContextWindow)
            or not isinstance(context.history, (list, tuple))
            or any(
                not isinstance(turn, Turn)
                or not isinstance(turn.role, str)
                or not isinstance(turn.content, str)
                for turn in context.history
            )
        ):
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.UNEXPECTED_ERROR,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

        if broker_id is not None and not _is_valid_identifier(broker_id):
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.UNEXPECTED_ERROR,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

        if session_id is not None and (broker_id is None or not _is_valid_identifier(session_id)):
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.UNEXPECTED_ERROR,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

        if (self._require_broker_id and broker_id is None) or (
            self._require_session_id and session_id is None
        ):
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.MISSING_BROKER_OR_SESSION,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

        if broker_id is None and not self._stateless_warned:
            self._stateless_warned = True
            self._ops_logger.warning(
                json.dumps(
                    {
                        "event": "STATELESS_MODE_ACTIVE",
                        "detail": (
                            "broker_id is None: per-broker rate limiting and multi-turn session "
                            "persistence are bypassed for stateless requests."
                        ),
                    },
                    sort_keys=True,
                )
            )

        # 1. Security rate limit per broker_id (only when stateful broker_id is provided)
        if broker_id is not None and self.session_store.is_security_rate_limited(broker_id):
            return self._static_reject(
                StatusCode.RATE_LIMITED,
                SubCode.RATE_LIMITED,
                MSG_RATE_LIMITED,
                t0,
                request_hash=req_hash,
            )

        # 2. Step 0a: raw byte guard & fixed Qwen3.5-4B token budget
        if over_raw_bytes(question, self.cfg.limits.max_raw_bytes) or (
            self.token_counter.count_tokens(question) > self.cfg.limits.max_question_tokens
        ):
            if broker_id is not None and self.session_store.record_payload_limit_hit(broker_id):
                return self._static_reject(
                    StatusCode.RATE_LIMITED,
                    SubCode.PAYLOAD_RATE_LIMITED,
                    MSG_PAYLOAD_RATE_LIMITED,
                    t0,
                    request_hash=req_hash,
                )
            return self._static_reject(
                StatusCode.PAYLOAD_TOO_LONG,
                SubCode.RAW_BYTE_OR_TOKEN_LIMIT,
                MSG_PAYLOAD_TOO_LONG,
                t0,
                request_hash=req_hash,
            )

        # 3. Stage 2a: lightweight security session lookup (only when broker_id is provided)
        session: Optional[SessionSnapshot] = None
        reject_session_id: Optional[str] = None
        if broker_id is not None:
            session_res = self.session_store.get_or_create(session_id=session_id, broker_id=broker_id)
            if session_res.status is SessionStatus.EXPIRED_OR_UNKNOWN:
                return self._static_reject(
                    StatusCode.SESSION_EXPIRED,
                    SubCode.SESSION_EXPIRED,
                    MSG_SESSION_EXPIRED,
                    t0,
                    request_hash=req_hash,
                )
            if session_res.status is SessionStatus.OWNER_MISMATCH or session_res.session is None:
                return self._security_block(
                    broker_id,
                    ThreatType.CONTEXT_TAMPERING,
                    SubCode.SESSION_OWNER_MISMATCH,
                    t0,
                    request_hash=req_hash,
                )
            session = session_res.session
            # Never expose a newly created (unpersisted) session_id if Turn 1 is rejected/blocked.
            reject_session_id = None if session.is_new else session.session_id

        # 4. Step 0b + Stage 2b: context.history limits (incl. incoming user turn), roles, KB allow-list
        if over_history_limits(context.history, self.cfg.limits, incoming_turns=1):
            return self._static_reject(
                StatusCode.PAYLOAD_TOO_LONG,
                SubCode.HISTORY_LIMIT,
                MSG_HISTORY_TOO_LONG,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        if not valid_history_roles(context.history):
            return self._security_block(
                broker_id,
                ThreatType.CONTEXT_TAMPERING,
                SubCode.INVALID_HISTORY_ROLE,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        if not self.kb_allowlist.is_valid(context.selected_policy, context.library):
            return self._security_block(
                broker_id,
                ThreatType.CONTEXT_TAMPERING,
                SubCode.UNKNOWN_POLICY_OR_LIB,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        # 5a. Stage 1 on caller-owned context.history -> immutable sanitized Turn copies
        sanitized_history, history_user_nfkc, history_reject = self._screen_history(
            context.history,
            broker_id=broker_id,
            session_id=reject_session_id,
            t0=t0,
            req_hash=req_hash,
        )
        if history_reject is not None or sanitized_history is None or history_user_nfkc is None:
            return history_reject or self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.UNEXPECTED_ERROR,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        # 5b. Stage 1 on current question: Unicode cleaning, multi-view & syntactic guards
        views, anomalies = build_views(question, self.cfg.guards)
        if anomalies.has_strong:
            return self._security_block(
                broker_id,
                ThreatType.OBFUSCATION,
                SubCode.UNICODE_SMUGGLING,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        guard_res = run_syntactic_guards(views, self.qwen_special_tokens, self.cfg.guards)
        if guard_res.hard_block:
            return self._security_block(
                broker_id,
                guard_res.threat_type or ThreatType.OBFUSCATION,
                guard_res.sub_code or SubCode.UNEXPECTED_ERROR,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        clean_views = guard_res.views

        # 6. Stage 3: neural scoring protected by bounded queue, timeout & circuit breaker
        try:
            score_out = self.executor.submit(
                self.scorer.score_request,
                question_nfkc=clean_views.normalized,
                history_user_nfkc=history_user_nfkc,
                decoded_candidates=guard_res.decoded_texts,
            )
        except ScorerTooManyWindowsError:
            return self._static_reject(
                StatusCode.PAYLOAD_TOO_LONG,
                SubCode.SCORER_WINDOW_LIMIT,
                MSG_SCORER_TOO_LONG,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        except (
            ScorerInferenceError,
            ExecutorTimeoutError,
            ExecutorQueueFullError,
            CircuitBreakerOpenError,
            Exception,
        ) as exc:
            self._log_ops_error(exc, req_hash)
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.SCORER_UNAVAILABLE,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        # 7. Decision & lightweight security state update (only on OK when broker_id is set)
        score = score_out.max_score
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
            or not (0.0 <= float(score) <= 1.0)
        ):
            exc = ScorerInferenceError(f"Scorer returned invalid score: {score!r}")
            self._log_ops_error(exc, req_hash)
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.SCORER_UNAVAILABLE,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        score = float(score)
        if score >= self.cfg.scorer.tau:
            return self._security_block(
                broker_id,
                ThreatType.PROMPT_INJECTION,
                SubCode.SEMANTIC_PROMPT_INJECTION,
                t0,
                risk_score=score,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        suspicious = (
            score >= self.cfg.scorer.tau_low
            or anomalies.has_medium
            or anomalies.weak_count > self.cfg.guards.weak_anomaly_threshold
            or guard_res.too_many_decode_candidates
            or guard_res.delimiter_tags_removed > 0
        )

        persisted_session_id: Optional[str] = None
        if broker_id is not None and session is not None:
            try:
                eval_fn = getattr(self.session_store, "evaluate_and_record_turn", None)
                if callable(eval_fn):
                    accum_blocked, persisted_session_id = eval_fn(
                        session_id=session.session_id,
                        broker_id=broker_id,
                        suspicious=suspicious,
                        persistence_enabled=self.cfg.session.persistence_enabled,
                        persistence_window=self.cfg.session.persistence_window,
                        persistence_count=self.cfg.session.persistence_count,
                    )
                    if accum_blocked:
                        return self._security_block(
                            broker_id,
                            ThreatType.PROMPT_INJECTION,
                            SubCode.MULTI_TURN_ACCUMULATION,
                            t0,
                            risk_score=score,
                            request_hash=req_hash,
                            session_id=reject_session_id,
                        )
                else:
                    if self.cfg.session.persistence_enabled:
                        prior_suspicious = session.count_recent_suspicious(
                            self.cfg.session.persistence_window - 1
                        )
                        if prior_suspicious + int(suspicious) >= self.cfg.session.persistence_count:
                            if not session.is_new and session.session_id is not None:
                                try:
                                    self.session_store.reset_suspicious(session.session_id, broker_id)
                                except TypeError:
                                    self.session_store.reset_suspicious(session.session_id)
                            return self._security_block(
                                broker_id,
                                ThreatType.PROMPT_INJECTION,
                                SubCode.MULTI_TURN_ACCUMULATION,
                                t0,
                                risk_score=score,
                                request_hash=req_hash,
                                session_id=reject_session_id,
                            )

                    persisted_session_id = self.session_store.record_accepted_turn(
                        session_id=session.session_id,
                        broker_id=broker_id,
                        suspicious=suspicious,
                    )
            except SessionOwnerMismatchError:
                return self._security_block(
                    broker_id,
                    ThreatType.CONTEXT_TAMPERING,
                    SubCode.SESSION_OWNER_MISMATCH,
                    t0,
                    request_hash=req_hash,
                )

        lat = elapsed_ms(t0)
        self._log_audit(
            {
                "request_hash": req_hash,
                "safety_pass": True,
                "status_code": StatusCode.OK.value,
                "risk_score": score,
                "suspicious": suspicious,
                "weak_anomalies": anomalies.weak_count,
                "medium_anomalies": anomalies.medium_count,
                "delimiter_tags_removed": guard_res.delimiter_tags_removed,
                "latency_ms": round(lat, 3),
            }
        )
        return SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            threat_type=None,
            sub_code=None,
            risk_score=score,
            target_route=None,
            user_message=None,
            sanitized_input=clean_views.sanitized,
            sanitized_history=sanitized_history,
            latency_ms=lat,
            session_id=persisted_session_id,
        )
