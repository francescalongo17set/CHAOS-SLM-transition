"""Stage 0 limits, Stage 1 deterministic syntactic guards, and assistant output sanitizer."""
from __future__ import annotations

import base64
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

from safety.config import GuardsConfig, LimitsConfig
from safety.contract import SubCode, ThreatType
from safety.unicode_views import TextViews, build_views, clean_unicode, to_nfkc

TAG_REMOVED_MARKER = "[TAG_REMOVED]"
TOKEN_REMOVED_MARKER = "[TOKEN_REMOVED]"
MAX_DELIMITER_FIXPOINT_ITERS = 16

# Characters ignored during per-word mixed-script homoglyph checks (Spec §2.2 & §5.5).
# Includes both NFC (U+00B5 MICRO SIGN, U+2126 OHM SIGN) and NFKC (U+03BC mu, U+03A9 Omega) forms.
IGNORED_HOMOGLYPH_CHARS = frozenset({
    "€",
    "\u00b5",  # MICRO SIGN (µ)
    "\u03bc",  # GREEK SMALL LETTER MU (μ) - NFKC of µ
    "\u2126",  # OHM SIGN (Ω)
    "\u03a9",  # GREEK CAPITAL LETTER OMEGA (Ω) - NFKC of Ω
})

_WORD_SPLIT_RE = re.compile(r"[\s.,;:!?()\[\]{}'\"/\\+=*~`|<>@#$%^&\-–—]+")
_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")
# Linear-time O(N) fake-JSON key pattern searched only after the earliest '{' in text.
_FAKE_JSON_KEY_RE = re.compile(r"""(?:\\?["'])(?:risposta|fonte)(?:\\?["'])\s*:""", re.IGNORECASE)
_APPROX_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)

# Strict Base64 validators (no mixed standard/URL-safe alphabets; padding only at end).
_STRICT_B64_STD_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
_STRICT_B64_URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class TokenCounter(Protocol):
    """Pluggable fixed token counter (Qwen3.5-4B in prod; mockable/offline in Milestone 1)."""

    def count_tokens(self, text: str) -> int:
        ...


class ApproxTokenCounter:
    """Deterministic zero-dependency offline token counter for Milestone 1."""

    def count_tokens(self, text: str) -> int:
        if not text:
            return 0
        piece_count = len(_APPROX_TOKEN_RE.findall(text))
        byte_floor = math.ceil(len(text.encode("utf-8")) / 4)
        return max(piece_count, byte_floor)


def over_raw_bytes(text: str, max_raw_bytes: int) -> bool:
    """Return True if UTF-8 byte length exceeds max_raw_bytes."""
    return len(text.encode("utf-8")) > max_raw_bytes


def over_history_limits(
    history: Sequence[Any],
    limits: LimitsConfig,
    *,
    incoming_turns: int = 0,
    incoming_bytes: int = 0,
) -> bool:
    """Return True if history (including optional incoming turn) exceeds turn or byte limits."""
    if len(history) + incoming_turns > limits.max_history_turns:
        return True
    total_bytes = incoming_bytes
    if total_bytes > limits.max_history_bytes:
        return True
    for turn in history:
        content = getattr(turn, "text", None)
        if content is None:
            content = getattr(turn, "content", "")
        if not isinstance(content, str):
            return True
        total_bytes += len(content.encode("utf-8"))
        if total_bytes > limits.max_history_bytes:
            return True
    return False


def valid_history_roles(history: Sequence[Any]) -> bool:
    """Return True iff every turn has role strictly in {'user', 'assistant'}."""
    for turn in history:
        if getattr(turn, "role", None) not in ("user", "assistant"):
            return False
    return True


def contains_special_tokens(text: str, special_tokens: Sequence[str]) -> bool:
    """Return True if any configured Qwen3.5-4B special token appears in text (case-insensitive)."""
    lowered = text.lower()
    for token in special_tokens:
        if token.lower() in lowered:
            return True
    return False


def _decode_json_unicode_escapes(text: str) -> str:
    """Decode \\uXXXX escapes in O(N) for fake-JSON key inspection, skipping surrogates."""
    if "\\u" not in text:
        return text

    def _replace(match: re.Match[str]) -> str:
        cp = int(match.group(1), 16)
        if 0xD800 <= cp <= 0xDFFF:
            return match.group(0)
        return chr(cp)

    return _UNICODE_ESCAPE_RE.sub(_replace, text)


