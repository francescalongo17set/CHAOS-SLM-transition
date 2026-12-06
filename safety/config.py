"""Typed fail-fast configuration loader for Safety Check (stdlib-compatible YAML parser)."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Any, Mapping, Optional, Sequence

try:
    import yaml as _pyyaml  # type: ignore[import-not-found]
except ImportError:
    _pyyaml = None


DEFAULT_CONFIG_PATH = Path(__file__).resolve().with_name("config.yaml")
_HEX_REVISION_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
VALID_COMPOSITE_MODES = frozenset({"none", "single", "triple"})
VALID_SCORER_PROVIDERS = frozenset({"stub", "prompt_guard_2", "horizon_small"})
VALID_SCORER_DEVICES = frozenset({"auto", "cpu", "cuda"})
VALID_SCORER_DTYPES = frozenset({"auto", "float32", "float16", "bfloat16"})
DEFAULT_MALICIOUS_LABELS: tuple[str, ...] = (
    "MALICIOUS",
    "INJECTION",
    "JAILBREAK",
    "LABEL_1",
    "UNSAFE",
)


class ConfigError(ValueError):
    """Raised on missing, malformed, or invalid Safety Check configuration."""


def _strip_yaml_comment(line: str) -> str:
    """Remove trailing YAML comments outside single or double quotes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch == "#" and (idx == 0 or line[idx - 1].isspace()):
            return line[:idx]
    if in_single or in_double:
        raise ConfigError(f"Unclosed quote in YAML line: {line!r}")
    return line


_YAML_SIMPLE_ESCAPES: dict[str, str] = {
    "\\": "\\",
    '"': '"',
    "/": "/",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "0": "\x00",
    "b": "\b",
    "f": "\f",
}


def _unescape_yaml_double_quoted(inner: str) -> str:
    """Decode YAML double-quoted escape sequences directly on str (preserves UTF-8 chars)."""
    out: list[str] = []
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            raise ConfigError(f"Trailing backslash in double-quoted YAML scalar: {inner!r}")
        esc = inner[i + 1]
        if esc in _YAML_SIMPLE_ESCAPES:
            out.append(_YAML_SIMPLE_ESCAPES[esc])
            i += 2
        elif esc in ("x", "u", "U"):
            width = {"x": 2, "u": 4, "U": 8}[esc]
            hex_digits = inner[i + 2 : i + 2 + width]
            if len(hex_digits) != width:
                raise ConfigError(f"Incomplete \\{esc} escape in YAML scalar: {inner!r}")
            try:
                cp = int(hex_digits, 16)
            except ValueError as exc:
                raise ConfigError(f"Invalid \\{esc} hex escape in YAML scalar: {inner!r}") from exc
            if cp > 0x10FFFF or (0xD800 <= cp <= 0xDFFF):
                raise ConfigError(f"Invalid Unicode code point in YAML scalar: {inner!r}")
            out.append(chr(cp))
            i += 2 + width
        else:
            raise ConfigError(f"Unsupported escape sequence \\{esc} in YAML scalar: {inner!r}")
    return "".join(out)


def _parse_yaml_scalar(raw: str) -> Any:
    """Parse a YAML scalar value (string, bool, null, int, float, or empty list [])."""
    val = raw.strip()
    if val == "":
        return ""
    if val == "[]":
        return []
    if val == "{}":
        return {}
    if val.startswith('"') or val.startswith("'"):
        quote = val[0]
        if len(val) < 2 or not val.endswith(quote):
            raise ConfigError(f"Malformed quoted scalar: {val!r}")
        inner = val[1:-1]
        if quote == '"':
            return _unescape_yaml_double_quoted(inner)
        return inner.replace("''", "'")
    lower = val.lower()
    if lower in ("null", "~"):
        return None
    if lower == "true":
        return True
    if lower == "false":
        return False
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    if val.startswith("[") or val.startswith("{"):
        raise ConfigError(f"Unsupported inline YAML collection syntax: {val!r}")
    return val


