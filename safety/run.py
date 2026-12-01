"""Pipeline entry point for Safety Check: thin fail-closed adapter from SafetyIn to SafetyOut."""
from __future__ import annotations

import atexit
import json
import logging
import threading
from typing import Optional

from contracts.common import ContextWindow
from contracts.safety import SafetyIn, SafetyOut
from safety.contract import StatusCode
from safety.safety_check import (
    MSG_INTERNAL_ERROR,
    SafetyCheck,
    hash_request_text,
)

_ENGINE_LOCK = threading.Lock()
_DEFAULT_ENGINE: Optional[SafetyCheck] = None


def _get_default_engine() -> SafetyCheck:
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        with _ENGINE_LOCK:
            if _DEFAULT_ENGINE is None:
                engine = SafetyCheck()
                atexit.register(engine.shutdown, wait=False)
                _DEFAULT_ENGINE = engine
    return _DEFAULT_ENGINE


def _log_standalone_ops_error(exc: Exception, request_hash: str) -> None:
    payload = {
        "event": "OPS_ERROR",
        "request_hash": request_hash,
        "error_type": type(exc).__name__,
    }
    logging.getLogger("safety.ops").error(json.dumps(payload, sort_keys=True))


def run_with_engine(x: SafetyIn, engine: SafetyCheck) -> SafetyOut:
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
        broker_id = getattr(x, "broker_id", None)
        session_id = getattr(x, "session_id", None)
        desc = engine.run(
            x.question,
            x.context,
            broker_id=broker_id,
            session_id=session_id,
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

    sanitized_context = ContextWindow(
        history=list(desc.sanitized_history),
        selected_policy=x.context.selected_policy,
        library=x.context.library,
    )
    return SafetyOut(
        safety_pass=True,
        status_code=str(desc.status_code.value),
        question=desc.sanitized_input,
        context=sanitized_context,
        user_message=None,
    )


def run(x: SafetyIn) -> SafetyOut:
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
    return run_with_engine(x, engine)