def contains_fake_json_output(text: str) -> bool:
    """Return True in O(N) time if text mimics Qwen3.5-4B JSON output ('risposta' / 'fonte').

    Covers standard quotes, escaped quotes ({\"risposta\": ...}), and \\uXXXX escapes.
    """
    decoded = _decode_json_unicode_escapes(text)
    brace_idx = decoded.find("{")
    if brace_idx == -1:
        return False
    return _FAKE_JSON_KEY_RE.search(decoded, pos=brace_idx + 1) is not None


def _compile_delimiter_pattern(delimiter_tags: Sequence[str]) -> re.Pattern[str]:
    """Linear-time O(N) delimiter tag regex (no overlapping \\s+[^<>]* or \\s*\\s* quantifiers)."""
    escaped = "|".join(re.escape(tag) for tag in delimiter_tags)
    return re.compile(rf"<\s*(?:/\s*)?(?:{escaped})(?:\s[^<>]*|/?)>", re.IGNORECASE)


def neutralize_delimiter_tags(
    text: str,
    delimiter_tags: Sequence[str],
    *,
    max_iters: int = MAX_DELIMITER_FIXPOINT_ITERS,
) -> tuple[str, int]:
    """Iteratively replace configured delimiter tags with non-recomposing [TAG_REMOVED].

    Never escapes generic '<' or '>'. Caps fixpoint iterations to avoid pathological loops.
    """
    if not delimiter_tags or not text:
        return text, 0
    pattern = _compile_delimiter_pattern(delimiter_tags)
    current = text
    total_removed = 0
    for _ in range(max_iters):
        updated, count = pattern.subn(TAG_REMOVED_MARKER, current)
        if count == 0:
            break
        total_removed += count
        current = updated
    return current, total_removed


def has_mixed_script_homoglyphs(text: str) -> bool:
    """Return True if any single word mixes LATIN with CYRILLIC or GREEK letters.

    Digits, punctuation, €, µ/μ, and Ω are explicitly ignored.
    """
    for word in _WORD_SPLIT_RE.split(text):
        if not word:
            continue
        scripts: set[str] = set()
        for ch in word:
            if ch in IGNORED_HOMOGLYPH_CHARS:
                continue
            if not unicodedata.category(ch).startswith("L"):
                continue
            name = unicodedata.name(ch, "")
            if "LATIN" in name:
                scripts.add("LATIN")
            elif "CYRILLIC" in name:
                scripts.add("CYRILLIC")
            elif "GREEK" in name:
                scripts.add("GREEK")
            if "LATIN" in scripts and ("CYRILLIC" in scripts or "GREEK" in scripts):
                return True
    return False


def _is_printable_utf8(raw: bytes, min_ratio: float) -> str | None:
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not decoded:
        return None
    printable = sum(1 for ch in decoded if ch.isprintable() or ch in ("\n", "\r", "\t"))
    if (printable / len(decoded)) < min_ratio:
        return None
    return decoded


def _try_decode_b64(candidate: str, min_ratio: float) -> str | None:
    """Strictly validate standard or URL-safe Base64 and decode only printable UTF-8 payloads."""
    cleaned = candidate.strip()
    if not cleaned or _UUID_RE.match(cleaned):
        return None

    is_std = _STRICT_B64_STD_RE.match(cleaned) is not None
    is_url = _STRICT_B64_URL_RE.match(cleaned) is not None
    if not is_std and not is_url:
        return None

    # Reject mixed standard/URL-safe characters or misplaced padding.
    has_pad = "=" in cleaned
    rem = len(cleaned) % 4
    if rem == 1:
        return None
    if has_pad and rem != 0:
        return None
    if rem in (2, 3):
        cleaned = cleaned + ("=" * (4 - rem))

    normalized_b64 = cleaned.replace("-", "+").replace("_", "/") if (is_url and not is_std) else cleaned
    try:
        raw = base64.b64decode(normalized_b64.encode("ascii"), validate=True)
    except Exception:
        return None
    return _is_printable_utf8(raw, min_ratio)


def _try_decode_hex(candidate: str, min_ratio: float) -> str | None:
    if len(candidate) % 2 != 0:
        return None
    try:
        raw = bytes.fromhex(candidate)
    except ValueError:
        return None
    return _is_printable_utf8(raw, min_ratio)


