"""Pipeline entry point for Safety Check: thin fail-closed adapter from SafetyIn to SafetyOut & ChunkSafety."""
from __future__ import annotations

import atexit
import json
import logging
import threading
from typing import Optional

from contracts.common import ContextWindow
from contracts.rag import Chunk
from contracts.safety import (
    ChunkSafetyIn,
    ChunkSafetyOut,
    ChunkVerdict,
    SafetyIn,
    SafetyOut,
)
from safety.contract import StatusCode
from safety.safety_check import (
    MSG_INTERNAL_ERROR,
    SafetyCheck,
    hash_request_text,
)

_ENGINE_LOCK = threading.Lock()
_DEFAULT_ENGINE: Optional[SafetyCheck] = None


def _shutdown_default_engine_at_exit() -> None:
    """Single module-level atexit hook (avoids holding strong refs to replaced engines)."""
    global _DEFAULT_ENGINE
    with _ENGINE_LOCK:
        eng = _DEFAULT_ENGINE
        _DEFAULT_ENGINE = None
    if eng is not None:
        eng.shutdown(wait=False)


atexit.register(_shutdown_default_engine_at_exit)


def _get_default_engine() -> SafetyCheck:
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        with _ENGINE_LOCK:
            if _DEFAULT_ENGINE is None:
                _DEFAULT_ENGINE = SafetyCheck()
    return _DEFAULT_ENGINE


def get_default_engine() -> SafetyCheck:
    """Return (and lazily initialize if needed) the process-wide SafetyCheck engine."""
    return _get_default_engine()


def configure_default_engine(engine: Optional[SafetyCheck]) -> None:
    """Inject or reset the process-wide SafetyCheck singleton used by safety.run.run()."""
    global _DEFAULT_ENGINE
    if engine is not None and not isinstance(engine, SafetyCheck):
        raise TypeError("engine must be a SafetyCheck instance or None")
    with _ENGINE_LOCK:
        prev = _DEFAULT_ENGINE
        _DEFAULT_ENGINE = engine
    if prev is not None and prev is not engine:
        prev.shutdown(wait=False)


def _log_standalone_ops_error(exc: Exception, request_hash: str) -> None:
    payload = {
        "event": "OPS_ERROR",
        "request_hash": request_hash,
        "error_type": type(exc).__name__,
    }
    logging.getLogger("safety.ops").error(json.dumps(payload, sort_keys=True))