def parse_yaml_stdlib(text: str) -> dict[str, Any]:
    """Strict zero-dependency parser for the YAML subset used by safety/config.yaml."""
    if not isinstance(text, str):
        raise ConfigError("YAML content must be a string")

    tokens: list[tuple[int, int, str]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]:
            raise ConfigError(f"Tabs are not allowed in YAML indentation (line {line_no})")
        cleaned = _strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((line_no, indent, cleaned[indent:]))

    if not tokens:
        raise ConfigError("Empty YAML configuration")

    def parse_block(index: int, expected_indent: int) -> tuple[Any, int]:
        line_no, indent, content = tokens[index]
        if indent != expected_indent:
            raise ConfigError(f"Unexpected indentation at line {line_no}")

        if content.startswith("- ") or content == "-":
            items: list[Any] = []
            while index < len(tokens):
                cur_line, cur_indent, cur_content = tokens[index]
                if cur_indent < expected_indent:
                    break
                if cur_indent > expected_indent:
                    raise ConfigError(f"Unexpected list indentation at line {cur_line}")
                if not (cur_content.startswith("- ") or cur_content == "-"):
                    break
                item_str = cur_content[1:].strip()
                if not item_str:
                    raise ConfigError(f"Empty list item not supported at line {cur_line}")
                items.append(_parse_yaml_scalar(item_str))
                index += 1
            return items, index

        mapping: dict[str, Any] = {}
        while index < len(tokens):
            cur_line, cur_indent, cur_content = tokens[index]
            if cur_indent < expected_indent:
                break
            if cur_indent > expected_indent:
                raise ConfigError(f"Unexpected mapping indentation at line {cur_line}")
            if cur_content.startswith("- "):
                raise ConfigError(f"Unexpected list item inside mapping at line {cur_line}")
            if ":" not in cur_content:
                raise ConfigError(f"Expected 'key: value' at line {cur_line}: {cur_content!r}")
            key_part, val_part = cur_content.split(":", 1)
            key = key_part.strip()
            if not key:
                raise ConfigError(f"Empty key at line {cur_line}")
            if key in mapping:
                raise ConfigError(f"Duplicate YAML key {key!r} at line {cur_line}")
            val_str = val_part.strip()
            index += 1
            if val_str == "":
                if index >= len(tokens) or tokens[index][1] <= expected_indent:
                    mapping[key] = None
                else:
                    child_indent = tokens[index][1]
                    child_val, index = parse_block(index, child_indent)
                    mapping[key] = child_val
            else:
                mapping[key] = _parse_yaml_scalar(val_str)
        return mapping, index

    root, next_index = parse_block(0, tokens[0][1])
    if next_index != len(tokens):
        raise ConfigError(f"Trailing unparsed YAML content at line {tokens[next_index][0]}")
    if not isinstance(root, dict):
        raise ConfigError("YAML root must be a mapping")
    return root


