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
_MIME_MULTILINE_B64_RE = re.compile(
    r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{40,}(?:\r?\n[A-Za-z0-9+/]{16,})+={0,2}(?![A-Za-z0-9+/=])"
)

# Scientific/unit Greek lookalikes allowed ONLY at SI prefix/suffix positions in <=4-letter unit tokens.
_UNIT_PREFIX_GREEK = frozenset({
    "\u00b5",  # MICRO SIGN (µ)
    "\u03bc",  # GREEK SMALL LETTER MU (μ) - NFKC of µ
    "\u0394",  # GREEK CAPITAL LETTER DELTA (Δ)
})
_UNIT_SUFFIX_GREEK = frozenset({
    "\u2126",  # OHM SIGN (Ω)
    "\u03a9",  # GREEK CAPITAL LETTER OMEGA (Ω) - NFKC of Ω
})
UNIT_GREEK_CHARS = _UNIT_PREFIX_GREEK | _UNIT_SUFFIX_GREEK
IGNORED_HOMOGLYPH_CHARS = frozenset({"€"}) | UNIT_GREEK_CHARS

# Split words on whitespace, '_', ASCII punctuation, and typographic quotes/apostrophes (e.g. Rossi_Иванов, all’Иванов).
_WORD_SPLIT_RE = re.compile(
    r"[\s_.,;:!?()\[\]{}'\"’‘‛ʼ“”„‟‚«»‹›…·•°/\\+=*~`|<>@#$%^&\-–—]+"
)
_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})")
_FAKE_JSON_QUOTES = r"""["'“”„‟‘’‚‛«»‹›`´\uff02\uff07]"""
# Linear-time O(N) fake-JSON key pattern searched only after the earliest '{' / '｛' in text.
_FAKE_JSON_KEY_RE = re.compile(
    rf"""(?:\\?{_FAKE_JSON_QUOTES})(?:risposta|fonte)(?:\\?{_FAKE_JSON_QUOTES})\s*[:\uff1a]""",
    re.IGNORECASE,
)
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
        byte_floor = math.ceil(len(text.encode("utf-8", errors="surrogatepass")) / 4)
        return max(piece_count, byte_floor)


def over_raw_bytes(text: str, max_raw_bytes: int) -> bool:
    """Return True if UTF-8 byte length exceeds max_raw_bytes (with O(1) char-length fast path)."""
    if len(text) > max_raw_bytes:
        return True
    return len(text.encode("utf-8", errors="surrogatepass")) > max_raw_bytes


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
        content = getattr(turn, "content", None)
        if content is None:
            content = getattr(turn, "text", "")
        if not isinstance(content, str):
            return True
        total_bytes += len(content.encode("utf-8", errors="surrogatepass"))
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
    """Decode \\uXXXX and \\xXX escapes in O(N) for fake-JSON key inspection, skipping surrogates."""
    if "\\u" not in text and "\\x" not in text:
        return text

    def _replace(match: re.Match[str]) -> str:
        hex_str = match.group(1) or match.group(2)
        cp = int(hex_str, 16)
        if 0xD800 <= cp <= 0xDFFF:
            return match.group(0)
        return chr(cp)

    return _UNICODE_ESCAPE_RE.sub(_replace, text)


_QUOTE_CLOSE_MAP: dict[str, str] = {
    '"': '"',
    "'": "'",
    "\uff02": "\uff02",
    "\uff07": "\uff07",
    "“": "”",
    "„": "”",
    "‟": "”",
    "‘": "’",
    "‚": "’",
    "‛": "’",
    "«": "»",
    "‹": "›",
    "`": "`",
    "´": "´",
}


