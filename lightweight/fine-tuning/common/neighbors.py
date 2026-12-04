"""Neighbour chunks: add the chunks next to the retrieved ones (Lightweight retrieval).

Why: when retrieval misses part of the evidence, the missing chunk is almost always the
one just before or after a retrieved chunk (66 of the 70 missing gold chunks on the test
set). Answers that span a chunk boundary (multi-fact questions) need both halves.

How it works:
1. `expand`: each of the first `k` retrieved chunks brings its previous and next chunk in
   the same document (document order: page, then character offset). A neighbour already in
   the evidence is not repeated. Each chunk keeps its place: [previous, retrieved, next],
   groups in retrieval rank order, so the text reads continuously.
2. `trim_to_fit`: neighbours are dropped, last added first, until the prompt fits the
   token budget. Retrieved chunks are never dropped. Priority of the neighbours: rank 1
   next, rank 1 previous, rank 2 next, ...

Used by `build_neighbors.py` (evaluation inputs), `qwen/eval_qwen.py` (exact token count)
and, later, the pipeline (`lightweight/src/run.py`). Stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parents[2] / "data-generation" / "data" / "chunks" / "chunks.jsonl"


def load_corpus(path: Path = CORPUS) -> dict:
    """All chunks by id, and each document's chunk ids in reading order."""
    chunks: dict[str, dict] = {}
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                c = json.loads(line)
                chunks[c["chunk_id"]] = c
    order: dict[str, list[str]] = {}
    for cid, c in chunks.items():
        order.setdefault(c["doc_id"], []).append(cid)
    position = {}
    for doc, ids in order.items():
        ids.sort(key=lambda i: (chunks[i]["page"], chunks[i]["char_start"]))
        for n, cid in enumerate(ids):
            position[cid] = (doc, n)
    return {"chunks": chunks, "order": order, "position": position}


def neighbours(chunk_id: str, corpus: dict) -> tuple[str | None, str | None]:
    """(previous, next) chunk id in the same document, None at the edges."""
    if chunk_id not in corpus["position"]:
        return None, None
    doc, n = corpus["position"][chunk_id]
    ids = corpus["order"][doc]
    return (ids[n - 1] if n > 0 else None), (ids[n + 1] if n + 1 < len(ids) else None)


def _evidence_block(chunk: dict, rank: int | None) -> dict:
    keep = ("chunk_id", "section_path", "page", "text")
    block = {k: chunk.get(k) for k in keep}
    block["rank"] = rank  # None for a neighbour
    return block


def expand(evidence: list[dict], corpus: dict, k: int = 5) -> tuple[list[dict], list[str]]:
    """Retrieved evidence + neighbours of the first k chunks.

    Returns the evidence in prompt order and the added neighbour ids in priority order
    (the order in which `trim_to_fit` keeps them).
    """
    retrieved = [str(c["chunk_id"]) for c in evidence]
    taken = set(retrieved)
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    added: list[str] = []
    for cid in retrieved[:k]:
        prev_id, next_id = neighbours(cid, corpus)
        for nid, side in ((next_id, after), (prev_id, before)):
            if nid and nid not in taken:
                side[cid] = nid
                taken.add(nid)
                added.append(nid)
    out: list[dict] = []
    for c in evidence:
        cid = str(c["chunk_id"])
        if cid in before:
            out.append(_evidence_block(corpus["chunks"][before[cid]], None))
        out.append(dict(c))
        if cid in after:
            out.append(_evidence_block(corpus["chunks"][after[cid]], None))
    return out, added


def trim_to_fit(evidence: list[dict], added: list[str], fits: Callable[[list[dict]], bool]) -> tuple[list[dict], list[str]]:
    """Drop neighbours, last added first, until `fits(evidence)` is true.

    `fits` gets the evidence list and says whether the prompt built from it fits the model
    context (exact token count in `eval_qwen.py`). Retrieved chunks are never dropped.
    Returns the kept evidence and the kept neighbour ids.
    """
    kept = list(added)
    current = list(evidence)
    while kept and not fits(current):
        drop = kept.pop()
        current = [c for c in current if str(c["chunk_id"]) != drop]
    return current, kept
