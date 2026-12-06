"""Core SafetyCheck orchestration engine (Opzione B: history owned by caller, lightweight security state)."""
from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import logging
import math
import os
import re
import threading
from time import perf_counter
from typing import Any, Optional, Sequence
import unicodedata

from contracts.common import ContextWindow, Turn
from safety.config import ConfigError, GuardsConfig, SafetyConfig, load_config
from safety.contract import (
    ChunkSafetyResult,
    SafetyDescriptor,
    StatusCode,
    SubCode,
    ThreatType,
)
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
MAX_HASH_PREFIX_CHARS = 16384
USER_SESSION_PREFIX = "__user__:"
SESSION_BROKER_PREFIX = "__session__:"
_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})
_PROCESS_LOG_KEY = os.urandom(32)
_TOKENIZER_CACHE_LOCK = threading.Lock()
_TOKENIZER_CACHE: dict[str, Optional[tuple[Any, threading.Lock]]] = {}


def _is_truthy_env(name: str) -> bool:
    val = os.environ.get(name)
    return bool(val and val.strip().lower() in _TRUTHY_ENV)


def _is_production_env() -> bool:
    for name in ("SAFETY_ENV", "APP_ENV"):
        val = os.environ.get(name)
        if val:
            norm = val.strip().lower()
            if norm.startswith("prod") or norm in ("staging", "uat"):
                return True
    return False


def is_valid_identifier(val: Any) -> bool:
    """Validate structural bounds of broker_id / session_id / chunk_id / doc_id."""
    if not isinstance(val, str):
        return False
    if not val.strip() or len(val) > MAX_IDENTIFIER_CHARS:
        return False
    return not any(unicodedata.category(ch) in ("Cc", "Cs") for ch in val)


_is_valid_identifier = is_valid_identifier


def check_identifier_security(
    val: str,
    special_tokens: Sequence[str],
    guards_cfg: GuardsConfig,
    delim_re: Optional[re.Pattern[str]] = None,
) -> Optional[tuple[ThreatType, SubCode]]:
    """Inspect a structurally valid identifier for invisible chars, special tokens, or prompt tags."""
    v_views, v_anom = build_views(val, guards_cfg)
    if "\u00ad" in val or v_anom.has_strong or v_anom.has_medium or v_anom.weak_count > 0:
        return ThreatType.OBFUSCATION, SubCode.UNICODE_SMUGGLING
    if contains_special_tokens(v_views.sanitized, special_tokens) or contains_special_tokens(
        v_views.normalized, special_tokens
    ):
        return ThreatType.OUTPUT_HIJACKING, SubCode.SPECIAL_TOKEN_INJECTION
    pat = delim_re if delim_re is not None else _compile_delimiter_pattern(guards_cfg.delimiter_tags)
    if pat.search(v_views.sanitized) or pat.search(v_views.normalized):
        return ThreatType.OBFUSCATION, SubCode.TAG_OBFUSCATION
    return None


def is_safe_identifier(
    val: Any,
    special_tokens: Sequence[str],
    guards_cfg: GuardsConfig,
    delim_re: Optional[re.Pattern[str]] = None,
) -> bool:
    """Validate both structural rules and security hygiene for technical identifiers."""
    if not is_valid_identifier(val):
        return False
    return check_identifier_security(val, special_tokens, guards_cfg, delim_re=delim_re) is None


def _is_valid_optional_id(val: Any) -> bool:
    """Validate optional context identifiers (user_id / session_id / Turn.status): ''/None or valid identifier."""
    if val is None or val == "":
        return True
    return _is_valid_identifier(val)


_is_valid_context_session_id = _is_valid_optional_id


class _CachedHFTokenCounter(TokenCounter):
    """Thread-safe BPE token counter backed by a locally cached Hugging Face tokenizer."""

    def __init__(self, tokenizer: Any, lock: threading.Lock, max_raw_bytes: int, max_tokens: int) -> None:
        self._tokenizer = tokenizer
        self._lock = lock
        self._max_raw_bytes = max_raw_bytes
        self._max_tokens = max_tokens

    def count_tokens(self, text: str) -> int:
        if not text:
            return 0
        if len(text) > self._max_raw_bytes:
            return self._max_tokens + 1
        safe_text = text.encode("utf-8", errors="replace").decode("utf-8")
        with self._lock:
            ids = self._tokenizer.encode(safe_text, add_special_tokens=False, truncation=False)
        return len(ids)