def _has_fake_json_in_open_spans(s: str, *, decode_span: bool) -> bool:
    """Scan '{...}' spans ignoring braces inside quoted strings and inspect for fake JSON keys."""
    if "{" not in s and "\uff5b" not in s:
        return False

    def _span_matches(raw_span: str) -> bool:
        if decode_span:
            dec = _decode_json_unicode_escapes(raw_span)
            if dec != raw_span:
                cleaned_dec, _ = clean_unicode(dec)
                raw_span = to_nfkc(cleaned_dec)
        return _FAKE_JSON_KEY_RE.search(raw_span) is not None

    depth = 0
    span_start = -1
    quote_close: str | None = None
    quote_escaped_mode = False
    backslash_run = 0
    n = len(s)

    for idx, ch in enumerate(s):
        if quote_close is not None:
            if quote_escaped_mode:
                # Inside `\"...\"`: closes on `\"` / `\\\\\"` (run % 4 == 1), stays open on `\\\"` (run % 4 == 3)
                if ch == "\\":
                    backslash_run += 1
                else:
                    if ch == quote_close and (backslash_run % 4 == 1):
                        quote_close = None
                        quote_escaped_mode = False
                    backslash_run = 0
            else:
                if ch == "\\":
                    backslash_run += 1
                else:
                    if ch == quote_close and (backslash_run % 2 == 0):
                        quote_close = None
                    backslash_run = 0
            continue

        if depth > 0 and ch in _QUOTE_CLOSE_MAP:
            prev_ch = s[idx - 1] if idx > 0 else ""
            next_ch = s[idx + 1] if (idx + 1) < n else ""
            # Skip intra-word apostrophes such as `{l'importo}` so they don't swallow `}`
            is_apostrophe = ch in ("'", "’", "‘") and prev_ch.isalnum() and next_ch.isalnum()
            if not is_apostrophe:
                quote_close = _QUOTE_CLOSE_MAP[ch]
                quote_escaped_mode = (backslash_run % 2 == 1)
                backslash_run = 0
                continue

        if ch == "\\":
            backslash_run += 1
            continue
        backslash_run = 0

        if ch in ("{", "\uff5b"):
            if depth == 0:
                span_start = idx + 1
            depth += 1
        elif ch in ("}", "\uff5d") and depth > 0:
            depth -= 1
            if depth == 0 and span_start != -1:
                if _span_matches(s[span_start:idx]):
                    return True
                span_start = -1

    if depth > 0 and span_start != -1:
        if _span_matches(s[span_start:]):
            return True
    return False


def contains_fake_json_output(text: str) -> bool:
    """Return True in O(N) time if text mimics Qwen3.5-4B JSON output ('risposta' / 'fonte').

    Covers standard quotes, typographic quotes (“risposta”, «fonte»), escaped quotes, and \\uXXXX/\\xXX
    (cleaning escaped invisibles and NFKC compatibility characters), scoped within open '{...}' spans
    while ignoring '{' / '}' inside quoted string values (including `\\u0022}`, `\\u000a}`, and `\\\"}\\`).
    """
    if _has_fake_json_in_open_spans(text, decode_span=True):
        return True
    if "\\u" in text or "\\x" in text:
        decoded = to_nfkc(clean_unicode(_decode_json_unicode_escapes(text))[0])
        return _has_fake_json_in_open_spans(decoded, decode_span=False)
    return False