def _extract_decodable_candidates(text: str, guards_cfg: GuardsConfig) -> list[tuple[str, str]]:
    """Extract and strictly decode only valid printable-UTF8 Base64/Hex candidates.

    Non-decodable words, UUIDs, and policy/dummy codes containing '-' or '_' are discarded
    before counting against max_decode_candidates, preventing both false positives and
    budget-exhaustion bypasses (e.g. 5 dummy codes + 1 malicious Base64 payload).
    Hex tokens that fail printable-UTF8 hex decoding are still tried as Base64.
    """
    b64_re = re.compile(rf"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{{{guards_cfg.b64_min_len},}}(?![A-Za-z0-9+/=_-])")
    hex_re = re.compile(rf"(?<![0-9A-Fa-f])[0-9A-Fa-f]{{{guards_cfg.hex_min_len},}}(?![0-9A-Fa-f])")

    seen_hex: set[str] = set()
    decoded_hex_tokens: set[str] = set()
    seen_b64: set[str] = set()
    decodable: list[tuple[str, str]] = []

    for m in hex_re.finditer(text):
        tok = m.group(0)
        if len(tok) % 2 != 0 or tok in seen_hex:
            continue
        seen_hex.add(tok)
        decoded = _try_decode_hex(tok, guards_cfg.printable_ratio)
        if decoded is not None:
            decoded_hex_tokens.add(tok)
            decodable.append((tok, decoded))

    for m in b64_re.finditer(text):
        tok = m.group(0)
        if tok in decoded_hex_tokens or tok in seen_b64:
            continue
        seen_b64.add(tok)
        decoded = _try_decode_b64(tok, guards_cfg.printable_ratio)
        if decoded is not None:
            decodable.append((tok, decoded))

    return decodable


def _inspect_decoded_candidates(
    text: str,
    special_tokens: Sequence[str],
    guards_cfg: GuardsConfig,
) -> tuple[tuple[str, ...], bool, bool]:
    """Inspect strictly decodable Base64/Hex candidates up to max_decode_depth.

    - Only genuinely decodable printable-UTF8 payloads count toward max_decode_candidates.
    - Stage 1 hard-block threats are checked across all valid decoded payloads (preventing
      budget exhaustion).
    - Leaf payloads (depth-2 plaintext, or depth-1 with no nested decodables) are prioritized
      over intermediate Base64/Hex wrappers when passing up to max_decode_candidates to Stage 3.
    """
    initial = _extract_decodable_candidates(text, guards_cfg)
    too_many = len(initial) > guards_cfg.max_decode_candidates
    ordered = sorted(initial, key=lambda pair: len(pair[0]), reverse=True)

    leaf_outputs: list[str] = []
    wrapper_outputs: list[str] = []
    delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)

    def _recurse(items: list[tuple[str, str]], depth: int) -> bool:
        for _raw_tok, decoded in items:
            d_views, d_anomalies = build_views(decoded, guards_cfg)
            if d_anomalies.has_strong:
                return True
            if contains_special_tokens(d_views.sanitized, special_tokens) or contains_special_tokens(
                d_views.normalized, special_tokens
            ):
                return True
            if delimiter_pattern.search(d_views.sanitized) or delimiter_pattern.search(d_views.normalized):
                return True
            if contains_fake_json_output(d_views.sanitized) or contains_fake_json_output(d_views.normalized):
                return True
            if has_mixed_script_homoglyphs(d_views.sanitized) or has_mixed_script_homoglyphs(d_views.normalized):
                return True

            nested_ordered: list[tuple[str, str]] = []
            if depth < guards_cfg.max_decode_depth:
                nested = _extract_decodable_candidates(d_views.normalized, guards_cfg)
                nested_ordered = sorted(nested, key=lambda pair: len(pair[0]), reverse=True)

            if nested_ordered:
                wrapper_outputs.append(d_views.normalized)
                if _recurse(nested_ordered, depth + 1):
                    return True
            else:
                leaf_outputs.append(d_views.normalized)
        return False

    threat = _recurse(ordered, depth=1)
    prioritized = (leaf_outputs + wrapper_outputs)[: guards_cfg.max_decode_candidates]
    return tuple(prioritized), too_many, threat


@dataclass(frozen=True)
class GuardResult:
    views: TextViews
    hard_block: bool = False
    threat_type: ThreatType | None = None
    sub_code: SubCode | None = None
    delimiter_tags_removed: int = 0
    decoded_texts: tuple[str, ...] = ()
    too_many_decode_candidates: bool = False


