"""Seed the knowledge base: python -m rag.build_kb [--raw DIR]

Parses and chunks the seeded policy PDFs, embeds the chunks and rewrites rag/store_data/base/.
Zurich Impresa is NOT seeded: it is the held-out test document of the data build and is used to test the RAG.
Allianz Periodical4Life and Italiana R&I+ are not seeded either: they have no chunker configuration."""
import argparse
import shutil
import time
from pathlib import Path

from rag import steps as ingest
from rag.kb import KnowledgeBase

SEEDED = {  # doc_id -> PDF file name in the raw folder
    "zurich_salute": "ZURICH-Zurich_Salute-SET_INFORMATIVO-ad05f1.pdf",
    "generali_immagina_adesso": "Generali-Immagina_Adesso-SET_INFORMATIVO-29a54c.pdf",
}
DEFAULT_RAW = Path(__file__).resolve().parents[1] / "data-generation" / "data" / "raw"


def build(raw: Path = DEFAULT_RAW, kb: KnowledgeBase = None) -> dict:
    from rag.kb import default_kb
    kb = kb or default_kb()
    shutil.rmtree(kb.base.dir, ignore_errors=True)
    kb.base.chunks, kb.base.vectors = [], kb.base.vectors[:0]
    counts = {}
    for doc_id, fname in SEEDED.items():
        t = time.time()
        doc = ingest.parse((raw / fname).read_bytes(), doc_id)
        chunks = ingest.chunk(doc, "policy")
        ingest.add_chunks(chunks, "base", kb)
        counts[doc_id] = len(chunks)
        print(f"{doc_id}: {len(chunks)} chunks ({time.time() - t:.0f} s)", flush=True)
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    build(ap.parse_args().raw)