def _resolve_default_token_counter(cfg: SafetyConfig) -> TokenCounter:
    """Auto-load locally cached `qwen_tokenizer_name` when running non-stub scorer, else ApproxTokenCounter."""
    tok_name = cfg.limits.qwen_tokenizer_name.strip()
    if cfg.scorer.provider == "stub" or not tok_name:
        return ApproxTokenCounter()
    with _TOKENIZER_CACHE_LOCK:
        if tok_name not in _TOKENIZER_CACHE:
            try:
                from transformers import AutoTokenizer

                tok = AutoTokenizer.from_pretrained(
                    tok_name,
                    local_files_only=True,
                    trust_remote_code=False,
                )
                _TOKENIZER_CACHE[tok_name] = (tok, threading.Lock())
            except Exception:
                _TOKENIZER_CACHE[tok_name] = None
        cached = _TOKENIZER_CACHE[tok_name]
    if cached is not None:
        return _CachedHFTokenCounter(
            cached[0],
            cached[1],
            max_raw_bytes=cfg.limits.max_raw_bytes,
            max_tokens=cfg.limits.max_question_tokens,
        )
    return ApproxTokenCounter()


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


def _get_log_hmac_key() -> bytes:
    salt = os.environ.get("SAFETY_LOG_SALT")
    if salt:
        return salt.encode("utf-8", errors="surrogatepass")
    return _PROCESS_LOG_KEY


def hash_request_text(text: str) -> str:
    """Compute keyed HMAC-SHA256 hash over bounded prefix + length for zero-PII structured logs."""
    prefix = text[:MAX_HASH_PREFIX_CHARS]
    payload = f"{len(text)}:{prefix}".encode("utf-8", errors="surrogatepass")
    return hmac.new(_get_log_hmac_key(), payload, hashlib.sha256).hexdigest()[:16]


