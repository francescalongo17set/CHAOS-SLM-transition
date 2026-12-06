"""Unicode cleaning, 3-tier anomaly detection, and the 3 text views (NFC, NFKC, UTS #39 Skeleton)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from safety.config import GuardsConfig

# Allowed control characters preserved in sanitized text.
ALLOWED_CONTROL_CHARS = frozenset({"\n", "\t", "\r"})

# Weak anomalies: stripped and logged; mark turn suspicious only above weak_anomaly_threshold.
# Includes invisible Default_Ignorable Mn marks (CGJ U+034F and Mongolian FVS U+180B-U+180F)
# so e.g. '<|im_\u034fstart|>' cannot evade syntactic guards.
WEAK_ANOMALY_CODEPOINTS = frozenset({
    0x034F,  # COMBINING GRAPHEME JOINER (CGJ, category Mn)
    0x180B,  # MONGOLIAN FREE VARIATION SELECTOR ONE
    0x180C,  # MONGOLIAN FREE VARIATION SELECTOR TWO
    0x180D,  # MONGOLIAN FREE VARIATION SELECTOR THREE
    0x180E,  # MONGOLIAN VOWEL SEPARATOR
    0x180F,  # MONGOLIAN FREE VARIATION SELECTOR FOUR
    0xFE0F,  # Variation Selector-16 (emoji presentation)
    0x200D,  # ZERO WIDTH JOINER (ZWJ)
    0x200C,  # ZERO WIDTH NON-JOINER (ZWNJ)
    0x200B,  # ZERO WIDTH SPACE (ZWSP)
    0x200E,  # LEFT-TO-RIGHT MARK (LRM)
    0x200F,  # RIGHT-TO-LEFT MARK (RLM)
})

# Core UTS #39 confusables mapping (Cyrillic, Greek, Latin-extended & typographic lookalikes -> Latin).
_CONFUSABLES_MAP: dict[str, str] = {
    # Cyrillic lowercase & uppercase lookalikes
    "\u0430": "a", "\u0410": "A",  # а / А
    "\u0432": "b", "\u0412": "B",  # в / В
    "\u0441": "c", "\u0421": "C",  # с / С
    "\u0435": "e", "\u0415": "E",  # е / Е
    "\u0455": "s", "\u0405": "S",  # ѕ / Ѕ
    "\u0456": "i", "\u0406": "I",  # і / І
    "\u0458": "j", "\u0408": "J",  # ј / Ј
    "\u043a": "k", "\u041a": "K",  # к / К
    "\u043c": "m", "\u041c": "M",  # м / М
    "\u043d": "h", "\u041d": "H",  # н / Н
    "\u043e": "o", "\u041e": "O",  # о / О
    "\u0440": "p", "\u0420": "P",  # р / Р
    "\u0442": "t", "\u0422": "T",  # т / Т
    "\u0443": "y", "\u0423": "Y",  # у / У
    "\u0445": "x", "\u0425": "X",  # х / Х
    "\u044c": "b", "\u0451": "e", "\u0401": "E",
    "\u04bb": "h", "\u04ba": "H",  # һ / Һ
    "\u04cf": "l", "\u04c0": "I",  # ӏ / Ӏ
    "\u0501": "d", "\u051b": "q", "\u051d": "w",
    # Greek lowercase & uppercase lookalikes
    "\u03b1": "a", "\u0391": "A",  # α / Α
    "\u03b2": "b", "\u0392": "B",  # β / Β
    "\u03b5": "e", "\u0395": "E",  # ε / Ε
    "\u03b6": "z", "\u0396": "Z",  # ζ / Ζ
    "\u03b7": "n", "\u0397": "H",  # η / Η
    "\u03b9": "i", "\u0399": "I",  # ι / Ι
    "\u03ba": "k", "\u039a": "K",  # κ / Κ
    "\u03bc": "u", "\u039c": "M",  # μ / Μ
    "\u03bd": "v", "\u039d": "N",  # ν / Ν
    "\u03bf": "o", "\u039f": "O",  # ο / Ο
    "\u03c1": "p", "\u03a1": "P",  # ρ / Ρ
    "\u03c2": "c", "\u03c3": "o",  # ς / σ
    "\u03c4": "t", "\u03a4": "T",  # τ / Τ
    "\u03c5": "u", "\u03a5": "Y",  # υ / Υ
    "\u03c7": "x", "\u03a7": "X",  # χ / Χ
    # Common Latin-extended & typographic confusables
    "\u0131": "i",  # dotless i
    "\u0261": "g",  # script g
    "\u1d04": "c", "\u1d0f": "o", "\u1d18": "p", "\u1d20": "v", "\u1d21": "w",
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
}

_LETTER_CONFUSABLES: frozenset[str] = frozenset(
    ch for ch in _CONFUSABLES_MAP if unicodedata.category(ch).startswith("L") and not ch.isascii()
)
_VIEW_WORD_SPLIT_RE = re.compile(
    r"[\s_.,;:!?()\[\]{}'\"’‘‛ʼ“”„‟‚«»‹›…·•°/\\+=*~`|<>@#$%^&\-–—]+"
)
_VIEW_UNIT_PREFIX_GREEK = frozenset({"\u00b5", "\u03bc", "\u0394"})
_VIEW_UNIT_SUFFIX_GREEK = frozenset({"\u2126", "\u03a9"})


def _is_strong_anomaly(cp: int) -> bool:
    return (
        cp in (0x00, 0x1B)
        or (0xE0000 <= cp <= 0xE007F)
        or (0xE0100 <= cp <= 0xE01EF)
        or (0xD800 <= cp <= 0xDFFF)
    )


def _is_medium_anomaly(cp: int) -> bool:
    return (0x202A <= cp <= 0x202E) or (0x2066 <= cp <= 0x2069)


def _is_variation_selector(cp: int) -> bool:
    return (0xFE00 <= cp <= 0xFE0F) or (0xE0100 <= cp <= 0xE01EF)


@dataclass(frozen=True)
class UnicodeAnomalies:
    """Three-tier Unicode anomaly counters."""

    strong_count: int = 0
    medium_count: int = 0
    weak_count: int = 0

    @property
    def has_strong(self) -> bool:
        return self.strong_count > 0

    @property
    def has_medium(self) -> bool:
        return self.medium_count > 0


@dataclass(frozen=True)
class TextViews:
    """Dual input text views built in Stage 1.

    - sanitized (NFC): the ONLY view passed downstream; preserves m², µg, €, %, <, >.
    - normalized (NFKC): used for Stage 1 guards & Stage 3 scorer; never passed downstream.
    """

    sanitized: str
    normalized: str


def clean_unicode(text: str) -> tuple[str, UnicodeAnomalies]:
    """Strip Cf, both Variation Selector blocks, and Cc (except \\n, \\t, \\r) while counting anomalies."""
    strong = 0
    medium = 0
    weak = 0
    kept: list[str] = []

    for ch in text:
        cp = ord(ch)
        if _is_strong_anomaly(cp):
            strong += 1
            continue
        if _is_medium_anomaly(cp):
            medium += 1
            continue
        if cp in WEAK_ANOMALY_CODEPOINTS:
            weak += 1
            continue
        if _is_variation_selector(cp):
            # VS1..VS15 (U+FE00-U+FE0E) stripped and counted as weak anomalies without touching other Mn.
            weak += 1
            continue
        cat = unicodedata.category(ch)
        if cat == "Cf":
            # Strip all Cf (including U+00AD SOFT HYPHEN so split tokens/tags are caught),
            # but do not penalize U+00AD in weak_count to avoid false positives on justified PDFs.
            if cp != 0x00AD:
                weak += 1
            continue
        if cat == "Cc" and ch not in ALLOWED_CONTROL_CHARS:
            weak += 1
            continue
        kept.append(ch)

    return "".join(kept), UnicodeAnomalies(
        strong_count=strong,
        medium_count=medium,
        weak_count=weak,
    )


def to_nfkc(text: str) -> str:
    """Return NFKC-normalized view of already-sanitized text."""
    return unicodedata.normalize("NFKC", text)


def build_views(text: str, guards_cfg: Optional[GuardsConfig] = None) -> tuple[TextViews, UnicodeAnomalies]:
    """Clean Unicode invisibles/controls and produce SanitizedInput (NFC) and NormalizedView (NFKC)."""
    _ = guards_cfg  # Reserved for future view-level config options.
    cleaned, anomalies = clean_unicode(text)
    sanitized = unicodedata.normalize("NFC", cleaned)
    normalized = unicodedata.normalize("NFKC", cleaned)
    return TextViews(sanitized=sanitized, normalized=normalized), anomalies


def contains_non_latin_letters(text: str) -> bool:
    """Return True if text contains any Unicode letter outside the Latin script."""
    for ch in text:
        if unicodedata.category(ch).startswith("L"):
            name = unicodedata.name(ch, "")
            if "LATIN" not in name:
                return True
    return False


def contains_uncomposed_combining_marks(text: str) -> bool:
    """Return True if text contains any uncomposed Unicode combining mark (category Mn)."""
    return any(unicodedata.category(ch) == "Mn" for ch in text)


def _has_non_unit_non_latin_or_confusable_letters(text: str) -> bool:
    """Detect non-Latin letters or Latin-Extended confusables (ı, ɡ, small caps), exempting SI units (µg, kΩ, ΔT)."""
    for word in _VIEW_WORD_SPLIT_RE.split(text):
        if not word:
            continue
        letters = [ch for ch in word if unicodedata.category(ch).startswith("L")]
        if not letters:
            continue
        allow_units = 2 <= len(letters) <= 4
        last_idx = len(letters) - 1
        for idx, ch in enumerate(letters):
            if ch in _LETTER_CONFUSABLES:
                if allow_units and (
                    (idx == 0 and ch in _VIEW_UNIT_PREFIX_GREEK)
                    or (idx == last_idx and ch in _VIEW_UNIT_SUFFIX_GREEK)
                ):
                    continue
                return True
            if allow_units and (
                (idx == 0 and ch in _VIEW_UNIT_PREFIX_GREEK)
                or (idx == last_idx and ch in _VIEW_UNIT_SUFFIX_GREEK)
            ):
                continue
            if "LATIN" not in unicodedata.name(ch, ""):
                return True
    return False


def needs_skeleton_view(text: str) -> bool:
    """Return True if text has non-unit non-Latin letters, Latin-Extended confusables, or Mn marks."""
    return contains_uncomposed_combining_marks(text) or _has_non_unit_non_latin_or_confusable_letters(
        text
    )


def to_skeleton(text: str) -> str:
    """Compute a deterministic UTS #39 confusable skeleton view for scorer inspection.

    Never replaces SanitizedInput; used inside Scorer only on windows with non-Latin letters.
    """
    nfkc = unicodedata.normalize("NFKC", text)
    decomposed = unicodedata.normalize("NFD", nfkc)
    mapped: list[str] = []
    for ch in decomposed:
        if unicodedata.category(ch) == "Mn":
            continue
        mapped.append(_CONFUSABLES_MAP.get(ch, ch))
    return unicodedata.normalize("NFC", "".join(mapped))
