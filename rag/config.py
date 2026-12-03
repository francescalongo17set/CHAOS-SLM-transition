"""Settings of the RAG module. Embedding settings are the ones frozen at stage 6 of the data build
(data-generation/data/index/retrieval_config.json, 10 Nov 2026: bge-m3 beats e5 on pilot hit@5)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STORE_DIR = Path(os.environ.get("RAG_STORE_DIR", ROOT / "store_data"))  # git-ignored
K = 5
SCHEMA_VERSION = 1

EMBEDDER = {
    "name": "bge-m3",
    "model": "BAAI/bge-m3",
    "revision": "5617a9f61b028005a4858fdac845db406aefb181",
    "dim": 1024,
    "max_seq_length": 1024,
    "passage_prefix": "",
    "query_prefix": "",
}