def load_raw_yaml(text: str, *, use_stdlib_only: bool = False) -> dict[str, Any]:
    """Load YAML text with strict duplicate-key & YAML-1.2 scalar parity across environments."""
    stdlib_parsed = parse_yaml_stdlib(text)
    if _pyyaml is not None and not use_stdlib_only:
        class _UniqueKeySafeLoader(_pyyaml.SafeLoader):
            pass

        def _construct_mapping(loader: Any, node: Any, deep: bool = False) -> dict[Any, Any]:
            mapping: dict[Any, Any] = {}
            for key_node, value_node in node.value:
                key = loader.construct_object(key_node, deep=deep)
                if key in mapping:
                    raise ConfigError(f"Duplicate YAML key {key!r}")
                mapping[key] = loader.construct_object(value_node, deep=deep)
            return mapping

        _UniqueKeySafeLoader.add_constructor(
            _pyyaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
            _construct_mapping,
        )
        try:
            parsed = _pyyaml.load(text, Loader=_UniqueKeySafeLoader)
        except ConfigError:
            raise
        except Exception as exc:
            raise ConfigError(f"Invalid YAML syntax: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ConfigError("YAML root must be a mapping")
        return parsed
    return stdlib_parsed


def _require_section(data: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    val = data.get(key)
    if not isinstance(val, Mapping):
        raise ConfigError(f"Missing or invalid config section: {key!r}")
    return val


def _require_int(sec: Mapping[str, Any], key: str, *, min_value: int = 1) -> int:
    val = sec.get(key)
    if isinstance(val, bool) or not isinstance(val, int):
        raise ConfigError(f"Config key {key!r} must be an int")
    if val < min_value:
        raise ConfigError(f"Config key {key!r} must be >= {min_value}")
    return val


def _require_float(
    sec: Mapping[str, Any],
    key: str,
    *,
    min_value: float = 0.0,
    max_value: float = 1.0,
    strict_min: bool = False,
) -> float:
    val = sec.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ConfigError(f"Config key {key!r} must be a number")
    fval = float(val)
    if strict_min:
        if not (min_value < fval <= max_value):
            raise ConfigError(f"Config key {key!r} must be in ({min_value}, {max_value}]")
    else:
        if not (min_value <= fval <= max_value):
            raise ConfigError(f"Config key {key!r} must be in [{min_value}, {max_value}]")
    return fval


def _require_bool(sec: Mapping[str, Any], key: str) -> bool:
    val = sec.get(key)
    if not isinstance(val, bool):
        raise ConfigError(f"Config key {key!r} must be a bool")
    return val


def _require_str(sec: Mapping[str, Any], key: str, *, allow_empty: bool = False) -> str:
    val = sec.get(key)
    if not isinstance(val, str):
        raise ConfigError(f"Config key {key!r} must be a string")
    if not allow_empty and not val.strip():
        raise ConfigError(f"Config key {key!r} must be non-empty")
    return val


def _require_str_tuple(sec: Mapping[str, Any], key: str, *, non_empty: bool = True) -> tuple[str, ...]:
    val = sec.get(key)
    if not isinstance(val, Sequence) or isinstance(val, (str, bytes)):
        raise ConfigError(f"Config key {key!r} must be a list of strings")
    items: list[str] = []
    for item in val:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"Config key {key!r} entries must be non-empty strings")
        items.append(item)
    if non_empty and not items:
        raise ConfigError(f"Config key {key!r} cannot be empty")
    return tuple(items)


def _check_positive_int(val: Any, name: str, *, min_value: int = 1) -> None:
    if isinstance(val, bool) or not isinstance(val, int) or val < min_value:
        raise ConfigError(f"{name} must be an int >= {min_value}")


@dataclass(frozen=True)
class LimitsConfig:
    max_raw_bytes: int
    max_question_tokens: int
    max_history_turns: int
    max_history_bytes: int
    qwen_tokenizer_name: str

    def __post_init__(self) -> None:
        _check_positive_int(self.max_raw_bytes, "limits.max_raw_bytes", min_value=1)
        _check_positive_int(self.max_question_tokens, "limits.max_question_tokens", min_value=1)
        _check_positive_int(self.max_history_turns, "limits.max_history_turns", min_value=1)
        _check_positive_int(self.max_history_bytes, "limits.max_history_bytes", min_value=1)
        if not isinstance(self.qwen_tokenizer_name, str) or not self.qwen_tokenizer_name.strip():
            raise ConfigError("limits.qwen_tokenizer_name must be a non-empty string")


@dataclass(frozen=True)
class RoutesConfig:
    static_response_route: str

    def __post_init__(self) -> None:
        if not isinstance(self.static_response_route, str) or not self.static_response_route.strip():
            raise ConfigError("routes.static_response_route must be a non-empty string")


@dataclass(frozen=True)
class GuardsConfig:
    delimiter_tags: tuple[str, ...]
    qwen_special_tokens: tuple[str, ...]
    b64_min_len: int
    hex_min_len: int
    max_decode_candidates: int
    max_decode_depth: int
    printable_ratio: float
    weak_anomaly_threshold: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.delimiter_tags, tuple)
            or not self.delimiter_tags
            or any(not isinstance(t, str) or not t.strip() for t in self.delimiter_tags)
        ):
            raise ConfigError("guards.delimiter_tags must be a non-empty tuple of non-empty strings")
        if (
            not isinstance(self.qwen_special_tokens, tuple)
            or not self.qwen_special_tokens
            or any(not isinstance(t, str) or not t.strip() for t in self.qwen_special_tokens)
        ):
            raise ConfigError("guards.qwen_special_tokens must be a non-empty tuple of non-empty strings")
        _check_positive_int(self.b64_min_len, "guards.b64_min_len", min_value=4)
        _check_positive_int(self.hex_min_len, "guards.hex_min_len", min_value=2)
        _check_positive_int(self.max_decode_candidates, "guards.max_decode_candidates", min_value=1)
        _check_positive_int(self.max_decode_depth, "guards.max_decode_depth", min_value=1)
        if (
            isinstance(self.printable_ratio, bool)
            or not isinstance(self.printable_ratio, (int, float))
            or not (0.0 < float(self.printable_ratio) <= 1.0)
        ):
            raise ConfigError("guards.printable_ratio must be in (0.0, 1.0]")
        _check_positive_int(self.weak_anomaly_threshold, "guards.weak_anomaly_threshold", min_value=0)