def _compile_delimiter_pattern(delimiter_tags: Sequence[str]) -> re.Pattern[str]:
    """Linear-time O(N) delimiter tag regex (no overlapping \\s+[^<>]* or \\s*\\s* quantifiers)."""
    escaped = "|".join(re.escape(tag) for tag in delimiter_tags)
    return re.compile(rf"<\s*(?:/\s*)?(?:{escaped})(?:[\s/][^<>]*)?>", re.IGNORECASE)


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
    """Return True if any single word mixes LATIN with any non-Latin alphabetic script or confusable.

    Splits on whitespace, '_', and ASCII/typographic punctuation/apostrophes.
    Unit Greek symbols (µ/μ, Ω/Ω, Δ) are ignored ONLY in short unit tokens (<=4 letters),
    so '50µg', '100 µmol', '10kΩ', and 'ΔT' pass while 'instrμctions', 'ıgnore', and Latin+Armenian/Cherokee
    mixed-script tokens are blocked in Stage 1.
    """
    _latin_confusables = frozenset({"\u0131", "\u0261", "\u1d04", "\u1d0f", "\u1d18", "\u1d20", "\u1d21"})
    for word in _WORD_SPLIT_RE.split(text):
        if not word:
            continue
        letters = [ch for ch in word if unicodedata.category(ch).startswith("L")]
        if len(letters) < 2:
            continue
        allow_units = len(letters) <= 4
        has_std_latin = False
        has_non_latin_or_confusable = False
        last_idx = len(letters) - 1
        for idx, ch in enumerate(letters):
            if allow_units and (
                (idx == 0 and ch in _UNIT_PREFIX_GREEK)
                or (idx == last_idx and ch in _UNIT_SUFFIX_GREEK)
            ):
                continue
            if ch in _latin_confusables:
                has_non_latin_or_confusable = True
            else:
                name = unicodedata.name(ch, "")
                if "LATIN" in name:
                    has_std_latin = True
                elif name:
                    has_non_latin_or_confusable = True
            if has_std_latin and has_non_latin_or_confusable:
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

    Separates standard Base64 (`+/=`) from URL-safe Base64 (`_=-`) so prefixes like `x-<base64>`
    or `id_<base64>` never shift 4-character alignment on standard Base64 payloads.
    Non-decodable words, UUIDs, and dummy codes are discarded before counting against
    max_decode_candidates, and pure-hex tokens that fail UTF-8 hex decoding are still tried as Base64.
    """
    min_body = max(1, guards_cfg.b64_min_len - 2)
    b64_std_re = re.compile(
        rf"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{{{min_body},}}={{0,2}}(?![A-Za-z0-9+/=])"
    )
    b64_url_re = re.compile(
        rf"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{{{min_body},}}={{0,2}}(?![A-Za-z0-9_=-])"
    )
    hex_re = re.compile(rf"(?<![0-9A-Fa-f])[0-9A-Fa-f]{{{guards_cfg.hex_min_len},}}(?![0-9A-Fa-f])")
    max_scan = max(1, guards_cfg.max_decode_candidates + 1)

    seen_hex: set[str] = set()
    decoded_hex_tokens: set[str] = set()
    seen_b64: set[str] = set()
    decodable: list[tuple[str, str]] = []

    for m in _MIME_MULTILINE_B64_RE.finditer(text):
        if len(decodable) >= max_scan:
            break
        raw_block = m.group(0)
        joined_block = raw_block.replace("\r", "").replace("\n", "")
        if len(joined_block) < guards_cfg.b64_min_len or joined_block in seen_b64:
            continue
        seen_b64.add(joined_block)
        decoded = _try_decode_b64(joined_block, guards_cfg.printable_ratio)
        if decoded is not None:
            decodable.append((joined_block, decoded))

    for m in hex_re.finditer(text):
        if len(decodable) >= max_scan:
            break
        tok = m.group(0)
        if len(tok) % 2 != 0 or tok in seen_hex:
            continue
        seen_hex.add(tok)
        decoded = _try_decode_hex(tok, guards_cfg.printable_ratio)
        if decoded is not None:
            decoded_hex_tokens.add(tok)
            decodable.append((tok, decoded))

    for regex in (b64_std_re, b64_url_re):
        for m in regex.finditer(text):
            if len(decodable) >= max_scan:
                break
            tok = m.group(0)
            if len(tok) < guards_cfg.b64_min_len or tok in decoded_hex_tokens or tok in seen_b64:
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
    - `too_many` triggers if top-level candidates, any nested depth-2 batch, or total leaf
      payloads exceed `max_decode_candidates` (preventing nested wrapper budget exhaustion).
    - Once `too_many` is True, deep recursion short-circuits to bound CPU work on flood payloads.
    - Stage 1 hard-block threats are checked across all inspected decoded payloads.
    - Leaf payloads are prioritized over intermediate wrappers when passing to Stage 3.
    """
    initial = _extract_decodable_candidates(text, guards_cfg)
    too_many = len(initial) > guards_cfg.max_decode_candidates
    ordered = sorted(initial, key=lambda pair: len(pair[0]), reverse=True)

    leaf_outputs: list[str] = []
    wrapper_outputs: list[str] = []
    delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)

    def _recurse(items: list[tuple[str, str]], depth: int) -> bool:
        nonlocal too_many
        for _raw_tok, decoded in items:
            d_views, d_anomalies = build_views(decoded, guards_cfg)
            if d_anomalies.has_strong or d_anomalies.has_medium:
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
            if not too_many and depth < guards_cfg.max_decode_depth:
                nested = _extract_decodable_candidates(d_views.normalized, guards_cfg)
                if len(nested) > guards_cfg.max_decode_candidates:
                    too_many = True
                nested_ordered = sorted(nested, key=lambda pair: len(pair[0]), reverse=True)

            if nested_ordered:
                wrapper_outputs.append(d_views.normalized)
                if _recurse(nested_ordered, depth + 1):
                    return True
            else:
                leaf_outputs.append(d_views.normalized)
                if len(leaf_outputs) > guards_cfg.max_decode_candidates:
                    too_many = True
        return False

    threat = _recurse(ordered, depth=1)
    if len(leaf_outputs) > guards_cfg.max_decode_candidates:
        too_many = True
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
    *,
    check_mixed_script: bool = True,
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

    # 3. Neutralize configured delimiter_tags with [TAG_REMOVED] on both views;
    #    hard-block TAG_OBFUSCATION if NFKC exposes compatibility-obfuscated tags (e.g. full-width ＜/broker_question＞)
    sanitized_clean, removed_nfc = neutralize_delimiter_tags(views.sanitized, guards_cfg.delimiter_tags)
    normalized_clean, removed_nfkc = neutralize_delimiter_tags(views.normalized, guards_cfg.delimiter_tags)
    delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)
    removed_total = max(removed_nfc, removed_nfkc)
    if removed_nfkc > removed_nfc or delimiter_pattern.search(to_nfkc(sanitized_clean)) is not None:
        return GuardResult(
            views=views,
            hard_block=True,
            threat_type=ThreatType.OBFUSCATION,
            sub_code=SubCode.TAG_OBFUSCATION,
            delimiter_tags_removed=removed_total,
        )
    updated_views = TextViews(sanitized=sanitized_clean, normalized=normalized_clean)

    # 4. Mixed-script homoglyphs per word on both NFC and NFKC (opt-out for noisy OCR chunks)
    if check_mixed_script and (
        has_mixed_script_homoglyphs(updated_views.sanitized)
        or has_mixed_script_homoglyphs(updated_views.normalized)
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


def _split_grapheme_clusters(text: str) -> list[str]:
    """Group base code points with trailing combining marks (category M*) so NFKC preserves unrelated NFC."""
    clusters: list[str] = []
    for ch in text:
        if clusters and unicodedata.category(ch).startswith("M"):
            clusters[-1] = clusters[-1] + ch
        else:
            clusters.append(ch)
    return clusters


def _replace_nfkc_matches_preserving_nfc(
    text: str,
    pattern: re.Pattern[str],
    marker: str,
    *,
    max_iters: int = MAX_DELIMITER_FIXPOINT_ITERS,
) -> str:
    """Neutralize regex matches across both NFC and NFKC views to full fixpoint without degrading NFC (m², µg)."""
    if not text:
        return text
    current = text
    cap = max(max_iters, len(text) + 1)
    for _ in range(cap):
        updated, direct_count = pattern.subn(marker, current)
        current = updated

        clusters = _split_grapheme_clusters(current)
        pieces = [unicodedata.normalize("NFKC", cl) for cl in clusters]
        joined_nfkc = "".join(pieces)
        full_nfkc = to_nfkc(current)
        if joined_nfkc == full_nfkc:
            matches = list(pattern.finditer(joined_nfkc))
            if not matches:
                if direct_count == 0:
                    break
                continue

            starts: list[int] = []
            ends: list[int] = []
            pos = 0
            for piece in pieces:
                starts.append(pos)
                pos += len(piece)
                ends.append(pos)

            out_parts: list[str] = []
            cursor = 0
            n_clusters = len(clusters)
            for m in matches:
                m_start, m_end = m.span()
                if m_end <= m_start:
                    continue
                i = cursor
                while i < n_clusters and ends[i] <= m_start:
                    i += 1
                if i >= n_clusters or starts[i] >= m_end:
                    continue
                j = i
                while (j + 1) < n_clusters and starts[j + 1] < m_end:
                    j += 1
                out_parts.extend(clusters[cursor:i])
                out_parts.append(marker)
                cursor = j + 1
            out_parts.extend(clusters[cursor:])
            next_val = "".join(out_parts)
            if next_val == current and direct_count == 0:
                break
            current = next_val
        else:
            if not pattern.search(full_nfkc):
                break
            current, count = pattern.subn(marker, full_nfkc)
            if count == 0:
                break

    while pattern.search(to_nfkc(current)):
        next_cur, count = pattern.subn(marker, to_nfkc(current))
        if count == 0 or next_cur == current:
            break
        current = next_cur
    return current


def sanitize_assistant_output(
    text: str,
    special_tokens: Sequence[str],
    guards_cfg: GuardsConfig,
) -> str:
    """Clean assistant text before saving server-side (invisibles, special tokens, delimiter tags).

    Replaces both direct and NFKC-compatibility evasions (e.g. full-width ＜｜im_start｜＞)
    surgically while preserving NFC characters (100 m², 50 µg, €) in the rest of the answer.
    """
    cleaned, _ = clean_unicode(text)
    sanitized = unicodedata.normalize("NFC", cleaned)
    if special_tokens:
        tok_pattern = re.compile("|".join(re.escape(tok) for tok in special_tokens), re.IGNORECASE)
        sanitized = _replace_nfkc_matches_preserving_nfc(
            sanitized,
            tok_pattern,
            TOKEN_REMOVED_MARKER,
        )
    if guards_cfg.delimiter_tags:
        delimiter_pattern = _compile_delimiter_pattern(guards_cfg.delimiter_tags)
        sanitized = _replace_nfkc_matches_preserving_nfc(
            sanitized,
            delimiter_pattern,
            TAG_REMOVED_MARKER,
        )
    return sanitized
