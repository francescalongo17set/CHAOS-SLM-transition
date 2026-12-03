"""PDF parser (PyMuPDF): text blocks with font size and bold flag, in reading order, tables as rows,
repeating headers/footers removed. Port of data-generation/data/code/extract.py; the logic is unchanged,
only its input (bytes instead of a fixed file) and output (ParsedDocument instead of jsonl files) differ.
PyMuPDF is an optional dependency, imported on first use."""
import collections
import re
import unicodedata

from contracts.rag import Block, Page, ParsedDocument
from rag.parsing.base import UnsupportedDocument

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 200
BAD = re.compile("[  \u0085]")
BULLET = re.compile(r"^\s*(?:[•\-–▪●○◦■□]|\(?[a-z0-9]{1,2}[\)\.]\s|\d+(?:\.\d+)*\s)")
PAGENUM = re.compile(r"(?:\bpag(?:ina|\.)?\s*\d+\s*(?:di|/)\s*\d*|^\s*\d+\s+di\s+\d+|^\s*-?\s*\d{1,3}\s*-?\s*$)", re.I)
MARGIN = 0.08


def norm(s):
    s = unicodedata.normalize("NFC", BAD.sub(" ", s))
    s = s.replace("­", "").replace("\t", " ").replace("\xa0", " ")
    return re.sub(r" {2,}", " ", s).strip()


def digits_off(s):
    return re.sub(r"\d+", "#", norm(s).lower())