@dataclass(frozen=True)
class SessionConfig:
    ttl_seconds: int
    persistence_enabled: bool
    persistence_count: int
    persistence_window: int
    security_rate_limit_count: int
    security_rate_limit_window_s: int
    payload_rate_limit_count: int
    payload_rate_limit_window_s: int
    require_broker_id: bool = False
    require_session_id: bool = False
    max_sessions: int = 10000

    def __post_init__(self) -> None:
        _check_positive_int(self.ttl_seconds, "session.ttl_seconds", min_value=1)
        if not isinstance(self.persistence_enabled, bool):
            raise ConfigError("session.persistence_enabled must be a bool")
        _check_positive_int(self.persistence_count, "session.persistence_count", min_value=1)
        _check_positive_int(self.persistence_window, "session.persistence_window", min_value=1)
        if self.persistence_count > self.persistence_window:
            raise ConfigError("session.persistence_count cannot exceed session.persistence_window")
        _check_positive_int(self.security_rate_limit_count, "session.security_rate_limit_count", min_value=1)
        _check_positive_int(self.security_rate_limit_window_s, "session.security_rate_limit_window_s", min_value=1)
        _check_positive_int(self.payload_rate_limit_count, "session.payload_rate_limit_count", min_value=1)
        _check_positive_int(self.payload_rate_limit_window_s, "session.payload_rate_limit_window_s", min_value=1)
        if not isinstance(self.require_broker_id, bool):
            raise ConfigError("session.require_broker_id must be a bool")
        if not isinstance(self.require_session_id, bool):
            raise ConfigError("session.require_session_id must be a bool")
        _check_positive_int(self.max_sessions, "session.max_sessions", min_value=1)


