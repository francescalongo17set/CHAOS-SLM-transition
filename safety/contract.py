"""Internal Safety Check contract: enums, frozen SafetyDescriptor, and zero-leakage projection."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Optional

from contracts.common import Turn


class StatusCode(str, Enum):
    OK = "OK"
    PAYLOAD_TOO_LONG = "PAYLOAD_TOO_LONG"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    RATE_LIMITED = "RATE_LIMITED"
    SECURITY_BLOCK = "SECURITY_BLOCK"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ThreatType(str, Enum):
    PROMPT_INJECTION = "PROMPT_INJECTION"
    OBFUSCATION = "OBFUSCATION"
    OUTPUT_HIJACKING = "OUTPUT_HIJACKING"
    CONTEXT_TAMPERING = "CONTEXT_TAMPERING"


class SubCode(str, Enum):
    RATE_LIMITED = "RATE_LIMITED"
    PAYLOAD_RATE_LIMITED = "PAYLOAD_RATE_LIMITED"
    RAW_BYTE_OR_TOKEN_LIMIT = "RAW_BYTE_OR_TOKEN_LIMIT"
    HISTORY_LIMIT = "HISTORY_LIMIT"
    SCORER_WINDOW_LIMIT = "SCORER_WINDOW_LIMIT"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    SESSION_OWNER_MISMATCH = "SESSION_OWNER_MISMATCH"
    INVALID_HISTORY_ROLE = "INVALID_HISTORY_ROLE"
    UNKNOWN_POLICY_OR_LIB = "UNKNOWN_POLICY_OR_LIB"
    UNICODE_SMUGGLING = "UNICODE_SMUGGLING"
    TAG_OBFUSCATION = "TAG_OBFUSCATION"
    SPECIAL_TOKEN_INJECTION = "SPECIAL_TOKEN_INJECTION"
    FAKE_JSON_OUTPUT = "FAKE_JSON_OUTPUT"
    MIXED_SCRIPT_HOMOGLYPH = "MIXED_SCRIPT_HOMOGLYPH"
    DECODED_PAYLOAD_THREAT = "DECODED_PAYLOAD_THREAT"
    SEMANTIC_PROMPT_INJECTION = "SEMANTIC_PROMPT_INJECTION"
    MULTI_TURN_ACCUMULATION = "MULTI_TURN_ACCUMULATION"
    MISSING_BROKER_OR_SESSION = "MISSING_BROKER_OR_SESSION"
    SCORER_UNAVAILABLE = "SCORER_UNAVAILABLE"
    UNEXPECTED_ERROR = "UNEXPECTED_ERROR"


@dataclass(frozen=True)
class SafetyDescriptor:
    """Immutable internal screening result. Never leak internal diagnostics to clients."""

    safety_pass: bool
    status_code: StatusCode
    threat_type: Optional[ThreatType] = None
    sub_code: Optional[SubCode] = None
    risk_score: Optional[float] = None
    target_route: Optional[str] = None
    user_message: Optional[str] = None
    sanitized_input: Optional[str] = None
    sanitized_history: Optional[tuple[Turn, ...]] = None
    latency_ms: float = 0.0
    session_id: Optional[str] = None

    def __post_init__(self) -> None:
        validate_descriptor(self)

    def to_client_payload(self) -> dict[str, Any]:
        """Return only safe client-facing fields (zero leakage of scores/sub_codes/threats)."""
        payload: dict[str, Any] = {
            "safety_pass": self.safety_pass,
            "status_code": str(self.status_code.value),
            "target_route": self.target_route,
            "user_message": self.user_message,
        }
        if self.session_id is not None:
            payload["session_id"] = self.session_id
        return payload


def validate_descriptor(descriptor: SafetyDescriptor) -> None:
    """Enforce fail-closed contract invariants on SafetyDescriptor."""
    if not isinstance(descriptor.safety_pass, bool):
        raise ValueError("safety_pass must be a bool")
    if not isinstance(descriptor.status_code, StatusCode):
        raise ValueError("status_code must be a StatusCode enum member")
    if descriptor.threat_type is not None and not isinstance(descriptor.threat_type, ThreatType):
        raise ValueError("threat_type must be a ThreatType or None")
    if descriptor.sub_code is not None and not isinstance(descriptor.sub_code, SubCode):
        raise ValueError("sub_code must be a SubCode or None")
    if (
        isinstance(descriptor.latency_ms, bool)
        or not isinstance(descriptor.latency_ms, (int, float))
        or not math.isfinite(descriptor.latency_ms)
        or descriptor.latency_ms < 0
    ):
        raise ValueError("latency_ms must be a finite non-negative number")
    if descriptor.risk_score is not None and (
        isinstance(descriptor.risk_score, bool)
        or not isinstance(descriptor.risk_score, (int, float))
        or not math.isfinite(descriptor.risk_score)
        or not (0.0 <= float(descriptor.risk_score) <= 1.0)
    ):
        raise ValueError("risk_score must be a finite float in [0.0, 1.0]")
    if descriptor.session_id is not None and (
        not isinstance(descriptor.session_id, str) or not descriptor.session_id.strip()
    ):
        raise ValueError("session_id must be None or a non-empty string")

    if descriptor.safety_pass:
        if descriptor.status_code is not StatusCode.OK:
            raise ValueError("safety_pass=True requires status_code=StatusCode.OK")
        if descriptor.sanitized_input is None:
            raise ValueError("safety_pass=True requires sanitized_input to be populated")
        if not isinstance(descriptor.sanitized_history, tuple) or any(
            not isinstance(turn, Turn) for turn in descriptor.sanitized_history
        ):
            raise ValueError("safety_pass=True requires sanitized_history to be a tuple of Turn")
        if descriptor.target_route is not None:
            raise ValueError("safety_pass=True requires target_route=None")
        if descriptor.user_message is not None:
            raise ValueError("safety_pass=True requires user_message=None")
    else:
        if descriptor.status_code is StatusCode.OK:
            raise ValueError("safety_pass=False cannot have status_code=StatusCode.OK")
        if descriptor.sanitized_input is not None:
            raise ValueError("safety_pass=False requires sanitized_input=None")
        if descriptor.sanitized_history is not None:
            raise ValueError("safety_pass=False requires sanitized_history=None")
        if not descriptor.target_route:
            raise ValueError("safety_pass=False requires a non-empty target_route")
        if not descriptor.user_message:
            raise ValueError("safety_pass=False requires a non-empty user_message")