def page_lines(page):
    """Return text blocks: dict(bbox, lines=[(text,size,bold)], size, bold)."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0:
            continue
        lines = []
        for l in b["lines"]:
            txt = "".join(s["text"] for s in l["spans"])
            if not txt.strip():
                continue
            sizes = [s["size"] for s in l["spans"] if s["text"].strip()]
            bold = [bool(s["flags"] & 16) or "bold" in s["font"].lower() for s in l["spans"] if s["text"].strip()]
            lines.append((txt, max(sizes), sum(bold) / len(bold) > 0.6, tuple(round(x, 1) for x in l["bbox"])))
        if lines:
            out.append({"bbox": b["bbox"], "lines": lines, "kind": "text"})
    return out


def order_blocks(blocks, W):
    """Reading order; two columns detected from narrow blocks on both sides."""
    narrow = [b for b in blocks if (b["bbox"][2] - b["bbox"][0]) < 0.55 * W]
    left = [b for b in narrow if b["bbox"][2] <= 0.56 * W]
    right = [b for b in narrow if b["bbox"][0] >= 0.44 * W]
    overlap = sum(1 for a in left for c in right if min(a["bbox"][3], c["bbox"][3]) - max(a["bbox"][1], c["bbox"][1]) > 5)
    if len(left) >= 3 and len(right) >= 3 and overlap >= 3:
        full = sorted([b for b in blocks if b not in left and b not in right], key=lambda b: b["bbox"][1])
        def key(b):
            if b in left or b in right:
                k = sum(1 for f in full if f["bbox"][1] < b["bbox"][1])
                return (2 * k - 1, 1 if b in left else 2, b["bbox"][1])
            return (2 * full.index(b), 0, b["bbox"][1])
        for b in blocks:
            b["two_col"] = b in left or b in right
        return sorted(blocks, key=key), True
    return sorted(blocks, key=lambda b: (round(b["bbox"][1] / 3), b["bbox"][0])), False


def merge_lines(lines):
    """Join lines of a paragraph; keep list items and heading-like lines apart; join hyphen breaks.
    Returns list of dict(t, size, bold)."""
    out = []
    prev_short = False
    for txt, size, bold, _bb in lines:
        t = norm(txt)
        if not t:
            continue
        starts_new = prev_short and t[:1].isupper()
        prev_short = len(t.split()) <= 8 and not re.search(r"[.;:,]$", t)
        if out and not BULLET.match(t) and not starts_new:
            prev = out[-1]
            same_style = prev["bold"] == bold and abs(prev["size"] - size) < 1.0
            if same_style:
                if re.search(r"[A-Za-zÀ-ÿ]-$", prev["t"]) and t[:1].islower():
                    prev["t"] = prev["t"][:-1] + t
                    continue
                if not re.search(r"[:;]$", prev["t"]) or t[:1].islower():
                    prev["t"] += " " + t
                    continue
        out.append({"t": t, "size": round(size, 1), "bold": bold})
    return out


def extract_doc(doc_id, d):
    toc = d.get_toc()
    pages = []
    for pn, page in enumerate(d, 1):
        W, H = page.rect.width, page.rect.height
        blocks = page_lines(page)
        tables = []
        try:
            for t in page.find_tables().tables:
                ys = [(r.bbox[1], r.bbox[3]) for r in t.rows]
                xs = []
                for c in t.cells:
                    if c is not None and not any(abs(c[0] - x) < 4 for x in xs):
                        xs.append(c[0])
                xs.sort()
                grid = collections.defaultdict(list)
                for blk in blocks:
                    for ln in blk["lines"]:
                        bb = ln[3]
                        cy = (bb[1] + bb[3]) / 2
                        if not (t.bbox[0] - 2 <= (bb[0] + bb[2]) / 2 <= t.bbox[2] + 2 and t.bbox[1] - 2 <= cy <= t.bbox[3] + 2):
                            continue
                        ri = next((i for i, (y0, y1) in enumerate(ys) if y0 - 1 <= cy <= y1 + 1), None)
                        if ri is None:
                            continue
                        ci = max([i for i, x in enumerate(xs) if x <= bb[0] + 3] or [0])
                        grid[(ri, ci)].append((bb[1], bb[0], norm(ln[0])))
                rows = []
                for ri in range(len(ys)):
                    row = [" ".join(g[2] for g in sorted(grid.get((ri, ci), []))) for ci in range(len(xs))]
                    if any(row):
                        rows.append(row)
                if len(rows) >= 2 and len(xs) >= 2:
                    tables.append((t.bbox, rows))
        except Exception:
            pass
        kept = []
        for b in blocks:
            cx, cy = (b["bbox"][0] + b["bbox"][2]) / 2, (b["bbox"][1] + b["bbox"][3]) / 2
            if any(t[0][0] - 2 <= cx <= t[0][2] + 2 and t[0][1] - 2 <= cy <= t[0][3] + 2 for t in tables):
                continue
            kept.append(b)
        for bbox, rows in tables:
            kept.append({"bbox": bbox, "kind": "table", "rows": rows,
                         "lines": [(" | ".join(c for c in r), 9.0, False, tuple(bbox)) for r in rows]})
        ordered, two_col = order_blocks(kept, W)
        pages.append({"doc_id": doc_id, "page": pn, "W": W, "H": H, "blocks": ordered, "two_col": two_col, "n_tables": len(tables)})
    return pages, toc


def strip_margins(pages):
    """Remove repeating header/footer lines and page-number lines in the top/bottom 8%."""
    n = len(pages)
    cnt = collections.Counter()
    for p in pages:
        seen = set()
        for b in p["blocks"]:
            for txt, sz, bd, bb in b["lines"]:
                if bb[1] < MARGIN * p["H"] or bb[3] > (1 - MARGIN) * p["H"]:
                    seen.add(digits_off(txt))
        cnt.update(seen)
    repeated = {k for k, v in cnt.items() if v >= max(2, min(0.30 * n, 10)) and k}  # max(2, ..): short attachments keep their titles (not in the data build)
    removed = collections.Counter()
    for p in pages:
        for b in p["blocks"]:
            if b["kind"] == "table":
                continue
            keep = []
            for ln in b["lines"]:
                txt, sz, bd, bb = ln
                inmargin = bb[1] < MARGIN * p["H"] or bb[3] > (1 - MARGIN) * p["H"]
                k = digits_off(txt)
                if inmargin and (k in repeated or PAGENUM.search(norm(txt))):
                    removed[k] += 1
                    continue
                keep.append(ln)
            b["lines"] = keep
        p["blocks"] = [b for b in p["blocks"] if b["lines"]]
    return removed


def finalize(p):
    blocks = []
    for b in p["blocks"]:
        if b["kind"] == "table":
            ls = [{"t": " | ".join(r), "size": 9.0, "bold": False} for r in b["rows"]]
        else:
            ls = merge_lines(b["lines"])
        if not ls:
            continue
        blocks.append({"kind": b["kind"], "lines": ls})
    return Page(p["page"], [Block(b["kind"], b["lines"]) for b in blocks])




def _pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz  # older PyMuPDF
        return fitz


class PdfParser:
    def parse(self, data: bytes, doc_id: str) -> ParsedDocument:
        if len(data) > MAX_BYTES:
            raise UnsupportedDocument(f"file larger than {MAX_BYTES // 2**20} MB")
        if not data.startswith(b"%PDF"):
            raise UnsupportedDocument("unsupported file type: only PDF is accepted")
        fitz = _pymupdf()
        try:
            d = fitz.open(stream=data, filetype="pdf")
        except Exception as e:
            raise UnsupportedDocument(f"unreadable PDF: {e}") from e
        if len(d) > MAX_PAGES:
            raise UnsupportedDocument(f"more than {MAX_PAGES} pages")
        pages, toc = extract_doc(doc_id, d)
        strip_margins(pages)
        return ParsedDocument(doc_id, [finalize(p) for p in pages], toc)