@dataclass(frozen=True)
class ScorerConfig:
    provider: str
    model_path: str
    revision: Optional[str]
    trust_remote_code: bool
    label_map_from_config: bool
    window_tokens: int
    stride_tokens: int
    max_scorer_windows: int
    composite_mode: str
    tau: float
    tau_low: float
    device: str = "auto"
    dtype: str = "auto"
    batch_size: int = 16
    local_files_only: bool = False
    malicious_labels: tuple[str, ...] = DEFAULT_MALICIOUS_LABELS
    allow_stub: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.provider, str) or self.provider not in VALID_SCORER_PROVIDERS:
            raise ConfigError(f"Unsupported scorer.provider: {self.provider!r}")
        if not isinstance(self.allow_stub, bool):
            raise ConfigError("scorer.allow_stub must be a bool")
        if self.provider == "stub" and not self.allow_stub:
            raise ConfigError(
                "scorer.provider='stub' is disallowed when scorer.allow_stub=false; "
                "configure 'horizon_small' or 'prompt_guard_2'"
            )
        if not isinstance(self.model_path, str) or not self.model_path.strip():
            raise ConfigError("scorer.model_path must be a non-empty string")
        if self.revision is not None and (
            not isinstance(self.revision, str)
            or not _HEX_REVISION_RE.match(self.revision.strip())
        ):
            raise ConfigError(
                "scorer.revision must be null or a valid hexadecimal commit SHA (7-40 hex chars)"
            )
        if not isinstance(self.trust_remote_code, bool):
            raise ConfigError("scorer.trust_remote_code must be a bool")
        if self.trust_remote_code and not self.revision:
            raise ConfigError("scorer.trust_remote_code=true requires a pinned scorer.revision commit SHA")
        if not isinstance(self.label_map_from_config, bool):
            raise ConfigError("scorer.label_map_from_config must be a bool")
        if not self.label_map_from_config:
            raise ConfigError(
                "scorer.label_map_from_config=false is disallowed; dynamic id2label resolution is mandatory"
            )
        if isinstance(self.window_tokens, bool) or not isinstance(self.window_tokens, int) or self.window_tokens < 2:
            raise ConfigError("scorer.window_tokens must be an int >= 2")
        if isinstance(self.stride_tokens, bool) or not isinstance(self.stride_tokens, int) or self.stride_tokens < 1:
            raise ConfigError("scorer.stride_tokens must be an int >= 1")
        if self.stride_tokens > self.window_tokens:
            raise ConfigError("scorer.stride_tokens cannot exceed scorer.window_tokens")
        if (
            isinstance(self.max_scorer_windows, bool)
            or not isinstance(self.max_scorer_windows, int)
            or self.max_scorer_windows < 1
        ):
            raise ConfigError("scorer.max_scorer_windows must be an int >= 1")
        if self.composite_mode not in VALID_COMPOSITE_MODES:
            raise ConfigError(f"Invalid scorer.composite_mode: {self.composite_mode!r}")
        if (
            isinstance(self.tau, bool)
            or isinstance(self.tau_low, bool)
            or not isinstance(self.tau, (int, float))
            or not isinstance(self.tau_low, (int, float))
            or not (0.0 <= float(self.tau_low) < float(self.tau) <= 1.0)
        ):
            raise ConfigError("Thresholds must satisfy 0.0 <= tau_low < tau <= 1.0")
        if self.device not in VALID_SCORER_DEVICES:
            raise ConfigError(f"Invalid scorer.device: {self.device!r}")
        if self.dtype not in VALID_SCORER_DTYPES:
            raise ConfigError(f"Invalid scorer.dtype: {self.dtype!r}")
        if isinstance(self.batch_size, bool) or not isinstance(self.batch_size, int) or self.batch_size < 1:
            raise ConfigError("scorer.batch_size must be an int >= 1")
        if not isinstance(self.local_files_only, bool):
            raise ConfigError("scorer.local_files_only must be a bool")
        if (
            not isinstance(self.malicious_labels, tuple)
            or not self.malicious_labels
            or any(not isinstance(lbl, str) or not lbl.strip() for lbl in self.malicious_labels)
        ):
            raise ConfigError("scorer.malicious_labels must be a non-empty tuple of non-empty strings")


@dataclass(frozen=True)
class RuntimeConfig:
    max_workers: int
    max_pending_tasks: int
    timeout_ms: int
    circuit_breaker_failures: int
    circuit_breaker_reset_s: int

    def __post_init__(self) -> None:
        _check_positive_int(self.max_workers, "runtime.max_workers", min_value=1)
        _check_positive_int(self.max_pending_tasks, "runtime.max_pending_tasks", min_value=0)
        _check_positive_int(self.timeout_ms, "runtime.timeout_ms", min_value=1)
        _check_positive_int(self.circuit_breaker_failures, "runtime.circuit_breaker_failures", min_value=1)
        _check_positive_int(self.circuit_breaker_reset_s, "runtime.circuit_breaker_reset_s", min_value=1)


