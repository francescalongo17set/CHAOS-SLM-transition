"""Tests for safety/contract.py: immutability, zero-leakage client payload, and fail-closed invariants."""
from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from contracts.common import Turn
from safety.contract import SafetyDescriptor, StatusCode, SubCode, ThreatType


def test_safety_descriptor_is_frozen():
    desc = SafetyDescriptor(
        safety_pass=True,
        status_code=StatusCode.OK,
        risk_score=0.1,
        sanitized_input="Domanda pulita",
        sanitized_history=(Turn("user", "Ciao"),),
        latency_ms=1.5,
        session_id="sess-1",
    )
    with pytest.raises(FrozenInstanceError):
        desc.safety_pass = False  # type: ignore[misc]


def test_to_client_payload_strips_internal_fields_and_includes_session_id():
    ok_desc = SafetyDescriptor(
        safety_pass=True,
        status_code=StatusCode.OK,
        risk_score=0.12,
        sanitized_input="Domanda pulita",
        sanitized_history=(Turn("user", "Buongiorno"), Turn("assistant", "Salve")),
        latency_ms=2.3,
        session_id="sess-abc",
    )
    payload = ok_desc.to_client_payload()
    assert payload == {
        "safety_pass": True,
        "status_code": "OK",
        "target_route": None,
        "user_message": None,
        "session_id": "sess-abc",
    }
    assert type(payload["status_code"]) is str
    for forbidden in (
        "risk_score",
        "sub_code",
        "threat_type",
        "latency_ms",
        "sanitized_input",
        "sanitized_history",
    ):
        assert forbidden not in payload


def test_to_client_payload_omits_session_id_when_none_and_hides_block_diagnostics():
    blocked = SafetyDescriptor(
        safety_pass=False,
        status_code=StatusCode.SECURITY_BLOCK,
        threat_type=ThreatType.PROMPT_INJECTION,
        sub_code=SubCode.SEMANTIC_PROMPT_INJECTION,
        risk_score=0.95,
        target_route="static_response",
        user_message="Richiesta non consentita.",
        sanitized_input=None,
        sanitized_history=None,
        latency_ms=4.0,
        session_id=None,
    )
    payload = blocked.to_client_payload()
    assert payload == {
        "safety_pass": False,
        "status_code": "SECURITY_BLOCK",
        "target_route": "static_response",
        "user_message": "Richiesta non consentita.",
    }
    assert "session_id" not in payload
    for forbidden in (
        "risk_score",
        "sub_code",
        "threat_type",
        "latency_ms",
        "sanitized_input",
        "sanitized_history",
    ):
        assert forbidden not in payload


@pytest.mark.parametrize(
    "status",
    [
        StatusCode.PAYLOAD_TOO_LONG,
        StatusCode.SESSION_EXPIRED,
        StatusCode.RATE_LIMITED,
        StatusCode.SECURITY_BLOCK,
        StatusCode.INTERNAL_ERROR,
    ],
)
def test_all_non_ok_outcomes_enforce_sanitized_none_and_static_route(status: StatusCode):
    desc = SafetyDescriptor(
        safety_pass=False,
        status_code=status,
        target_route="static_response",
        user_message="Messaggio neutro.",
        sanitized_input=None,
        sanitized_history=None,
    )
    assert desc.sanitized_input is None
    assert desc.sanitized_history is None
    assert desc.target_route == "static_response"

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=False,
            status_code=status,
            target_route="static_response",
            user_message="Messaggio neutro.",
            sanitized_input="leak!",
            sanitized_history=None,
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=False,
            status_code=status,
            target_route="static_response",
            user_message="Messaggio neutro.",
            sanitized_input=None,
            sanitized_history=(Turn("user", "leak"),),
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=False,
            status_code=status,
            target_route=None,
            user_message="Messaggio neutro.",
            sanitized_input=None,
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=False,
            status_code=status,
            target_route="static_response",
            user_message="",
            sanitized_input=None,
        )


def test_ok_descriptor_enforces_sanitized_input_and_tuple_sanitized_history():
    ok_empty = SafetyDescriptor(
        safety_pass=True,
        status_code=StatusCode.OK,
        sanitized_input="ok",
        sanitized_history=(),
    )
    assert ok_empty.sanitized_history == ()

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            sanitized_input=None,
            sanitized_history=(),
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            sanitized_input=12345,  # type: ignore[arg-type]
            sanitized_history=(),
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            sanitized_input="ok",
            sanitized_history=None,
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            sanitized_input="ok",
            sanitized_history=[Turn("user", "list-not-tuple")],  # type: ignore[arg-type]
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            sanitized_input="ok",
            sanitized_history=("not-a-turn",),  # type: ignore[arg-type]
        )

    with pytest.raises(ValueError):
        SafetyDescriptor(
            safety_pass=True,
            status_code=StatusCode.OK,
            sanitized_input="ok",
            sanitized_history=(),
            target_route="static_response",
        )


def test_descriptor_rejects_bool_nan_inf_scores_latency_and_blank_session_id():
    for bad_score in (True, False, float("nan"), float("inf"), -0.01, 1.01):
        with pytest.raises(ValueError):
            SafetyDescriptor(
                safety_pass=True,
                status_code=StatusCode.OK,
                risk_score=bad_score,  # type: ignore[arg-type]
                sanitized_input="ok",
                sanitized_history=(),
            )

    for bad_lat in (True, False, float("nan"), float("inf"), -1.0):
        with pytest.raises(ValueError):
            SafetyDescriptor(
                safety_pass=True,
                status_code=StatusCode.OK,
                sanitized_input="ok",
                sanitized_history=(),
                latency_ms=bad_lat,  # type: ignore[arg-type]
            )

    for bad_sid in ("", "   ", 123):
        with pytest.raises(ValueError):
            SafetyDescriptor(
                safety_pass=True,
                status_code=StatusCode.OK,
                sanitized_input="ok",
                sanitized_history=(),
                session_id=bad_sid,  # type: ignore[arg-type]
            )
