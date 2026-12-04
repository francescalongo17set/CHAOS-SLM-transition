"""Chunker for the known policy PDFs (Zurich Salute, Generali Immagina Adesso, Zurich Impresa).
Port of data-generation/data/code/chunk.py: headings from the font-size ladder (Zurich) or the PDF outline
(Generali), section paths, ~1500-character chunks with sentence overlap. The logic is unchanged; the input is a
ParsedDocument and the output a list of Chunk (policy-specific fields go in Chunk.metadata).
Only the documents in CONFIG are supported: another doc_id raises KeyError. Use GenericChunker for those."""
import collections
import re
import unicodedata

from contracts.rag import Chunk, ParsedDocument
from rag.chunking.common import (BAD, HARD_MAX, HEAD_BREAK_MIN, LONG_PARA, OVERLAP_MAX, OVERLAP_MIN, SOFT_MAX, TAIL_MIN, TARGET,
                                 overlap_text, sentences, split_long)

META = {
    "zurich_salute": ("Zurich", "Salute", "health"),
    "generali_immagina_adesso": ("Generali", "Immagina Adesso", "home"),
    "zurich_impresa": ("Zurich", "Impresa", "multi-risk business"),
}
# front matter: (first page, top section label); ladder (font-based headings) starts at ladder_start
CONFIG = {
    "zurich_salute": {"front": [(1, "Copertina"), (2, "DIP"), (4, "DIP aggiuntivo")], "ladder_start": 7, "mode": "ladder"},
    "zurich_impresa": {"front": [(1, "Copertina"), (2, "DIP"), (5, "DIP aggiuntivo")], "ladder_start": 57, "mode": "ladder"},
    "generali_immagina_adesso": {"front": [(1, "Copertina"), (3, "DIP"), (None, "DIP aggiuntivo")], "ladder_start": 19, "mode": "toc"},
}
DROP_SECTIONS = {"Copertina", "Frontespizio", "Indice"}
HELD_OUT = {"zurich_salute": "Sezione 3", "generali_immagina_adesso": "Prevenzione e assistenza CASA"}
BLANK = re.compile(r"lasciata intenzionalmente bianca", re.I)