@dataclass(frozen=True)
class SafetyConfig:
    limits: LimitsConfig
    routes: RoutesConfig
    guards: GuardsConfig
    session: SessionConfig
    scorer: ScorerConfig
    runtime: RuntimeConfig

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SafetyConfig:
        if not isinstance(data, Mapping):
            raise ConfigError("Configuration root must be a mapping")

        lim = _require_section(data, "limits")
        limits = LimitsConfig(
            max_raw_bytes=_require_int(lim, "max_raw_bytes", min_value=1),
            max_question_tokens=_require_int(lim, "max_question_tokens", min_value=1),
            max_history_turns=_require_int(lim, "max_history_turns", min_value=1),
            max_history_bytes=_require_int(lim, "max_history_bytes", min_value=1),
            qwen_tokenizer_name=_require_str(lim, "qwen_tokenizer_name"),
        )

        rt = _require_section(data, "routes")
        routes = RoutesConfig(
            static_response_route=_require_str(rt, "static_response_route"),
        )

        grd = _require_section(data, "guards")
        guards = GuardsConfig(
            delimiter_tags=_require_str_tuple(grd, "delimiter_tags", non_empty=True),
            qwen_special_tokens=_require_str_tuple(grd, "qwen_special_tokens", non_empty=True),
            b64_min_len=_require_int(grd, "b64_min_len", min_value=4),
            hex_min_len=_require_int(grd, "hex_min_len", min_value=2),
            max_decode_candidates=_require_int(grd, "max_decode_candidates", min_value=1),
            max_decode_depth=_require_int(grd, "max_decode_depth", min_value=1),
            printable_ratio=_require_float(grd, "printable_ratio", min_value=0.0, max_value=1.0, strict_min=True),
            weak_anomaly_threshold=_require_int(grd, "weak_anomaly_threshold", min_value=0),
        )

        ses = _require_section(data, "session")
        persistence_count = _require_int(ses, "persistence_count", min_value=1)
        persistence_window = _require_int(ses, "persistence_window", min_value=1)
        if persistence_count > persistence_window:
            raise ConfigError("session.persistence_count cannot exceed session.persistence_window")
        require_broker_id = (
            _require_bool(ses, "require_broker_id") if "require_broker_id" in ses else False
        )
        require_session_id = (
            _require_bool(ses, "require_session_id") if "require_session_id" in ses else False
        )
        max_sessions = (
            _require_int(ses, "max_sessions", min_value=1) if "max_sessions" in ses else 10000
        )
        session = SessionConfig(
            ttl_seconds=_require_int(ses, "ttl_seconds", min_value=1),
            persistence_enabled=_require_bool(ses, "persistence_enabled"),
            persistence_count=persistence_count,
            persistence_window=persistence_window,
            security_rate_limit_count=_require_int(ses, "security_rate_limit_count", min_value=1),
            security_rate_limit_window_s=_require_int(ses, "security_rate_limit_window_s", min_value=1),
            payload_rate_limit_count=_require_int(ses, "payload_rate_limit_count", min_value=1),
            payload_rate_limit_window_s=_require_int(ses, "payload_rate_limit_window_s", min_value=1),
            require_broker_id=require_broker_id,
            require_session_id=require_session_id,
            max_sessions=max_sessions,
        )

        sc = _require_section(data, "scorer")
        provider = _require_str(sc, "provider")
        if provider not in VALID_SCORER_PROVIDERS:
            raise ConfigError(f"Unsupported scorer.provider: {provider!r}")
        allow_stub = _require_bool(sc, "allow_stub") if "allow_stub" in sc else True
        revision = sc.get("revision")
        if revision is not None and (
            not isinstance(revision, str) or not _HEX_REVISION_RE.match(revision.strip())
        ):
            raise ConfigError(
                "scorer.revision must be null or a valid hexadecimal commit SHA (7-40 hex chars)"
            )
        if isinstance(revision, str):
            revision = revision.strip()
        trust_remote_code = _require_bool(sc, "trust_remote_code")
        if trust_remote_code and not revision:
            raise ConfigError("scorer.trust_remote_code=true requires a pinned scorer.revision commit SHA")
        window_tokens = _require_int(sc, "window_tokens", min_value=2)
        stride_tokens = _require_int(sc, "stride_tokens", min_value=1)
        if stride_tokens > window_tokens:
            raise ConfigError("scorer.stride_tokens cannot exceed scorer.window_tokens")
        composite_mode = _require_str(sc, "composite_mode")
        if composite_mode not in VALID_COMPOSITE_MODES:
            raise ConfigError(f"Invalid scorer.composite_mode: {composite_mode!r}")
        tau = _require_float(sc, "tau", min_value=0.0, max_value=1.0)
        tau_low = _require_float(sc, "tau_low", min_value=0.0, max_value=1.0)
        if not (0.0 <= tau_low < tau <= 1.0):
            raise ConfigError("Thresholds must satisfy 0.0 <= tau_low < tau <= 1.0")
        device = _require_str(sc, "device") if "device" in sc else "auto"
        if device not in VALID_SCORER_DEVICES:
            raise ConfigError(f"Invalid scorer.device: {device!r}")
        dtype = _require_str(sc, "dtype") if "dtype" in sc else "auto"
        if dtype not in VALID_SCORER_DTYPES:
            raise ConfigError(f"Invalid scorer.dtype: {dtype!r}")
        batch_size = _require_int(sc, "batch_size", min_value=1) if "batch_size" in sc else 16
        local_files_only = (
            _require_bool(sc, "local_files_only") if "local_files_only" in sc else False
        )
        malicious_labels = (
            _require_str_tuple(sc, "malicious_labels", non_empty=True)
            if "malicious_labels" in sc
            else DEFAULT_MALICIOUS_LABELS
        )
        scorer = ScorerConfig(
            provider=provider,
            model_path=_require_str(sc, "model_path"),
            revision=revision,
            trust_remote_code=trust_remote_code,
            label_map_from_config=_require_bool(sc, "label_map_from_config"),
            window_tokens=window_tokens,
            stride_tokens=stride_tokens,
            max_scorer_windows=_require_int(sc, "max_scorer_windows", min_value=1),
            composite_mode=composite_mode,
            tau=tau,
            tau_low=tau_low,
            device=device,
            dtype=dtype,
            batch_size=batch_size,
            local_files_only=local_files_only,
            malicious_labels=malicious_labels,
            allow_stub=allow_stub,
        )

        run = _require_section(data, "runtime")
        runtime = RuntimeConfig(
            max_workers=_require_int(run, "max_workers", min_value=1),
            max_pending_tasks=_require_int(run, "max_pending_tasks", min_value=0),
            timeout_ms=_require_int(run, "timeout_ms", min_value=1),
            circuit_breaker_failures=_require_int(run, "circuit_breaker_failures", min_value=1),
            circuit_breaker_reset_s=_require_int(run, "circuit_breaker_reset_s", min_value=1),
        )

        return cls(
            limits=limits,
            routes=routes,
            guards=guards,
            session=session,
            scorer=scorer,
            runtime=runtime,
        )


