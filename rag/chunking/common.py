"""Helpers and sizes shared by the chunkers (from data-generation/data/code/chunk.py)."""
import re

TARGET, SOFT_MAX, LONG_PARA, OVERLAP_MIN, OVERLAP_MAX, TAIL_MIN, HARD_MAX, HEAD_BREAK_MIN = 1500, 1800, 2200, 100, 200, 300, 2400, 600
BAD = re.compile("[  \u0085]")


def sentences(t):
    return [s for s in re.split(r"(?<=[.!?])\s+", t) if s]


def split_long(text, page):
    out = []
    while len(text) > LONG_PARA:
        best, bd = None, 10**9
        for m in re.finditer(r"(?<=[.!?;])\s+", text):
            d = abs(m.end() - TARGET)
            if d < bd and m.end() >= 600:
                best, bd = m.end(), d
        if best is None:
            best = text.rfind(" ", 0, TARGET) + 1 or TARGET
        out.append(text[:best].strip())
        text = text[best:].strip()
    out.append(text)
    return out


def overlap_text(prev_core, first_unit):
    if first_unit["table"] or prev_core[-1]["table"]:
        return ""
    sents = sentences(prev_core[-1]["text"])
    pick, tot = [], 0
    for s in reversed(sents):
        if tot + len(s) + (1 if pick else 0) > OVERLAP_MAX:
            break
        pick.insert(0, s)
        tot += len(s) + (1 if len(pick) > 1 else 0)
    ov = " ".join(pick)
    return ov if len(ov) >= OVERLAP_MIN else ""
