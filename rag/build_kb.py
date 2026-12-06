"""Seed the knowledge base: python -m rag.build_kb [--raw DIR]

Parses and chunks the seeded policy PDFs, embeds the chunks and rewrites rag/store_data/base/.
Zurich Impresa is NOT seeded: it is the held-out test document of the data build and is used to test the RAG
(its PDF is tracked in git so the private-library upload can be tried with it).
Allianz Periodical4Life and Italiana R&I+ are not seeded either: they have no chunker configuration."""
import argparse
import hashlib
import shutil
import time
from pathlib import Path

from rag import steps as ingest
from rag.kb import KnowledgeBase

SEEDED = {  # doc_id -> PDF file name in the raw folder
    "zurich_salute": "ZURICH-Zurich_Salute-SET_INFORMATIVO-ad05f1.pdf",
    "generali_immagina_adesso": "Generali-Immagina_Adesso-SET_INFORMATIVO-29a54c.pdf",
}
SHA256 = {  # the exact editions the knowledge base was built and tested on (also in data-generation/data/logs/env.json)
    "ZURICH-Zurich_Salute-SET_INFORMATIVO-ad05f1.pdf": "dbf92f2113f490930c2aeee7e6617682659a765a4b7bc93e02b2df3c27f68e74",
    "Generali-Immagina_Adesso-SET_INFORMATIVO-29a54c.pdf": "4b406ea45fda6eef4e6443830361eb5f50201af0f4fdedafcb5f02bce666cda5",
}
DEFAULT_RAW = Path(__file__).resolve().parents[1] / "data-generation" / "data" / "raw"


def verify_raw(raw: Path = DEFAULT_RAW) -> None:
    """Exit with a clear message if a seeded PDF is missing or is not the pinned edition."""
    for fname in SEEDED.values():
        path = raw / fname
        if not path.is_file():
            raise SystemExit(f"{path} is missing. The two seeded PDFs are tracked in git: run `git checkout -- {path}`.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256[fname]:
            raise SystemExit(f"{path} is not the pinned edition (sha256 mismatch): the chunks and the tests would change.")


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
    raw = ap.parse_args().raw
    verify_raw(raw)
    build(raw)