def run_with_engine(
    x: SafetyIn,
    engine: SafetyCheck,
    *,
    broker_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> SafetyOut:
    """Fail-closed adapter bridging SafetyIn -> SafetyOut via SafetyCheck.run()."""
    req_hash = (
        hash_request_text(x.question)
        if isinstance(x, SafetyIn) and isinstance(x.question, str)
        else "invalid-input"
    )
    if not isinstance(x, SafetyIn):
        engine._log_ops_error(TypeError("Expected SafetyIn instance"), req_hash)
        return SafetyOut(
            safety_pass=False,
            status_code=str(StatusCode.INTERNAL_ERROR.value),
            question=None,
            context=None,
            user_message=MSG_INTERNAL_ERROR,
        )

    try:
        resolved_broker = broker_id if broker_id is not None else getattr(x, "broker_id", None)
        resolved_session = session_id if session_id is not None else getattr(x, "session_id", None)
        desc = engine.run(
            x.question,
            x.context,
            broker_id=resolved_broker,
            session_id=resolved_session,
        )
    except Exception as exc:
        engine._log_ops_error(exc, req_hash)
        return SafetyOut(
            safety_pass=False,
            status_code=str(StatusCode.INTERNAL_ERROR.value),
            question=None,
            context=None,
            user_message=MSG_INTERNAL_ERROR,
        )

    if not desc.safety_pass or desc.sanitized_input is None or desc.sanitized_history is None:
        return SafetyOut(
            safety_pass=False,
            status_code=str(desc.status_code.value),
            question=None,
            context=None,
            user_message=desc.user_message or MSG_INTERNAL_ERROR,
        )

    raw_attachments = getattr(x.context, "attachments", ())
    sanitized_context = ContextWindow(
        history=list(desc.sanitized_history),
        selected_policy="" if x.context.selected_policy is None else x.context.selected_policy,
        library="" if x.context.library is None else x.context.library,
        attachments=list(raw_attachments) if raw_attachments is not None else [],
        session_id="" if getattr(x.context, "session_id", None) is None else x.context.session_id,
    )
    return SafetyOut(
        safety_pass=True,
        status_code=str(desc.status_code.value),
        question=desc.sanitized_input,
        context=sanitized_context,
        user_message=None,
    )


def run(
    x: SafetyIn,
    *,
    broker_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> SafetyOut:
    """Pipeline entry point: screens SafetyIn fail-closed and returns sanitized SafetyOut."""
    req_hash = (
        hash_request_text(x.question)
        if isinstance(x, SafetyIn) and isinstance(x.question, str)
        else "invalid-input"
    )
    try:
        engine = _get_default_engine()
    except Exception as exc:
        _log_standalone_ops_error(exc, req_hash)
        return SafetyOut(
            safety_pass=False,
            status_code=str(StatusCode.INTERNAL_ERROR.value),
            question=None,
            context=None,
            user_message=MSG_INTERNAL_ERROR,
        )
    return run_with_engine(x, engine, broker_id=broker_id, session_id=session_id)


def run_chunks_with_engine(x: ChunkSafetyIn, engine: SafetyCheck) -> ChunkSafetyOut:
    """Fail-closed screening of attachment chunks before they enter the knowledge base."""
    if not isinstance(x, ChunkSafetyIn) or not isinstance(x.chunks, (list, tuple)):
        engine._log_ops_error(TypeError("Expected ChunkSafetyIn instance"), "invalid-chunks")
        return ChunkSafetyOut([])

    verdicts: list[ChunkVerdict] = []
    for chunk in x.chunks:
        if not isinstance(chunk, Chunk) or not isinstance(chunk.chunk_id, str):
            verdicts.append(
                ChunkVerdict(
                    chunk_id="" if not hasattr(chunk, "chunk_id") else str(chunk.chunk_id),
                    safe=False,
                    status_code=str(StatusCode.INTERNAL_ERROR.value),
                )
            )
            continue
        try:
            safe, status_code = engine.screen_chunk(chunk.text)
            verdicts.append(
                ChunkVerdict(
                    chunk_id=chunk.chunk_id,
                    safe=safe,
                    status_code=str(status_code.value),
                )
            )
        except Exception as exc:
            engine._log_ops_error(exc, hash_request_text(chunk.chunk_id))
            verdicts.append(
                ChunkVerdict(
                    chunk_id=chunk.chunk_id,
                    safe=False,
                    status_code=str(StatusCode.INTERNAL_ERROR.value),
                )
            )
    return ChunkSafetyOut(verdicts)


def run_chunks(x: ChunkSafetyIn) -> ChunkSafetyOut:
    """Pipeline entry point: screen attached document chunks fail-closed before RAG indexing."""
    if not isinstance(x, ChunkSafetyIn) or not isinstance(x.chunks, (list, tuple)):
        _log_standalone_ops_error(TypeError("Expected ChunkSafetyIn instance"), "invalid-chunks")
        return ChunkSafetyOut([])
    try:
        engine = _get_default_engine()
    except Exception as exc:
        _log_standalone_ops_error(exc, "chunk-init")
        return ChunkSafetyOut(
            [
                ChunkVerdict(
                    chunk_id=str(getattr(c, "chunk_id", "")),
                    safe=False,
                    status_code=str(StatusCode.INTERNAL_ERROR.value),
                )
                for c in x.chunks
            ]
        )
    return run_chunks_with_engine(x, engine)
