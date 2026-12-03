"""Chunker for arbitrary attached documents (no per-document configuration).

Headings are short bold or larger-than-body lines; the section path is the last headings seen. Paragraphs
(already merged by the parser) and table blocks are packed into chunks of about 1500 characters (hard cap 1800
before a new chunk starts) with a sentence overlap, the same sizes as PolicyChunker."""
import collections
import re
import statistics
from typing import Optional

from contracts.rag import Chunk, ParsedDocument
from rag.chunking.common import BAD, HEAD_BREAK_MIN, LONG_PARA, SOFT_MAX, TAIL_MIN, HARD_MAX, overlap_text, split_long


def _is_heading(text, size, bold, body_size):
    short = len(text.split()) <= 14 and not re.search(r"[.:;,]$", text)
    return short and (size >= body_size * 1.15 or (bold and size >= body_size * 0.95))


class GenericChunker:
    def chunk(self, doc: ParsedDocument, extra_metadata: Optional[dict] = None) -> list[Chunk]:
        sizes = [l["size"] for p in doc.pages for b in p.blocks if b.kind == "text" for l in b.lines]
        body_size = statistics.median(sizes) if sizes else 10.0
        units, heads = [], []  # unit: dict(text, page, table, path, heading)
        for p in doc.pages:
            for b in p.blocks:
                if b.kind == "table":
                    rows = [l["t"] for l in b.lines]
                    cur, n = [], 0
                    for r in rows:  # keep a table whole when it fits, else split by rows
                        if cur and n + len(r) + 1 > SOFT_MAX:
                            units.append({"text": "\n".join(cur), "page": p.page, "table": True, "path": " > ".join(heads[-3:]), "heading": False})
                            cur, n = [], 0
                        cur.append(r)
                        n += len(r) + 1
                    if cur:
                        units.append({"text": "\n".join(cur), "page": p.page, "table": True, "path": " > ".join(heads[-3:]), "heading": False})
                    continue
                for l in b.lines:
                    t = BAD.sub(" ", l["t"]).strip()
                    if not t:
                        continue
                    if _is_heading(t, l["size"], l["bold"], body_size):
                        heads = (heads + [t])[-3:] if not heads or heads[-1] != t else heads
                        units.append({"text": t, "page": p.page, "table": False, "path": " > ".join(heads), "heading": True})
                        continue
                    for piece in (split_long(t, p.page) if len(t) > LONG_PARA else [t]):
                        units.append({"text": piece, "page": p.page, "table": False, "path": " > ".join(heads), "heading": False})
        groups, cur = [], []
        size = lambda g: sum(len(u["text"]) + 1 for u in g)
        for u in units:
            if cur and (size(cur) + len(u["text"]) + 1 > SOFT_MAX or (u["heading"] and size(cur) >= HEAD_BREAK_MIN)):
                carry = []
                while len(cur) > 1 and cur[-1]["heading"]:  # a heading never ends a chunk
                    carry.insert(0, cur.pop())
                groups.append(cur)
                cur = carry
            cur.append(u)
        if cur:
            groups.append(cur)
        merged = []
        for g in groups:  # merge short tails
            if merged and size(g) < TAIL_MIN and size(merged[-1]) + size(g) <= HARD_MAX:
                merged[-1] = merged[-1] + g
            else:
                merged.append(g)
        out, seq, prev = [], collections.Counter(), None
        for g in merged:
            core = "\n".join(u["text"] for u in g)
            ov = overlap_text(prev, g[0]) if prev else ""
            text = BAD.sub(" ", (ov + "\n" + core) if ov else core)
            page = g[0]["page"]
            seq[page] += 1
            path = next((u["path"] for u in g if u["path"]), "")
            out.append(Chunk(f"{doc.doc_id}_p{page:03d}_c{seq[page]:02d}", doc.doc_id, page, path, text,
                             {"page_end": g[-1]["page"], "overlap_chars": len(ov), "is_table": all(u["table"] for u in g), **(extra_metadata or {})}))
            prev = g
        return out