def n(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def load(doc):
    lines = []
    for page in doc.pages:
        for bi, b in enumerate(page.blocks):
            for x in b.lines:
                if BLANK.search(x["t"]):
                    continue
                lines.append({"page": page.page, "t": x["t"], "size": x["size"], "bold": x["bold"],
                              "kind": b.kind, "block": (page.page, bi), "level": None, "title": None})
    return lines


def words(t):
    return len(t.split())


def is_short_title(t):
    return words(t) <= 14 and not re.search(r"[.:;,]$", t)


def is_short_title(t):
    return words(t) <= 14 and not re.search(r"[.:;,]$", t)


def mark_ladder(doc_id, lines, cfg):
    """Zurich: font-size ladder. L1 >=24pt, L2 16pt, L3 12pt (clause titles). Front pages: bold headings."""
    prev = None
    for ln in lines:
        if ln["kind"] != "text":
            prev = None
            continue
        t, sz, bd, p = ln["t"], ln["size"], ln["bold"], ln["page"]
        if p >= cfg["ladder_start"]:
            if sz >= 24 and words(t) <= 14:
                ln["level"] = 1
            elif sz == 16.0 and not bd and is_short_title(t):
                ln["level"] = 2
            elif sz == 12.0 and not bd and is_short_title(t):
                ln["level"] = 3
        else:
            if bd and sz >= 10.9 and is_short_title(t) and p >= 2:
                ln["level"] = 2
            elif bd and 9.0 <= sz <= 9.5 and (t.isupper() or (words(t) <= 6 and not re.search(r"[.:;,?]$", t))) and words(t) <= 8 and p >= 5 and cfg["front"][-1][0] and p >= cfg["front"][-1][0]:
                ln["level"] = 3 if len(t) > 3 else None
    # merge consecutive L1 lines (Sezione 3 + Assistenza)
    out = []
    for ln in lines:
        if ln["level"] == 1 and out and out[-1]["level"] == 1 and out[-1]["page"] == ln["page"]:
            a = out[-1]
            sep = " - " if re.match(r"^(Sezione|Allegato) \d+$", a["t"]) else " "
            a["t"] = a["t"] + sep + ln["t"]
            continue
        out.append(ln)
    for ln in out:
        if ln["level"]:
            ln["title"] = ln["t"]
    return out


def mark_toc(doc, lines, cfg):
    toc = doc.toc
    by_page = collections.defaultdict(list)
    for i, ln in enumerate(lines):
        by_page[ln["page"]].append(i)
    synth = collections.defaultdict(list)  # line index -> synthetic headings before it
    miss = 0
    last = 0
    for lvl, title, page in toc:
        if page < cfg["ladder_start"]:
            continue
        title_clean = re.sub(r"\s+", " ", title).strip()
        key = n(title_clean)
        found = None
        for pg in (page, page + 1):
            for i in by_page.get(pg, []):
                if i < last or lines[i]["level"]:
                    continue
                ln = n(lines[i]["t"])
                if lines[i]["kind"] == "text" and key and (ln == key or (key in ln and len(ln) <= len(key) + 24)):
                    found = i
                    break
            if found is not None:
                break
        if found is None:
            miss += 1
            first = by_page.get(page, [None])[0]
            if first is None:
                continue
            first = max(first, last)
            synth[first].append((lvl, title_clean))
        else:
            lines[found]["level"], lines[found]["title"] = lvl, title_clean
            last = found
    return synth, miss


def find_dipa_start(lines):
    for ln in lines:
        if 4 <= ln["page"] < 19 and re.search(r"DIP\s+aggiuntivo", ln["t"], re.I) and ln["bold"]:
            return ln["page"]
    return None


def make_units(items):
    """items: list of line dicts (with path/level) of one top section -> units."""
    units = []
    i = 0
    while i < len(items):
        ln = items[i]
        if ln["kind"] == "table":
            rows = []
            blk = ln["block"]
            j = i
            while j < len(items) and items[j]["kind"] == "table" and items[j]["block"] == blk:
                rows.append(items[j])
                j += 1
            exp = []
            for r in rows:
                if len(r["t"]) > LONG_PARA:
                    for pc in split_long(r["t"], r["page"]):
                        exp.append(dict(r, t=pc))
                else:
                    exp.append(r)
            rows = exp
            total = sum(len(r["t"]) + 1 for r in rows)
            if total <= SOFT_MAX:
                units.append({"text": "\n".join(r["t"] for r in rows), "page": rows[0]["page"], "level": None,
                              "path": rows[0]["path"], "table": True, "cs": rows[0]["cs"], "ce": rows[-1]["ce"]})
            else:
                if len(rows[0]["t"]) <= 500:
                    header, body = rows[0], rows[1:]
                else:
                    header, body = None, rows
                hl = [header["t"]] if header else []
                part, plen = [], 0
                for r in body:
                    if part and plen + len(r["t"]) + 1 > TARGET:
                        units.append({"text": "\n".join(hl + [x["t"] for x in part]), "page": part[0]["page"], "level": None,
                                      "path": part[0]["path"], "table": True, "cs": part[0]["cs"], "ce": part[-1]["ce"]})
                        part, plen = [], 0
                    part.append(r)
                    plen += len(r["t"]) + 1
                if part:
                    units.append({"text": "\n".join(hl + [x["t"] for x in part]), "page": part[0]["page"], "level": None,
                                  "path": part[0]["path"], "table": True, "cs": (header or part[0])["cs"] if len(units) == 0 else part[0]["cs"], "ce": part[-1]["ce"]})
            i = j
            continue
        pieces = split_long(ln["t"], ln["page"]) if len(ln["t"]) > LONG_PARA else [ln["t"]]
        pos = ln["cs"]
        for pc in pieces:
            units.append({"text": pc, "page": ln["page"], "level": ln["level"], "path": ln["path"], "table": False,
                          "cs": pos, "ce": pos + len(pc)})
            pos += len(pc) + 1
        i += 1
    return units


def assemble(units):
    chunks, cur = [], []

    def clen(c):
        return sum(len(u["text"]) + 1 for u in c)

    def close():
        nonlocal cur
        carry = []
        while len(cur) > 1 and cur[-1]["level"]:
            carry.insert(0, cur.pop())
        if cur:
            chunks.append(cur)
        cur = carry

    for u in units:
        L = len(u["text"]) + 1
        if cur and (clen(cur) + L > SOFT_MAX or (u["level"] and u["level"] >= 2 and clen(cur) >= HEAD_BREAK_MIN)):
            close()
        cur.append(u)
    if cur:
        chunks.append(cur)
    # merge short tails
    merged = []
    for c in chunks:
        if merged and clen(c) < TAIL_MIN and clen(merged[-1]) + clen(c) <= HARD_MAX:
            merged[-1] = merged[-1] + c
        else:
            merged.append(c)
    if len(merged) > 1 and clen(merged[0]) < TAIL_MIN and clen(merged[0]) + clen(merged[1]) <= HARD_MAX:
        merged[1] = merged[0] + merged[1]
        merged = merged[1:]
    return merged


def path_str(stack):
    titles = [t for _, t in stack]
    if len(titles) > 4:
        titles = [titles[0]] + titles[-3:]
    return " > ".join(titles)


def pool_for(doc_id, top):
    if doc_id == "zurich_impresa":
        return "test_pool"
    held = HELD_OUT[doc_id]
    if doc_id == "zurich_salute":
        return "validation_pool" if top.startswith(held) else "train_pool"
    return "validation_pool" if n(top) == n(held) else "train_pool"


def process(doc):
    doc_id = doc.doc_id
    cfg = CONFIG[doc_id]
    lines = load(doc)
    if cfg["mode"] == "ladder":
        lines = mark_ladder(doc_id, lines, cfg)
        synth = {}
        miss = 0
    else:
        dipa = find_dipa_start(lines)
        cfg = dict(cfg)
        cfg["front"] = [(a, b) if a else (dipa, b) for a, b in cfg["front"]]
        # headings of front pages (DIP, DIPA)
        for ln in lines:
            if ln["page"] < cfg["ladder_start"] and ln["kind"] == "text" and ln["bold"] and ln["page"] >= 3 and is_short_title(ln["t"]) \
                    and (ln["size"] >= 10.9 or ln["t"].endswith("?")) and words(ln["t"]) >= 2:
                ln["level"], ln["title"] = 2, ln["t"]
        synth, miss = mark_toc(doc, lines, cfg)
    # char offsets
    pos = 0
    for ln in lines:
        ln["cs"] = pos
        pos += len(ln["t"]) + 1
        ln["ce"] = pos - 1
    total_chars = pos
    # walk with heading stack
    stack = []
    sections = collections.OrderedDict()
    front = sorted([(a, b) for a, b in cfg["front"] if a], key=lambda x: x[0])
    heads = []

    def front_label(p):
        lab = None
        for a, b in front:
            if p >= a:
                lab = b
        return lab

    cur_top = None
    for idx, ln in enumerate(lines):
        for lvl, title in synth.get(idx, []):
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            stack.append((lvl, title))
            if lvl == 1:
                cur_top = title
            heads.append((doc_id, ln["page"], lvl, title, "synthetic"))
        p = ln["page"]
        if p < cfg["ladder_start"]:
            lab = front_label(p)
            if cur_top != lab or not stack or stack[0][1] != lab:
                cur_top = lab
                stack = [(1, lab)]
        elif cur_top is None:
            cur_top = "Frontespizio"
            stack = [(1, "Frontespizio")]
        if ln["level"]:
            lvl = ln["level"]
            if p < cfg["ladder_start"] and lvl == 1:
                lvl = 2
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            stack.append((lvl, ln["title"]))
            if lvl == 1:
                cur_top = ln["title"]
            heads.append((doc_id, p, lvl, ln["title"], "line"))
        ln["path"] = path_str(stack)
        ln["top"] = cur_top
        sections.setdefault(cur_top, []).append(ln)
    # build chunks per top section
    meta = META[doc_id]
    all_chunks, excluded_chars, seq = [], 0, collections.Counter()
    for top, items in sections.items():
        if top in DROP_SECTIONS:
            excluded_chars += sum(len(i["t"]) + 1 for i in items)
            continue
        units = make_units(items)
        chs = assemble(units)
        prev_core = None
        for c in chs:
            core = "\n".join(u["text"] for u in c)
            ov = overlap_text(prev_core, c[0]) if prev_core else ""
            text = (ov + "\n" + core) if ov else core
            text = BAD.sub(" ", text)
            page = c[0]["page"]
            seq[page] += 1
            cid = f"{doc_id}_p{page:03d}_c{seq[page]:02d}"
            all_chunks.append({
                "chunk_id": cid, "doc_id": doc_id, "insurer": meta[0], "product": meta[1], "branch": meta[2], "family": doc_id,
                "page": page, "page_end": c[-1]["page"], "section_path": c[0]["path"], "top_section": top,
                "char_start": c[0]["cs"], "char_end": c[-1]["ce"], "n_chars": len(text), "overlap_chars": len(ov),
                "pool": pool_for(doc_id, top), "is_table": all(u["table"] for u in c), "text": text,
                "_core_chars": sum(len(u["text"]) + 1 for u in c)})
            prev_core = c
    return all_chunks


class PolicyChunker:
    def chunk(self, doc: ParsedDocument, extra_metadata=None) -> list[Chunk]:
        out = []
        for c in process(doc):
            md = {k: v for k, v in c.items() if k not in ("chunk_id", "doc_id", "page", "section_path", "text") and not k.startswith("_")}
            out.append(Chunk(c["chunk_id"], c["doc_id"], c["page"], c["section_path"], c["text"], {**md, **(extra_metadata or {})}))
        return out
