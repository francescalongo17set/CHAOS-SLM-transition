"""Tests for safety/config.py: stdlib YAML fallback parser and fail-fast validations."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from safety.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    SafetyConfig,
    load_config,
    load_raw_yaml,
    parse_yaml_stdlib,
)


def _base_config_dict() -> dict:
    raw_text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    return load_raw_yaml(raw_text, use_stdlib_only=True)


def test_stdlib_yaml_parses_default_config_and_matches_pyyaml_if_installed():
    raw_text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    stdlib_parsed = parse_yaml_stdlib(raw_text)
    cfg = SafetyConfig.from_dict(stdlib_parsed)

    assert cfg.limits.max_raw_bytes == 16384
    assert cfg.limits.max_question_tokens == 1024
    assert cfg.routes.static_response_route == "static_response"
    assert not hasattr(cfg, "kb_allowlist")
    assert "broker_question" in cfg.guards.delimiter_tags
    assert "<|im_start|>" in cfg.guards.qwen_special_tokens
    assert cfg.session.persistence_enabled is True
    assert cfg.session.require_broker_id is False
    assert cfg.session.require_session_id is False
    assert cfg.session.max_sessions == 10000
    assert not hasattr(cfg.session, "max_assistant_turn_chars")
    assert cfg.scorer.provider == "stub"
    assert cfg.scorer.allow_stub is True
    assert cfg.scorer.model_path == "Horizon-Labs/prompt-injection-guard-small"
    assert cfg.scorer.revision is None
    assert cfg.scorer.trust_remote_code is False
    assert cfg.scorer.local_files_only is False
    assert cfg.scorer.device == "auto"
    assert cfg.scorer.dtype == "auto"
    assert cfg.scorer.batch_size == 16
    assert cfg.scorer.window_tokens == 512
    assert cfg.scorer.stride_tokens == 256
    assert cfg.scorer.composite_mode == "triple"
    assert cfg.scorer.tau == 0.80
    assert cfg.scorer.tau_low == 0.55
    assert "INJECTION" in cfg.scorer.malicious_labels
    assert cfg.runtime.max_workers == 1
    assert cfg.runtime.timeout_ms == 300

    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        yaml = None

    if yaml is not None:
        assert stdlib_parsed == yaml.safe_load(raw_text)


def test_missing_config_file_fails_fast(tmp_path: Path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "does_not_exist.yaml")


@pytest.mark.parametrize(
    "bad_yaml",
    [
        "",
        "   # only comment\n",
        "\tlimits:\n  max_raw_bytes: 10\n",
        "limits:\n  max_raw_bytes: 'unclosed\n",
        "limits:\n  a: 1\n  a: 2\n",
        "- item1\n- item2\n",
        "invalid_line_without_colon\n",
    ],
)
def test_malformed_yaml_fails_fast(bad_yaml: str):
    with pytest.raises(ConfigError):
        parse_yaml_stdlib(bad_yaml)


def test_empty_qwen_special_tokens_fails_fast():
    data = copy.deepcopy(_base_config_dict())
    data["guards"]["qwen_special_tokens"] = []
    with pytest.raises(ConfigError, match="qwen_special_tokens"):
        SafetyConfig.from_dict(data)


def test_empty_delimiter_tags_fails_fast():
    data = copy.deepcopy(_base_config_dict())
    data["guards"]["delimiter_tags"] = []
    with pytest.raises(ConfigError, match="delimiter_tags"):
        SafetyConfig.from_dict(data)


def test_dead_provider_and_label_map_false_fail_fast():
    data = copy.deepcopy(_base_config_dict())
    data["scorer"]["provider"] = "qwen3_guard_stream"
    with pytest.raises(ConfigError, match="provider"):
        SafetyConfig.from_dict(data)

    data2 = copy.deepcopy(_base_config_dict())
    data2["scorer"]["label_map_from_config"] = False
    with pytest.raises(ConfigError, match="label_map_from_config"):
        SafetyConfig.from_dict(data2)


@pytest.mark.parametrize(
    ("tau_low", "tau"),
    [
        (0.80, 0.80),
        (0.85, 0.80),
        (-0.1, 0.80),
        (0.40, 1.20),
    ],
)
def test_invalid_thresholds_fail_fast(tau_low: float, tau: float):
    data = copy.deepcopy(_base_config_dict())
    data["scorer"]["tau_low"] = tau_low
    data["scorer"]["tau"] = tau
    with pytest.raises(ConfigError, match="tau"):
        SafetyConfig.from_dict(data)


def test_trust_remote_code_without_revision_fails_fast():
    data = copy.deepcopy(_base_config_dict())
    data["scorer"]["trust_remote_code"] = True
    data["scorer"]["revision"] = None
    with pytest.raises(ConfigError, match="revision"):
        SafetyConfig.from_dict(data)

    data["scorer"]["revision"] = "abc123def456"
    cfg = SafetyConfig.from_dict(data)
    assert cfg.scorer.trust_remote_code is True
    assert cfg.scorer.revision == "abc123def456"


def test_invalid_limits_and_modes_fail_fast():
    data = copy.deepcopy(_base_config_dict())
    data["limits"]["max_raw_bytes"] = 0
    with pytest.raises(ConfigError):
        SafetyConfig.from_dict(data)

    data2 = copy.deepcopy(_base_config_dict())
    data2["scorer"]["composite_mode"] = "quadruple"
    with pytest.raises(ConfigError):
        SafetyConfig.from_dict(data2)

    data3 = copy.deepcopy(_base_config_dict())
    data3["scorer"]["stride_tokens"] = 513
    with pytest.raises(ConfigError):
        SafetyConfig.from_dict(data3)

    data4 = copy.deepcopy(_base_config_dict())
    data4["limits"]["max_raw_bytes"] = True  # bool must not be accepted as int
    with pytest.raises(ConfigError):
        SafetyConfig.from_dict(data4)

    for bad_key, bad_val in (
        ("device", "tpu"),
        ("dtype", "int4"),
        ("batch_size", 0),
        ("malicious_labels", []),
    ):
        bad_data = copy.deepcopy(_base_config_dict())
        bad_data["scorer"][bad_key] = bad_val
        with pytest.raises(ConfigError):
            SafetyConfig.from_dict(bad_data)


def test_kb_allowlist_removed_from_default_yaml():
    raw = _base_config_dict()
    assert "kb_allowlist" not in raw


def test_regression_yaml_double_quoted_utf8_preserved_without_mojibake():
    yaml_text = (
        'section:\n'
        '  italian: "Franchigia è 500 €, dose 50 µg, 120 m²"\n'
        '  escaped: "Linea 1\\n\\"citazione\\" \\\\ \\u00e8"\n'
    )
    parsed = parse_yaml_stdlib(yaml_text)
    assert parsed["section"]["italian"] == "Franchigia è 500 €, dose 50 µg, 120 m²"
    assert "Ã¨" not in parsed["section"]["italian"]
    assert parsed["section"]["escaped"] == 'Linea 1\n"citazione" \\ è'


def test_regression_scorer_config_post_init_validates_invariants():
    from dataclasses import replace

    cfg = load_config(use_stdlib_only=True)
    with pytest.raises(ConfigError, match="stride_tokens"):
        replace(cfg.scorer, stride_tokens=999)
    with pytest.raises(ConfigError, match="batch_size"):
        replace(cfg.scorer, batch_size=0)
    with pytest.raises(ConfigError, match="device"):
        replace(cfg.scorer, device="tpu")
    with pytest.raises(ConfigError, match="dtype"):
        replace(cfg.scorer, dtype="int8")
    with pytest.raises(ConfigError, match="Thresholds"):
        replace(cfg.scorer, tau_low=0.9, tau=0.8)
    with pytest.raises(ConfigError, match="allow_stub"):
        replace(cfg.scorer, provider="stub", allow_stub=False)
    with pytest.raises(ConfigError, match="label_map_from_config"):
        replace(cfg.scorer, label_map_from_config=False)
    with pytest.raises(ConfigError, match="provider"):
        replace(cfg.scorer, provider="qwen3_guard_stream")
    with pytest.raises(ConfigError, match="max_sessions"):
        replace(cfg.session, max_sessions=0)
    with pytest.raises(ConfigError, match="max_raw_bytes"):
        replace(cfg.limits, max_raw_bytes=0)
    with pytest.raises(ConfigError, match="qwen_special_tokens"):
        replace(cfg.guards, qwen_special_tokens=())
    with pytest.raises(ConfigError, match="delimiter_tags"):
        replace(cfg.guards, delimiter_tags=())
    with pytest.raises(ConfigError, match="timeout_ms"):
        replace(cfg.runtime, timeout_ms=0)
    with pytest.raises(ConfigError, match="static_response_route"):
        replace(cfg.routes, static_response_route="  ")


def test_safety_config_path_env_override_and_blank_fallback(tmp_path, monkeypatch):
    from safety.config import DEFAULT_CONFIG_PATH

    custom_text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8").replace(
        "max_raw_bytes: 16384",
        "max_raw_bytes: 8192",
    )
    custom_file = tmp_path / "custom_safety.yaml"
    custom_file.write_text(custom_text, encoding="utf-8")

    monkeypatch.setenv("SAFETY_CONFIG_PATH", str(custom_file))
    cfg = load_config(use_stdlib_only=True)
    assert cfg.limits.max_raw_bytes == 8192

    # Blank / whitespace env var falls back cleanly to DEFAULT_CONFIG_PATH
    monkeypatch.setenv("SAFETY_CONFIG_PATH", "   ")
    cfg_default = load_config(use_stdlib_only=True)
    assert cfg_default.limits.max_raw_bytes == 16384

    # Non-existent env path fails fast with ConfigError
    monkeypatch.setenv("SAFETY_CONFIG_PATH", str(tmp_path / "missing.yaml"))
    with pytest.raises(ConfigError, match="not found"):
        load_config(use_stdlib_only=True)


def test_env_switches_override_scorer_and_timeout(monkeypatch):
    monkeypatch.setenv("SAFETY_SCORER", "horizon_small")
    monkeypatch.setenv("SAFETY_DEVICE", "cpu")
    monkeypatch.setenv("SAFETY_TIMEOUT_MS", "2000")
    cfg = load_config()
    assert (cfg.scorer.provider, cfg.scorer.device, cfg.runtime.timeout_ms) == ("horizon_small", "cpu", 2000)
    assert cfg.scorer.tau == 0.80  # everything else stays as committed


def test_unset_or_blank_env_switches_keep_the_committed_values(monkeypatch):
    monkeypatch.setenv("SAFETY_SCORER", "  ")
    monkeypatch.delenv("SAFETY_TIMEOUT_MS", raising=False)
    cfg = load_config()
    assert (cfg.scorer.provider, cfg.runtime.timeout_ms) == ("stub", 300)


@pytest.mark.parametrize("var,value", [("SAFETY_SCORER", "nope"), ("SAFETY_DEVICE", "tpu"), ("SAFETY_TIMEOUT_MS", "fast"), ("SAFETY_TIMEOUT_MS", "0")])
def test_invalid_env_switches_fail_fast(monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    with pytest.raises(ConfigError):
        load_config()