def load_config(path: Optional[Path] = None, *, use_stdlib_only: bool = False) -> SafetyConfig:
    """Load and fail-fast validate SafetyConfig from YAML (supports SAFETY_CONFIG_PATH env override)."""
    if path is None:
        env_path = os.environ.get("SAFETY_CONFIG_PATH")
        cfg_path = Path(env_path.strip()) if env_path and env_path.strip() else DEFAULT_CONFIG_PATH
    else:
        cfg_path = Path(path)
    if not cfg_path.is_file():
        raise ConfigError(f"Configuration file not found: {cfg_path}")
    try:
        raw_text = cfg_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Unable to read configuration file {cfg_path}: {exc}") from exc
    data = load_raw_yaml(raw_text, use_stdlib_only=use_stdlib_only)
    return SafetyConfig.from_dict(_apply_env_overrides(data))


# Env switches used by `make dev SAFETY=...` (see docs/running-locally.md): (variable, section, key, parser)
_ENV_OVERRIDES = (
    ("SAFETY_SCORER", "scorer", "provider", str),
    ("SAFETY_DEVICE", "scorer", "device", str),
    ("SAFETY_TIMEOUT_MS", "runtime", "timeout_ms", int),
)


def _apply_env_overrides(data: Any) -> Any:
    """Return `data` with scorer.provider, scorer.device and runtime.timeout_ms replaced by SAFETY_SCORER, SAFETY_DEVICE
    and SAFETY_TIMEOUT_MS when set (non-empty). Validation of the new values stays in from_dict."""
    if not isinstance(data, Mapping):
        return data
    out = {key: dict(val) if isinstance(val, Mapping) else val for key, val in data.items()}
    for var, section, key, parse in _ENV_OVERRIDES:
        raw = os.environ.get(var, "").strip()
        if not raw:
            continue
        if not isinstance(out.get(section), dict):
            raise ConfigError(f"{var} is set but the configuration has no '{section}' section")
        try:
            out[section][key] = parse(raw)
        except ValueError as exc:
            raise ConfigError(f"{var}={raw!r} is not a valid {parse.__name__}") from exc
    return out
