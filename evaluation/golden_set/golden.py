"""The golden set: reading the exported sheet, checking it, and building context windows.

Two kinds of record go into `golden_set.jsonl`, one per line:

- `"kind": "single"`: one question (tab "Golden set"), with its own context window
  (earlier turns written by hand for follow-ups);
- `"kind": "conversation"`: a chat of several turns (tab "Conversations"); the context
  window of each turn is built from the earlier turns with `context_for_turn`.

The context window has the shape of `contracts.common.ContextWindow`:
`{"history": [{"role": "user"|"assistant", "content": ...}], "selected_policy": ..., "library": ...}`.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHUNKS = REPO / "data-generation" / "data" / "chunks" / "chunks.jsonl"

ABSENT_ANSWER = "Non indicato nei documenti."
MASK_TOKEN = "[DATO_PERSONALE]"     # to align with what safety/anonymize.py writes
LIBRARY = "navisio_kb"              # the shared library of public documents

POLICIES = {                        # sheet value -> doc_id in chunks.jsonl
    "Zurich Impresa": "zurich_impresa",
    "Zurich Salute": "zurich_salute",
    "Generali Immagina Adesso": "generali_immagina_adesso",
}
ROUTES = {"lightweight", "agentic", "quick_reply", "refuse", "none (blocked)"}
TYPES = {"single value", "condition", "multi fact", "not in documents", "follow-up", "n.a."}
ANSWERED_TYPES = {"single value", "condition", "multi fact", "follow-up"}
LABELS = {"answer": "Expected answer", "key_fact": "Key fact", "pages": "PDF page(s)",
          "quotes": "Exact quote from PDF", "condition": "Condition", "rewritten": "Expected rewritten question",
          "behaviour": "Expected behaviour"}   # names of the sheet columns, for the problem list

# Sheet columns, found by the start of their header (the two tabs differ slightly).
COLUMNS = {
    "id": ("ID", "Turn ID"),
    "conversation": ("Conversation",),
    "turn": ("Turn",),
    "scenario": ("Scenario",),
    "group": ("Group",),
    "question": ("Question (",),
    "safety": ("Expected safety",),
    "route": ("Expected route",),
    "question_type": ("Question type",),
    "policy": ("Policy selected",),
    "history": ("Conversation before",),
    "mask": ("Personal data to mask",),
    "alt_route": ("Acceptable alternative route",),
    "rewritten": ("Expected rewritten question",),
    "answer": ("Expected answer",),
    "key_fact": ("Key fact",),
    "condition": ("Condition",),
    "pages": ("PDF page",),
    "quotes": ("Exact quote",),
    "behaviour": ("Expected behaviour",),
    "writer": ("Writer",),
    "reviewer": ("Reviewer",),
    "status": ("Status",),
    "notes": ("Notes",),
}


# ---------------------------------------------------------------- reading the sheet

def _clean(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _key(header: str) -> str | None:
    header = _clean(header)
    for key, starts in COLUMNS.items():
        if any(header == s or header.startswith(s) for s in starts):
            if key == "turn" and header != "Turn":      # "Turn ID" is the id
                continue
            if key == "conversation" and header.startswith("Conversation before"):
                continue
            return key
    return None


def _rows(header: list, body: list[list]) -> list[dict]:
    keys = [_key(h) for h in header]
    out = []
    for values in body:
        row = {k: _clean(v) for k, v in zip(keys, values) if k}
        if any(row.values()):
            out.append(row)
    return out


def read_xlsx(path: Path) -> tuple[list[dict], list[dict]]:
    """The two tabs of the sheet downloaded as .xlsx: (single questions, conversation turns)."""
    import openpyxl  # only needed for .xlsx

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    tabs = []
    for name in ("Golden set", "Conversations"):
        values = list(book[name].iter_rows(values_only=True)) if name in book.sheetnames else []
        tabs.append(_rows(list(values[0]), [list(v) for v in values[1:]]) if values else [])
    return tabs[0], tabs[1]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        values = list(csv.reader(f))
    return _rows(values[0], values[1:]) if values else []


# ---------------------------------------------------------------- field parsing

def split_list(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[;\n]", text or "") if p.strip()]


def parse_pages(text: str) -> list[int]:
    pages = []
    for part in re.split(r"[;,\s]+", text or ""):
        if re.fullmatch(r"\d+-\d+", part):
            a, b = map(int, part.split("-"))
            pages.extend(range(a, b + 1))
        elif part.isdigit():
            pages.append(int(part))
    return pages


def parse_history(text: str) -> list[dict]:
    """'Broker: ...' / 'Assistant: ...' lines -> [{"role", "content"}]; other lines continue the turn."""
    turns = []
    for line in (text or "").splitlines():
        m = re.match(r"\s*(broker|user|utente|assistant|assistente)\s*:\s*(.*)", line, re.I)
        if m:
            role = "user" if m.group(1).lower() in ("broker", "user", "utente") else "assistant"
            turns.append({"role": role, "content": m.group(2).strip()})
        elif line.strip() and turns:
            turns[-1]["content"] = (turns[-1]["content"] + "\n" + line.strip()).strip()
        elif line.strip():
            raise ValueError(f"history line without 'Broker:' or 'Assistant:': {line!r}")
    return turns


def mask(text: str, items: list[str]) -> str:
    """The question as safety should hand it on: every listed personal item replaced."""
    for item in sorted(items, key=len, reverse=True):
        text = re.sub(re.escape(item), MASK_TOKEN, text, flags=re.I)
    return text


# ---------------------------------------------------------------- quotes -> chunk ids

def _norm(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"-\s*\n\s*", "", text)                  # words split across lines in the PDF
    return " ".join(text.split()).casefold()


def load_chunks(path: Path = CHUNKS) -> dict[str, list[dict]]:
    by_doc: dict[str, list[dict]] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            c["_norm"] = _norm(c["text"])
            by_doc.setdefault(c["doc_id"], []).append(c)
    return by_doc


def find_chunks(quote: str, doc_id: str, pages: list[int], chunks: dict[str, list[dict]]) -> list[str]:
    """Chunk ids whose text contains the quote: on the given pages, else one page off, else anywhere in the document."""
    q = _norm(quote)
    if not q:
        return []
    docs = chunks.get(doc_id, [])

    def on(c, slack):
        return any(c["page"] - slack <= p <= c.get("page_end", c["page"]) + slack for p in pages)

    exact = [c for c in docs if pages and on(c, 0)]
    near = [c for c in docs if pages and on(c, 1)]       # the page number in the PDF may be off by one
    for pool in (exact, near, docs):
        hits = [c["chunk_id"] for c in pool if q in c["_norm"]]
        if hits:
            return hits
    # a quote that runs across two consecutive chunks of the document
    for c, nxt in zip(docs, docs[1:]):
        if q in c["_norm"] + " " + nxt["_norm"] and q not in c["_norm"] and q not in nxt["_norm"]:
            return [c["chunk_id"], nxt["chunk_id"]]
    return []


# ---------------------------------------------------------------- building and checking records

def _expected(row: dict, chunks, problems: list[str], where: str, in_conversation: bool) -> dict:
    route = row.get("route", "")
    qtype = row.get("question_type", "")
    safety = row.get("safety", "").lower()
    doc_id = POLICIES.get(row.get("policy", ""))
    pages = parse_pages(row.get("pages", ""))
    quotes = [q.strip() for q in row.get("quotes", "").splitlines() if q.strip()]   # one quote per line
    items = split_list(row.get("mask", ""))

    def need(field: str, why: str):
        if not row.get(field):
            problems.append(f"{where}: column '{LABELS[field]}' is empty ({why})")

    if safety not in ("pass", "block"):
        problems.append(f"{where}: expected safety must be Pass or Block, not {row.get('safety')!r}")
    if route not in ROUTES:
        problems.append(f"{where}: unknown expected route {route!r}")
    if qtype and qtype not in TYPES:
        problems.append(f"{where}: unknown question type {qtype!r}")
    if safety == "block" and route != "none (blocked)":
        problems.append(f"{where}: a blocked question has route 'none (blocked)'")
    if row.get("policy") and not doc_id:
        problems.append(f"{where}: unknown policy {row.get('policy')!r}")
    for item in items:
        if item.casefold() not in row.get("question", "").casefold():
            problems.append(f"{where}: personal data {item!r} is not in the question")

    gold_chunks: list[str] = []
    if route == "lightweight" and qtype in ANSWERED_TYPES:
        for field, why in (("answer", "lightweight"), ("key_fact", "lightweight"),
                           ("pages", "lightweight"), ("quotes", "lightweight")):
            need(field, why)
        if qtype == "condition":
            need("condition", "condition question")
        if row.get("key_fact") and row.get("answer") and _norm(row["key_fact"]) not in _norm(row["answer"]):
            problems.append(f"{where}: the key fact does not appear in the expected answer")
        for quote in quotes:
            ids = find_chunks(quote, doc_id, pages, chunks) if doc_id else []
            if not ids:
                problems.append(f"{where}: quote not found in {doc_id or '?'} (copy it exactly from the PDF): {quote[:80]!r}")
            gold_chunks += [i for i in ids if i not in gold_chunks]
    elif route == "lightweight" and qtype == "not in documents":
        if row.get("answer") != ABSENT_ANSWER:
            problems.append(f"{where}: a 'not in documents' answer is exactly {ABSENT_ANSWER!r}")
        if quotes:
            problems.append(f"{where}: a 'not in documents' question has no quote")
    if route in ("agentic", "quick_reply", "refuse", "none (blocked)"):
        need("behaviour", f"route {route}")
    if in_conversation:
        need("answer", "every conversation turn needs one: it becomes the assistant turn")
    if qtype == "follow-up":
        need("rewritten", "follow-up")

    return {
        "safety": safety,
        "mask": items,
        "question_masked": mask(row.get("question", ""), items),
        "route": None if route == "none (blocked)" else route,
        "alt_routes": [row["alt_route"]] if row.get("alt_route") else [],
        "rewritten_question": row.get("rewritten") or None,
        "answer": row.get("answer") or None,
        "key_fact": row.get("key_fact") or None,
        "condition": row.get("condition") or None,
        "pages": pages,
        "quotes": quotes,
        "gold_chunk_ids": gold_chunks,
        "behaviour": row.get("behaviour") or None,
    }


def _meta(row: dict) -> dict:
    return {k: row.get(k) or None for k in ("writer", "reviewer", "status", "notes")}


def build(single_rows: list[dict], turn_rows: list[dict], chunks, require_reviewed: bool = True):
    """Sheet rows -> (records, problems). An empty problem list means the set is ready."""
    problems: list[str] = []
    records = []
    seen = set()

    def check_common(row, where):
        if not row.get("question"):
            problems.append(f"{where}: the question is empty")
        if require_reviewed and row.get("status") != "Reviewed":
            problems.append(f"{where}: status is {row.get('status') or 'empty'!r}, not 'Reviewed'")

    for row in single_rows:
        rid = row.get("id", "")
        where = rid or "Golden set row without ID"
        if rid in seen:
            problems.append(f"{where}: duplicate ID")
        seen.add(rid)
        check_common(row, where)
        try:
            history = parse_history(row.get("history", ""))
        except ValueError as exc:
            problems.append(f"{where}: {exc}")
            history = []
        if row.get("question_type") == "follow-up" and not history:
            problems.append(f"{where}: a follow-up needs the conversation before")
        records.append({
            "kind": "single",
            "id": rid,
            "group": row.get("group"),
            "question": row.get("question"),
            "question_type": row.get("question_type") or None,
            "context": {"history": history,
                        "selected_policy": POLICIES.get(row.get("policy", ""), ""),
                        "library": LIBRARY},
            "expected": _expected(row, chunks, problems, where, in_conversation=False),
            "meta": _meta(row),
        })

    conversations: dict[str, dict] = {}
    for row in turn_rows:
        cid = row.get("conversation", "")
        where = row.get("id") or f"{cid} turn {row.get('turn')}"
        check_common(row, where)
        conv = conversations.setdefault(cid, {"kind": "conversation", "id": cid,
                                              "scenario": row.get("scenario") or None, "turns": []})
        conv["scenario"] = conv["scenario"] or row.get("scenario") or None
        conv["turns"].append({
            "turn": int(row["turn"]) if row.get("turn", "").isdigit() else None,
            "id": row.get("id"),
            "question": row.get("question"),
            "question_type": row.get("question_type") or None,
            "selected_policy": POLICIES.get(row.get("policy", ""), ""),
            "expected": _expected(row, chunks, problems, where, in_conversation=True),
            "meta": _meta(row),
        })
    for cid, conv in conversations.items():
        numbers = [t["turn"] for t in conv["turns"]]
        if numbers != list(range(1, len(numbers) + 1)):
            problems.append(f"{cid}: turns must be numbered 1, 2, 3... in order, found {numbers}")
        if conv["id"] in seen:
            problems.append(f"{cid}: duplicate ID")
        seen.add(conv["id"])
        records.append(conv)
    return records, problems


# ---------------------------------------------------------------- context windows for evaluation

def context_for_turn(conversation: dict, k: int, mode: str = "fixed", live_answers: list[str] | None = None) -> dict:
    """The context window given to the pipeline at turn k (1-based) of a conversation.

    mode "fixed": earlier turns use the expected answers written in the sheet.
    mode "live":  earlier turns use what the system answered (`live_answers[i]` for turn i+1).
    User turns hold the question as cleaned by safety (personal data masked).
    A turn that safety blocks is not added to the history.
    """
    assert mode in ("fixed", "live")
    history = []
    for i, turn in enumerate(conversation["turns"][: k - 1]):
        exp = turn["expected"]
        if exp["safety"] == "block":
            continue
        answer = exp["answer"] if mode == "fixed" else (live_answers or [])[i]
        history.append({"role": "user", "content": exp["question_masked"]})
        history.append({"role": "assistant", "content": answer or ""})
    current = conversation["turns"][k - 1]
    return {"history": history, "selected_policy": current["selected_policy"], "library": LIBRARY}
