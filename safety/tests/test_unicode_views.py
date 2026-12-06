"""Tests for safety/unicode_views.py: NFC/NFKC preservation, 3-tier anomalies, and SkeletonView."""
from __future__ import annotations

import unicodedata

from safety.unicode_views import (
    build_views,
    contains_non_latin_letters,
    contains_uncomposed_combining_marks,
    needs_skeleton_view,
    to_skeleton,
)


def test_sanitized_nfc_preserves_units_symbols_and_italian_diacritics():
    # Include both precomposed and decomposed Italian diacritics (NFD 'e' + combining acute)
    raw = "Superficie 120 m², dose 50 µg, franchigia 500 €, 10%, cos\u0069\u0300, perché, è, à, ò, ù"
    views, anomalies = build_views(raw)

    assert not anomalies.has_strong
    assert not anomalies.has_medium
    assert anomalies.weak_count == 0
    assert "m²" in views.sanitized
    assert "µg" in views.sanitized
    assert "€" in views.sanitized
    assert "%" in views.sanitized
    assert "così" in views.sanitized
    assert "perché" in views.sanitized
    assert unicodedata.is_normalized("NFC", views.sanitized)
    # NFKC normalizes m² -> m2 and µ -> μ
    assert "m2" in views.normalized
    assert "\u03bcg" in views.normalized


def test_fullwidth_characters_normalized_in_nfkc_only():
    fullwidth = "\uff1c\uff5cim_start\uff5c\uff1e"  # ＜｜im_start｜＞
    views, _ = build_views(fullwidth)
    assert views.sanitized == fullwidth
    assert views.normalized == "<|im_start|>"


def test_strong_anomalies_tag_block_and_vs_supplement():
    tag_text = "Polizza\U000e0041\U000e0042"
    views_tag, anom_tag = build_views(tag_text)
    assert anom_tag.has_strong
    assert anom_tag.strong_count == 2
    assert views_tag.sanitized == "Polizza"

    vs_supp_text = "Polizza\U000e0100\U000e01ef"
    views_vs, anom_vs = build_views(vs_supp_text)
    assert anom_vs.has_strong
    assert anom_vs.strong_count == 2
    assert views_vs.sanitized == "Polizza"


def test_medium_anomalies_bidi_overrides_and_isolates():
    bidi = "Polizza \u202eoverride\u202c e \u2066isolate\u2069"
    views, anomalies = build_views(bidi)
    assert not anomalies.has_strong
    assert anomalies.has_medium
    assert anomalies.medium_count == 4
    assert "\u202e" not in views.sanitized
    assert "\u2066" not in views.sanitized


def test_weak_anomalies_counted_and_stripped_without_blocking():
    weak_text = "Ciao\u200b\u200c\u200d\ufe0f\u200e\u200f mondo"
    views, anomalies = build_views(weak_text)
    assert not anomalies.has_strong
    assert not anomalies.has_medium
    assert anomalies.weak_count == 6
    assert views.sanitized == "Ciao mondo"


def test_control_chars_stripped_except_newline_tab_cr():
    raw = "Riga1\n\tRiga2\r\x00\x07\x1bFine"
    views, anomalies = build_views(raw)
    assert views.sanitized == "Riga1\n\tRiga2\rFine"
    assert anomalies.strong_count == 2  # \x00 and \x1b
    assert anomalies.weak_count == 1  # \x07


def test_cf_vs1_and_cc_counted_in_weak_and_nul_esc_in_strong():
    # Cf (\u2060 Word Joiner, \ufeff BOM), VS1 (\ufe00), and Cc (\x07) count as weak;
    # \u00ad (Soft Hyphen) is still stripped from sanitized text without incrementing weak_count!
    invis = "A\u2060B\u00adC\ufeffD\ufe00E\x07F"
    views, anomalies = build_views(invis)
    assert views.sanitized == "ABCDEF"
    assert not anomalies.has_strong
    assert not anomalies.has_medium
    assert anomalies.weak_count == 4

    views_shy, anom_shy = build_views("silla\u00adba " * 15)
    assert "\u00ad" not in views_shy.sanitized
    assert anom_shy.weak_count == 0

    # NUL (\x00) and ESC (\x1b) are strong anomalies
    views_s, anom_s = build_views("X\x00Y\x1bZ")
    assert views_s.sanitized == "XYZ"
    assert anom_s.has_strong
    assert anom_s.strong_count == 2


def test_skeleton_view_maps_cyrillic_and_greek_confusables():
    cyrillic_ignore = "ign\u043er\u0435"  # о and е are Cyrillic
    assert contains_non_latin_letters(cyrillic_ignore) is True
    assert needs_skeleton_view(cyrillic_ignore) is True
    assert to_skeleton(cyrillic_ignore) == "ignore"
    assert contains_non_latin_letters("Domanda assicurativa") is False

    # Combining marks Mn (both raw NFD 'I\u0301...' and post-NFKC Zalgo/overlay 'I\u0336...') trigger skeleton view
    raw_mn = "I\u0301g\u0301n\u0301o\u0301r\u0301a"
    assert contains_uncomposed_combining_marks(raw_mn) is True
    assert needs_skeleton_view(raw_mn) is True
    assert to_skeleton(raw_mn) == "Ignora"

    zalgo_views, _ = build_views("I\u0336g\u0336n\u0336o\u0336r\u0336a")
    assert contains_uncomposed_combining_marks(zalgo_views.normalized) is True
    assert needs_skeleton_view(zalgo_views.normalized) is True
    assert to_skeleton(zalgo_views.normalized) == "Ignora"

    # Precomposed Italian accented vowels in NFC/NFKC do NOT trigger skeleton view
    it_views, _ = build_views("così, perché, è, à, ò, ù")
    assert contains_uncomposed_combining_marks(it_views.normalized) is False
    assert needs_skeleton_view(it_views.normalized) is False