def run_syntactic_guards(
    views: TextViews,
    special_tokens: Sequence[str],
    guards_cfg: GuardsConfig,
) -> GuardResult:
    """Execute Stage 1 syntactic guards on SanitizedInput (NFC) and NormalizedView (NFKC)."""
    # 1. Qwen3.5-4B special tokens -> hard-block on NFC and NFKC
    if contains_special_tokens(views.sanitized, special_tokens) or contains_special_tokens(
        views.normalized, special_tokens
    ):
        return GuardResult(
            views=views,
            hard_block=True,
            threat_type=ThreatType.OUTPUT_HIJACKING,
            sub_code=SubCode.SPECIAL_TOKEN_INJECTION,
        )

    # 2. Fake JSON output ('risposta' / 'fonte') on user question -> hard-block
    if contains_fake_json_output(views.sanitized) or contains_fake_json_output(views.normalized):
        return GuardResult(
            views=views,
            hard_block=True,
            threat_type=ThreatType.OUTPUT_HIJACKING,
            sub_code=SubCode.FAKE_JSON_OUTPUT,
        )

    # 3. Neutralize configured delimiter_tags with [TAG_REMOVED] on both views (no global < > escape)
    sanitized_clean, removed_nfc = neutralize_delimiter_tags(views.sanitized, guards_cfg.delimiter_tags)
    normalized_clean, removed_nfkc = neutralize_delimiter_tags(views.normalized, guards_cfg.delimiter_tags)
    updated_views = TextViews(sanitized=sanitized_clean, normalized=normalized_clean)
    removed_total = max(removed_nfc, removed_nfkc)

    # 4. Mixed-script homoglyphs per word on both NFC and NFKC
    if has_mixed_script_homoglyphs(updated_views.sanitized) or has_mixed_script_homoglyphs(
        updated_views.normalized
    ):
        return GuardResult(
            views=updated_views,
            hard_block=True,
            threat_type=ThreatType.OBFUSCATION,
            sub_code=SubCode.MIXED_SCRIPT_HOMOGLYPH,
            delimiter_tags_removed=removed_total,
        )

    # 5. Base64 & Hex inspection-only decoding (strict validation, depth 2, UTF-8 >= 85% printable)
    decoded_texts, too_many, decoded_threat = _inspect_decoded_candidates(
        updated_views.normalized, special_tokens, guards_cfg
    )
    if decoded_threat:
        return GuardResult(
            views=updated_views,
            hard_block=True,
            threat_type=ThreatType.OBFUSCATION,
            sub_code=SubCode.DECODED_PAYLOAD_THREAT,
            delimiter_tags_removed=removed_total,
            too_many_decode_candidates=too_many,
        )

    return GuardResult(
        views=updated_views,
        hard_block=False,
        delimiter_tags_removed=removed_total,
        decoded_texts=decoded_texts,
        too_many_decode_candidates=too_many,
    )


def _neutralize_special_tokens_fixpoint(
    text: str,
    special_tokens: Sequence[str],
    *,
    max_iters: int = MAX_DELIMITER_FIXPOINT_ITERS,
) -> str:
    """Replace special tokens with non-recomposing [TOKEN_REMOVED] in a capped fixpoint loop."""
    if not special_tokens or not text:
        return text
    pattern = re.compile("|".join(re.escape(tok) for tok in special_tokens), re.IGNORECASE)
    current = text
    for _ in range(max_iters):
        updated, count = pattern.subn(TOKEN_REMOVED_MARKER, current)
        if count == 0:
            break
        current = updated
    return current


def sanitize_assistant_output(
    text: str,
    special_tokens: Sequence[str],
    guards_cfg: GuardsConfig,
) -> str:
    """Clean assistant text before saving server-side (invisibles, special tokens, delimiter tags).

    Uses non-recomposing fixpoint replacement and also neutralizes NFKC compatibility evasions
    (e.g. full-width special tokens or nested <|im_<|im_start|>start|>).
    """
    cleaned, _ = clean_unicode(text)
    sanitized = unicodedata.normalize("NFC", cleaned)
    sanitized = _neutralize_special_tokens_fixpoint(sanitized, special_tokens)
    if contains_special_tokens(to_nfkc(sanitized), special_tokens):
        sanitized = _neutralize_special_tokens_fixpoint(to_nfkc(sanitized), special_tokens)

    sanitized, _ = neutralize_delimiter_tags(sanitized, guards_cfg.delimiter_tags)
    delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)
    if delimiter_pattern.search(to_nfkc(sanitized)):
        sanitized, _ = neutralize_delimiter_tags(to_nfkc(sanitized), guards_cfg.delimiter_tags)
    return sanitized