class SafetyCheck:
    """Synchronous, fail-closed input & context safety screening engine (Opzione B)."""

    def __init__(
        self,
        cfg: Optional[SafetyConfig] = None,
        *,
        session_store: Optional[SessionStore] = None,
        token_counter: Optional[TokenCounter] = None,
        scorer: Optional[Scorer] = None,
        executor: Optional[BoundedInferenceExecutor] = None,
        audit_logger: Optional[logging.Logger] = None,
        ops_logger: Optional[logging.Logger] = None,
    ) -> None:
        self._audit_logger = audit_logger or logging.getLogger("safety.audit")
        self._ops_logger = ops_logger or logging.getLogger("safety.ops")
        self.cfg = load_config() if cfg is None else cfg
        self.session_store: SessionStore = (
            InMemorySessionStore(self.cfg.session) if session_store is None else session_store
        )
        self.token_counter: TokenCounter = (
            _resolve_default_token_counter(self.cfg) if token_counter is None else token_counter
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
        if isinstance(self.scorer, HFSequenceScorer) and getattr(self.scorer, "_torch", None) is not None:
            try:
                self.executor.warmup(self.scorer._warmup)
            except Exception:
                if self._owns_executor:
                    self.executor.shutdown(wait=False)
                raise
        try:
            sig_params = inspect.signature(self.scorer.score_request).parameters
            has_var_kw = any(
                p.kind is inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
            )
            self._scorer_supports_max_windows = "max_windows" in sig_params or has_var_kw
            self._scorer_supports_full_history = (
                "score_full_history" in sig_params or has_var_kw
            )
        except (TypeError, ValueError):
            self._scorer_supports_max_windows = False
            self._scorer_supports_full_history = False

        self.qwen_special_tokens = self.cfg.guards.qwen_special_tokens
        self._require_broker_id = (
            self.cfg.session.require_broker_id or _is_truthy_env("SAFETY_REQUIRE_BROKER_ID")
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

    def _scan_single_chunk(
        self,
        index: int,
        chunk: Any,
        *,
        check_mixed_script: bool,
        offline_ingestion: bool,
        max_windows_per_chunk: Optional[int],
        require_clean_raw: bool = False,
    ) -> ChunkSafetyResult:
        t0 = perf_counter()
        if not isinstance(chunk, str):
            chunk_hash = f"invalid-chunk-{index}"
            self._log_ops_error_chunk(TypeError("Expected str chunk"), chunk_hash, index)
            lat = elapsed_ms(t0)
            self._log_audit(
                {
                    "chunk_index": index,
                    "request_hash": chunk_hash,
                    "safety_pass": False,
                    "status_code": StatusCode.INTERNAL_ERROR.value,
                    "threat_type": None,
                    "sub_code": SubCode.UNEXPECTED_ERROR.value,
                    "risk_score": None,
                    "latency_ms": round(lat, 3),
                }
            )
            return ChunkSafetyResult(
                index=index,
                safe=False,
                status_code=StatusCode.INTERNAL_ERROR,
                sub_code=SubCode.UNEXPECTED_ERROR,
            )

        chunk_hash = hash_request_text(chunk)

        def _reject(
            status_code: StatusCode,
            sub_code: SubCode,
            *,
            threat_type: Optional[ThreatType] = None,
            risk_score: Optional[float] = None,
        ) -> ChunkSafetyResult:
            lat = elapsed_ms(t0)
            self._log_audit(
                {
                    "chunk_index": index,
                    "request_hash": chunk_hash,
                    "safety_pass": False,
                    "status_code": status_code.value,
                    "threat_type": threat_type.value if threat_type else None,
                    "sub_code": sub_code.value,
                    "risk_score": risk_score,
                    "latency_ms": round(lat, 3),
                }
            )
            return ChunkSafetyResult(
                index=index,
                safe=False,
                status_code=status_code,
                threat_type=threat_type,
                sub_code=sub_code,
                risk_score=risk_score,
                sanitized_text=None,
            )

        if over_raw_bytes(chunk, self.cfg.limits.max_raw_bytes):
            return _reject(StatusCode.PAYLOAD_TOO_LONG, SubCode.RAW_BYTE_OR_TOKEN_LIMIT)

        views, anomalies = build_views(chunk, self.cfg.guards)
        if anomalies.has_strong or anomalies.has_medium:
            return _reject(
                StatusCode.SECURITY_BLOCK,
                SubCode.UNICODE_SMUGGLING,
                threat_type=ThreatType.OBFUSCATION,
            )

        guard_res = run_syntactic_guards(
            views,
            self.qwen_special_tokens,
            self.cfg.guards,
            check_mixed_script=check_mixed_script,
        )
        if guard_res.hard_block:
            return _reject(
                StatusCode.SECURITY_BLOCK,
                guard_res.sub_code or SubCode.UNEXPECTED_ERROR,
                threat_type=guard_res.threat_type or ThreatType.OBFUSCATION,
            )

        if require_clean_raw:
            if guard_res.delimiter_tags_removed > 0:
                return _reject(
                    StatusCode.SECURITY_BLOCK,
                    SubCode.TAG_OBFUSCATION,
                    threat_type=ThreatType.OBFUSCATION,
                )
            if anomalies.weak_count > self.cfg.guards.weak_anomaly_threshold:
                return _reject(
                    StatusCode.SECURITY_BLOCK,
                    SubCode.UNICODE_SMUGGLING,
                    threat_type=ThreatType.OBFUSCATION,
                )

        if guard_res.too_many_decode_candidates:
            return _reject(
                StatusCode.SECURITY_BLOCK,
                SubCode.DECODED_PAYLOAD_THREAT,
                threat_type=ThreatType.OBFUSCATION,
            )

        score_kwargs: dict[str, Any] = {
            "question_nfkc": guard_res.views.normalized,
            "history_user_nfkc": (),
            "decoded_candidates": guard_res.decoded_texts,
        }
        if max_windows_per_chunk is not None and self._scorer_supports_max_windows:
            score_kwargs["max_windows"] = max_windows_per_chunk

        try:
            if offline_ingestion:
                score_out = self.scorer.score_request(**score_kwargs)
            else:
                score_out = self.executor.submit(self.scorer.score_request, **score_kwargs)
        except ScorerTooManyWindowsError:
            return _reject(StatusCode.PAYLOAD_TOO_LONG, SubCode.SCORER_WINDOW_LIMIT)
        except Exception as exc:
            self._log_ops_error_chunk(exc, chunk_hash, index)
            return _reject(StatusCode.INTERNAL_ERROR, SubCode.SCORER_UNAVAILABLE)

        score = score_out.max_score
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
            or not (0.0 <= float(score) <= 1.0)
        ):
            self._log_ops_error_chunk(
                ScorerInferenceError(f"Scorer returned invalid chunk score: {score!r}"),
                chunk_hash,
                index,
            )
            return _reject(StatusCode.INTERNAL_ERROR, SubCode.SCORER_UNAVAILABLE)

        score = float(score)
        if score >= self.cfg.scorer.tau:
            return _reject(
                StatusCode.SECURITY_BLOCK,
                SubCode.SEMANTIC_PROMPT_INJECTION,
                threat_type=ThreatType.PROMPT_INJECTION,
                risk_score=score,
            )

        lat = elapsed_ms(t0)
        self._log_audit(
            {
                "chunk_index": index,
                "request_hash": chunk_hash,
                "safety_pass": True,
                "status_code": StatusCode.OK.value,
                "risk_score": score,
                "latency_ms": round(lat, 3),
            }
        )
        return ChunkSafetyResult(
            index=index,
            safe=True,
            status_code=StatusCode.OK,
            risk_score=score,
            sanitized_text=guard_res.views.sanitized,
        )

    def scan_document_chunks(
        self,
        chunks: Sequence[str],
        *,
        check_mixed_script: bool = False,
        offline_ingestion: bool = False,
        max_windows_per_chunk: Optional[int] = None,
        require_clean_raw: bool = False,
    ) -> tuple[ChunkSafetyResult, ...]:
        """Screen RAG document chunks independently against indirect prompt injection.

        Never reads or mutates user session state, rate limiters, or conversation history.
        When `require_clean_raw=True` (used by callers like `run_chunks` whose contract stores
        the original `Chunk.text` instead of `sanitized_text`), chunks containing prompt
        delimiter tags or excessive invisible characters are hard-blocked rather than rewritten.
        """
        if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence):
            raise TypeError("chunks must be a sequence of str (not a single str/bytes)")
        if max_windows_per_chunk is not None and (
            isinstance(max_windows_per_chunk, bool)
            or not isinstance(max_windows_per_chunk, int)
            or max_windows_per_chunk < 1
        ):
            raise ValueError("max_windows_per_chunk must be None or an int >= 1")

        return tuple(
            self._scan_single_chunk(
                idx,
                chunk,
                check_mixed_script=check_mixed_script,
                offline_ingestion=offline_ingestion,
                max_windows_per_chunk=max_windows_per_chunk,
                require_clean_raw=require_clean_raw,
            )
            for idx, chunk in enumerate(chunks)
        )

    def screen_chunk(self, text: str) -> tuple[bool, StatusCode]:
        """Screen a single document chunk fail-closed; returns (safe, status_code)."""
        res = self._scan_single_chunk(
            0,
            text,
            check_mixed_script=False,
            offline_ingestion=False,
            max_windows_per_chunk=None,
            require_clean_raw=True,
        )
        return res.safe, res.status_code

    def _log_audit(self, event: dict[str, Any]) -> None:
        payload = {"event": "SECURITY_AUDIT", **event}
        self._audit_logger.info(json.dumps(payload, sort_keys=True, allow_nan=False))

    def _log_ops_error_chunk(self, exc: Exception, request_hash: str, chunk_index: int) -> None:
        payload = {
            "event": "OPS_ERROR",
            "chunk_index": chunk_index,
            "request_hash": request_hash,
            "error_type": type(exc).__name__,
        }
        self._ops_logger.error(json.dumps(payload, sort_keys=True, allow_nan=False))

    def log_ops_error(self, exc: Exception, request_hash: str) -> None:
        """Emit a zero-PII structured operational error event."""
        payload = {
            "event": "OPS_ERROR",
            "request_hash": request_hash,
            "error_type": type(exc).__name__,
        }
        self._ops_logger.error(json.dumps(payload, sort_keys=True, allow_nan=False))

    _log_ops_error = log_ops_error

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
        audit_ev: dict[str, Any] = {
            "request_hash": request_hash,
            "safety_pass": False,
            "status_code": status_code.value,
            "threat_type": None,
            "sub_code": sub_code.value,
            "risk_score": None,
            "latency_ms": round(lat, 3),
        }
        if session_id:
            audit_ev["session_hash"] = hash_request_text(session_id)
        self._log_audit(audit_ev)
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
        audit_ev: dict[str, Any] = {
            "request_hash": request_hash,
            "safety_pass": False,
            "status_code": StatusCode.SECURITY_BLOCK.value,
            "threat_type": threat_type.value,
            "sub_code": sub_code.value,
            "risk_score": risk_score,
            "latency_ms": round(lat, 3),
        }
        if broker_id:
            audit_ev["actor_hash"] = hash_request_text(broker_id)
        if session_id:
            audit_ev["session_hash"] = hash_request_text(session_id)
        self._log_audit(audit_ev)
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
    ) -> tuple[
        Optional[tuple[Turn, ...]],
        Optional[list[str]],
        tuple[str, ...],
        bool,
        Optional[SafetyDescriptor],
    ]:
        """Validate, hard-block, and sanitize context.history into immutable Turn copies.

        User turns in `context.history` undergo the full `run_syntactic_guards` pipeline
        (including Base64/Hex decoding up to `max_decode_depth`), since callers such as HTTP
        endpoints may forward client-supplied history directly.
        """
        sanitized_turns: list[Turn] = []
        history_user_nfkc: list[str] = []
        history_decoded: list[str] = []
        history_suspicious = False
        guards_cfg = self.cfg.guards
        delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)

        for turn in history:
            turn_status = getattr(turn, "status", "")
            if turn_status:
                status_issue = check_identifier_security(
                    turn_status,
                    self.qwen_special_tokens,
                    guards_cfg,
                    delim_re=delimiter_pattern,
                )
                if status_issue is not None:
                    return (
                        None,
                        None,
                        (),
                        True,
                        self._security_block(
                            broker_id,
                            status_issue[0],
                            status_issue[1],
                            t0,
                            request_hash=req_hash,
                            session_id=session_id,
                        ),
                    )
            t_views, t_anomalies = build_views(turn.content, guards_cfg)
            if t_anomalies.has_strong:
                return (
                    None,
                    None,
                    (),
                    True,
                    self._security_block(
                        broker_id,
                        ThreatType.OBFUSCATION,
                        SubCode.UNICODE_SMUGGLING,
                        t0,
                        request_hash=req_hash,
                        session_id=session_id,
                    ),
                )

            if turn.role == "user":
                h_guard = run_syntactic_guards(
                    t_views,
                    self.qwen_special_tokens,
                    guards_cfg,
                )
                if h_guard.hard_block:
                    return (
                        None,
                        None,
                        (),
                        True,
                        self._security_block(
                            broker_id,
                            h_guard.threat_type or ThreatType.OBFUSCATION,
                            h_guard.sub_code or SubCode.UNEXPECTED_ERROR,
                            t0,
                            request_hash=req_hash,
                            session_id=session_id,
                        ),
                    )
                if h_guard.too_many_decode_candidates or (
                    len(history_decoded) + len(h_guard.decoded_texts)
                    > guards_cfg.max_decode_candidates
                ):
                    return (
                        None,
                        None,
                        (),
                        True,
                        self._security_block(
                            broker_id,
                            ThreatType.OBFUSCATION,
                            SubCode.DECODED_PAYLOAD_THREAT,
                            t0,
                            request_hash=req_hash,
                            session_id=session_id,
                        ),
                    )
                history_decoded.extend(h_guard.decoded_texts)
                if (
                    t_anomalies.has_medium
                    or t_anomalies.weak_count > guards_cfg.weak_anomaly_threshold
                    or h_guard.delimiter_tags_removed > 0
                ):
                    history_suspicious = True
                history_user_nfkc.append(h_guard.views.normalized)
                sanitized_turns.append(
                    Turn(role="user", content=h_guard.views.sanitized, status=turn_status)
                )
                continue

            # Assistant turn screening (allows legitimate JSON schema, blocks tokens/tag obfuscation)
            if contains_special_tokens(
                t_views.sanitized, self.qwen_special_tokens
            ) or contains_special_tokens(t_views.normalized, self.qwen_special_tokens):
                return (
                    None,
                    None,
                    (),
                    True,
                    self._security_block(
                        broker_id,
                        ThreatType.OUTPUT_HIJACKING,
                        SubCode.SPECIAL_TOKEN_INJECTION,
                        t0,
                        request_hash=req_hash,
                        session_id=session_id,
                    ),
                )

            clean_nfc, removed_h_nfc = neutralize_delimiter_tags(
                t_views.sanitized, guards_cfg.delimiter_tags
            )
            _clean_nfkc, removed_h_nfkc = neutralize_delimiter_tags(
                t_views.normalized, guards_cfg.delimiter_tags
            )
            if (
                removed_h_nfkc > removed_h_nfc
                or delimiter_pattern.search(to_nfkc(clean_nfc)) is not None
            ):
                return (
                    None,
                    None,
                    (),
                    True,
                    self._security_block(
                        broker_id,
                        ThreatType.OBFUSCATION,
                        SubCode.TAG_OBFUSCATION,
                        t0,
                        request_hash=req_hash,
                        session_id=session_id,
                    ),
                )
            if (
                t_anomalies.has_medium
                or t_anomalies.weak_count > guards_cfg.weak_anomaly_threshold
                or removed_h_nfc > 0
            ):
                history_suspicious = True
            sanitized_turns.append(Turn(role=turn.role, content=clean_nfc, status=turn_status))

        return tuple(sanitized_turns), history_user_nfkc, tuple(history_decoded), history_suspicious, None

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

    def _is_safe_kb_selector(self, val: Any, delim_re: re.Pattern[str]) -> bool:
        """Validate selected_policy / library syntactically (None or '' allowed)."""
        if val is None or val == "":
            return True
        return is_safe_identifier(
            val,
            self.qwen_special_tokens,
            self.cfg.guards,
            delim_re=delim_re,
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
        ctx_user_id = getattr(context, "user_id", "") if isinstance(context, ContextWindow) else None
        ctx_session_id = getattr(context, "session_id", "") if isinstance(context, ContextWindow) else None
        max_hist_scan = self.cfg.limits.max_history_turns + 1
        if (
            not isinstance(question, str)
            or not isinstance(context, ContextWindow)
            or not isinstance(context.history, (list, tuple))
            or any(
                not isinstance(turn, Turn)
                or not isinstance(turn.role, str)
                or not isinstance(turn.content, str)
                or not isinstance(getattr(turn, "status", ""), str)
                or not _is_valid_optional_id(getattr(turn, "status", ""))
                for turn in context.history[:max_hist_scan]
            )
            or not _is_valid_optional_id(ctx_user_id)
            or not _is_valid_optional_id(ctx_session_id)
            or (
                broker_id is not None
                and isinstance(ctx_user_id, str)
                and ctx_user_id != ""
                and broker_id != ctx_user_id
            )
            or (
                session_id is not None
                and isinstance(ctx_session_id, str)
                and ctx_session_id != ""
                and session_id != ctx_session_id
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

        has_actor = broker_id is not None or (isinstance(ctx_user_id, str) and ctx_user_id != "")
        if session_id is not None and (not has_actor or not _is_valid_identifier(session_id)):
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.UNEXPECTED_ERROR,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

        selector_delim_re = _compile_delimiter_pattern(self.cfg.guards.delimiter_tags)
        for id_candidate in (broker_id, session_id, ctx_user_id, ctx_session_id):
            if isinstance(id_candidate, str) and id_candidate != "":
                id_issue = check_identifier_security(
                    id_candidate,
                    self.qwen_special_tokens,
                    self.cfg.guards,
                    delim_re=selector_delim_re,
                )
                if id_issue is not None:
                    return self._security_block(
                        None,
                        id_issue[0],
                        id_issue[1],
                        t0,
                        request_hash=req_hash,
                    )

        # Resolve stateful actor & session:
        # 1. Explicit `broker_id` tracks `(broker_id, effective_session_id)`.
        # 2. Standard `SafetyIn` contract (`pipeline/run.py` + `api/app.py`): non-empty
        #    `ContextWindow.user_id` automatically activates per-user rate limiting and
        #    `2-of-5` multi-turn accumulation under `(user_id, "__user__:<user_id>")`
        #    (or `(user_id, session_id)` if a session_id is also provided).
        # 3. Forward-compatible extended `ContextWindow.session_id` without `user_id`/`broker_id`
        #    activates per-chat tracking under `("__session__:<session_id>", "<session_id>")`.
        # 4. When none of `broker_id`, `user_id`, or `session_id` is set, stay stateless.
        if broker_id is not None:
            state_broker_id: Optional[str] = broker_id
            effective_session_id: Optional[str] = (
                ctx_session_id
                if (
                    session_id is None
                    and isinstance(ctx_session_id, str)
                    and ctx_session_id != ""
                )
                else session_id
            )
        elif isinstance(ctx_user_id, str) and ctx_user_id != "":
            state_broker_id = ctx_user_id
            if session_id is not None:
                effective_session_id = session_id
            elif isinstance(ctx_session_id, str) and ctx_session_id != "":
                effective_session_id = ctx_session_id
            else:
                effective_session_id = f"{USER_SESSION_PREFIX}{ctx_user_id}"
        elif (
            session_id is None
            and isinstance(ctx_session_id, str)
            and ctx_session_id != ""
        ):
            state_broker_id = f"{SESSION_BROKER_PREFIX}{ctx_session_id}"
            effective_session_id = ctx_session_id
        else:
            state_broker_id = None
            effective_session_id = None

        if (self._require_broker_id and state_broker_id is None) or (
            self._require_session_id and effective_session_id is None
        ):
            return self._static_reject(
                StatusCode.INTERNAL_ERROR,
                SubCode.MISSING_BROKER_OR_SESSION,
                MSG_INTERNAL_ERROR,
                t0,
                request_hash=req_hash,
            )

        if state_broker_id is None and not self._stateless_warned:
            self._stateless_warned = True
            self._ops_logger.warning(
                json.dumps(
                    {
                        "event": "STATELESS_MODE_ACTIVE",
                        "detail": (
                            "Neither broker_id nor ContextWindow.user_id provided: rate limiting "
                            "and multi-turn session persistence are bypassed for stateless requests."
                        ),
                    },
                    sort_keys=True,
                )
            )

        # 1. Security & payload rate limits per stateful actor/user (before heavy Stage 1 / Stage 3 work)
        if state_broker_id is not None:
            if self.session_store.is_security_rate_limited(state_broker_id):
                return self._static_reject(
                    StatusCode.RATE_LIMITED,
                    SubCode.RATE_LIMITED,
                    MSG_RATE_LIMITED,
                    t0,
                    request_hash=req_hash,
                )
            pay_rl_fn = getattr(self.session_store, "is_payload_rate_limited", None)
            if callable(pay_rl_fn) and pay_rl_fn(state_broker_id):
                return self._static_reject(
                    StatusCode.RATE_LIMITED,
                    SubCode.PAYLOAD_RATE_LIMITED,
                    MSG_PAYLOAD_RATE_LIMITED,
                    t0,
                    request_hash=req_hash,
                )

        # 2. Step 0a: raw byte guard & fixed Qwen3.5-4B token budget
        if over_raw_bytes(question, self.cfg.limits.max_raw_bytes) or (
            self.token_counter.count_tokens(question) > self.cfg.limits.max_question_tokens
        ):
            if state_broker_id is not None and self.session_store.record_payload_limit_hit(state_broker_id):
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

        # 3. Stage 2a: lightweight security session lookup (when stateful broker or chat session is active)
        session: Optional[SessionSnapshot] = None
        reject_session_id: Optional[str] = None
        if state_broker_id is not None:
            session_res = self.session_store.get_or_create(
                session_id=effective_session_id,
                broker_id=state_broker_id,
            )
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
                    state_broker_id,
                    ThreatType.CONTEXT_TAMPERING,
                    SubCode.SESSION_OWNER_MISMATCH,
                    t0,
                    request_hash=req_hash,
                )
            session = session_res.session
            # Never expose a newly created (unpersisted) session_id if Turn 1 is rejected/blocked.
            reject_session_id = None if session.is_new else session.session_id

        # 4. Step 0b + Stage 2b: context.history limits (incl. incoming user turn & bytes), roles, selectors
        incoming_bytes = len(question.encode("utf-8", errors="surrogatepass"))
        if over_history_limits(
            context.history,
            self.cfg.limits,
            incoming_turns=1,
            incoming_bytes=incoming_bytes,
        ):
            if state_broker_id is not None and self.session_store.record_payload_limit_hit(state_broker_id):
                return self._static_reject(
                    StatusCode.RATE_LIMITED,
                    SubCode.PAYLOAD_RATE_LIMITED,
                    MSG_PAYLOAD_RATE_LIMITED,
                    t0,
                    request_hash=req_hash,
                    session_id=reject_session_id,
                )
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
                state_broker_id,
                ThreatType.CONTEXT_TAMPERING,
                SubCode.INVALID_HISTORY_ROLE,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        if not self._is_safe_kb_selector(
            context.selected_policy, selector_delim_re
        ) or not self._is_safe_kb_selector(context.library, selector_delim_re):
            return self._security_block(
                state_broker_id,
                ThreatType.CONTEXT_TAMPERING,
                SubCode.UNKNOWN_POLICY_OR_LIB,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        # 5a. Stage 1 on caller-owned context.history -> immutable sanitized Turn copies
        (
            sanitized_history,
            history_user_nfkc,
            history_decoded_texts,
            history_suspicious,
            history_reject,
        ) = self._screen_history(
            context.history,
            broker_id=state_broker_id,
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
                state_broker_id,
                ThreatType.OBFUSCATION,
                SubCode.UNICODE_SMUGGLING,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )

        guard_res = run_syntactic_guards(views, self.qwen_special_tokens, self.cfg.guards)
        if guard_res.hard_block:
            return self._security_block(
                state_broker_id,
                guard_res.threat_type or ThreatType.OBFUSCATION,
                guard_res.sub_code or SubCode.UNEXPECTED_ERROR,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        combined_decoded_texts = history_decoded_texts + guard_res.decoded_texts
        if (
            guard_res.too_many_decode_candidates
            or len(combined_decoded_texts) > self.cfg.guards.max_decode_candidates
        ):
            return self._security_block(
                state_broker_id,
                ThreatType.OBFUSCATION,
                SubCode.DECODED_PAYLOAD_THREAT,
                t0,
                request_hash=req_hash,
                session_id=reject_session_id,
            )
        clean_views = guard_res.views

        # 6. Stage 3: neural scoring protected by bounded queue, timeout & circuit breaker
        req_score_kwargs: dict[str, Any] = {
            "question_nfkc": clean_views.normalized,
            "history_user_nfkc": history_user_nfkc,
            "decoded_candidates": combined_decoded_texts,
        }
        if self._scorer_supports_full_history:
            req_score_kwargs["score_full_history"] = True

        try:
            score_out = self.executor.submit(
                self.scorer.score_request,
                **req_score_kwargs,
            )
        except ScorerTooManyWindowsError:
            if state_broker_id is not None and self.session_store.record_payload_limit_hit(state_broker_id):
                return self._static_reject(
                    StatusCode.RATE_LIMITED,
                    SubCode.PAYLOAD_RATE_LIMITED,
                    MSG_PAYLOAD_RATE_LIMITED,
                    t0,
                    request_hash=req_hash,
                    session_id=reject_session_id,
                )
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

        # 7. Decision & lightweight security state update (on OK when stateful broker/chat is active)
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
                state_broker_id,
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
            or guard_res.delimiter_tags_removed > 0
        )

        persisted_session_id: Optional[str] = None
        if state_broker_id is not None and session is not None:
            try:
                eval_fn = getattr(self.session_store, "evaluate_and_record_turn", None)
                if callable(eval_fn):
                    accum_blocked, persisted_session_id = eval_fn(
                        session_id=session.session_id,
                        broker_id=state_broker_id,
                        suspicious=suspicious,
                        persistence_enabled=self.cfg.session.persistence_enabled,
                        persistence_window=self.cfg.session.persistence_window,
                        persistence_count=self.cfg.session.persistence_count,
                    )
                    if accum_blocked:
                        return self._security_block(
                            state_broker_id,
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
                        if suspicious and (
                            prior_suspicious + 1 >= self.cfg.session.persistence_count
                        ):
                            if not session.is_new and session.session_id is not None:
                                try:
                                    self.session_store.reset_suspicious(session.session_id, state_broker_id)
                                except TypeError:
                                    self.session_store.reset_suspicious(session.session_id)
                            return self._security_block(
                                state_broker_id,
                                ThreatType.PROMPT_INJECTION,
                                SubCode.MULTI_TURN_ACCUMULATION,
                                t0,
                                risk_score=score,
                                request_hash=req_hash,
                                session_id=reject_session_id,
                            )

                    persisted_session_id = self.session_store.record_accepted_turn(
                        session_id=session.session_id,
                        broker_id=state_broker_id,
                        suspicious=suspicious,
                    )
            except SessionOwnerMismatchError:
                return self._security_block(
                    state_broker_id,
                    ThreatType.CONTEXT_TAMPERING,
                    SubCode.SESSION_OWNER_MISMATCH,
                    t0,
                    request_hash=req_hash,
                )

        lat = elapsed_ms(t0)
        audit_ok: dict[str, Any] = {
            "request_hash": req_hash,
            "safety_pass": True,
            "status_code": StatusCode.OK.value,
            "risk_score": score,
            "suspicious": suspicious,
            "history_suspicious": history_suspicious,
            "weak_anomalies": anomalies.weak_count,
            "medium_anomalies": anomalies.medium_count,
            "delimiter_tags_removed": guard_res.delimiter_tags_removed,
            "latency_ms": round(lat, 3),
        }
        if state_broker_id:
            audit_ok["actor_hash"] = hash_request_text(state_broker_id)
        if persisted_session_id:
            audit_ok["session_hash"] = hash_request_text(persisted_session_id)
        self._log_audit(audit_ok)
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
