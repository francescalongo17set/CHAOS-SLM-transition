"""The policy list for the UI, read from the seeded knowledge base: one policy per document, one clause per chunk.

Clause ids are chunk ids, so a source returned with an answer opens the exact passage in the document reader."""
import rag

TITLES = {"zurich_salute": "Zurich Salute", "generali_immagina_adesso": "Generali Immagina Adesso"}


def list_policies() -> list[dict]:
    chunks = rag.default_kb().base.chunks
    docs: dict[str, list] = {}
    for c in chunks:
        docs.setdefault(c.doc_id, []).append(c)
    out = []
    for doc_id, cs in sorted(docs.items()):
        title = TITLES.get(doc_id, doc_id.replace("_", " ").title())
        sections = [{"id": c.chunk_id, "title": c.section_path or f"Pagina {c.page}", "text": c.text} for c in cs]
        out.append({"id": doc_id, "title": title, "edition": "Set informativo", "pages": max(c.page for c in cs),
                    "documents": [{"id": doc_id, "title": title, "page": cs[0].page, "sections": sections}]})
    return out
