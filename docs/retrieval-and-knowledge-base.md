# Retrieval and knowledge base (`rag/`)

Shared library used by `lightweight` (and later `agentic`). It imports no system. Design decisions and deviations: [rag-implementation-plan.md](rag-implementation-plan.md). Tests: `rag/tests/` (fake embedder; `-m slow` loads the real one).

## Pieces

| Step | Module | What it does |
|---|---|---|
| Parse | `rag/parsing/pdf.py` | PyMuPDF. Text blocks with font size and bold flag in reading order, tables as rows, repeated headers and footers removed. **PDF only**, at most 20 MB and 200 pages. Other types raise `UnsupportedDocument`. |
| Chunk | `rag/chunking/policy.py` | `PolicyChunker`: port of the data build's chunker, tuned for the seeded policies. |
| | `rag/chunking/generic.py` | `GenericChunker` for attachments: headings from font size/bold, paragraphs packed to about 1,500 characters (hard cap 1,800) with a sentence overlap. Chosen by an explicit parameter, never guessed. |
| Embed | `rag/embedding/bge.py` | `BAAI/bge-m3`, pinned revision, 1,024 dimensions, no prefixes, lazy in-process singleton. `RAG_EMBEDDER=fake` selects a toy embedder for tests. |
| Store | `rag/store/numpy_store.py` | Exact cosine search over a numpy matrix. Two layers under `rag/store_data/`: `base/` (seeded policies, read-only at runtime) and `attachments/` (per owner). Each layer is `chunks.jsonl` + `vectors.npy` + `meta.json` (embedder, revision, dimension, schema); loading refuses a mismatch. Writes go to temp files, then `os.replace`. Single process assumed. |
| Compose | `rag/steps.py`, `rag/kb.py` | `parse`, `chunk`, `embed_chunks`, `add_chunks`, `delete_document`, `ingest` (no safety gate), `default_kb()` (process-wide KB, keyed by `RAG_STORE_DIR` and `RAG_EMBEDDER`). |
| Retrieve | `rag/retrieval.py` | `retrieve` and `gather` (below). |

A chunk (`contracts/rag.py`) has `chunk_id` = `{doc_id}_p{page:03d}_c{n:02d}`, `doc_id`, `page`, `section_path`, `text` and `metadata` (insurer, product, owner, ...). Ids are deterministic.

## The knowledge base

- Seeded policies (`SEEDED` in `rag/build_kb.py`): **Zurich Salute** (164 chunks) and **Generali Immagina Adesso** (319 chunks). Allianz and Italiana R&I+ have no chunker configuration and are not seeded. **Zurich Impresa is deliberately left out** of the knowledge base: it is the held-out test document of the data build. Its PDF is tracked in `data-generation/data/raw/` only so that anyone can try the private-library upload with it.
- Build: `python -m rag.build_kb` (reads the two seeded PDFs under `data-generation/data/raw/`, which are tracked in git and checked against their sha256; downloads bge-m3 the first time; about 2.5 minutes on a laptop). Rebuild only if the chunker or the embedder changes.
- Without a built KB, retrieval raises `KnowledgeBaseMissing`; the API answers 503 with the Italian "service unavailable" message, and `warmup()` only logs a warning at start-up.
- Toy store for wiring tests: `RAG_EMBEDDER=fake RAG_STORE_DIR=/tmp/navisio-store python -m rag.build_kb` (the same two variables must be set when starting the server). Retrieved passages are meaningless then.
- Memory: bge-m3 needs several GB of RAM; it is loaded once per process.

## Retrieval

`retrieve(query, scope, k=5)` is the only retrieval entry point and accepts any query string:

- **Round 1**: the private library of `scope.owner` (the user). Empty when there are none.
- **Round 2**: the seeded KB: all seeded policies, or only `scope.policy` (the `policyId` the broker chose in the public library) when it is set. An unknown policy id finds nothing.
- k = 5 per round. **No score threshold; both rounds always run**, so a lightweight request always gets up to 5 passages whatever their relevance.
- Result `Retrieval(attachment_hits, kb_hits)`; a `Hit` has `chunk_id`, `doc_id`, `score`, `page`, `section_path`, `text`, `step`.
- Documents of other owners are never searched. Seeded policies have no owner and are visible to everyone.

`gather(question, decide, scope, max_extra=2)` is the "stage 2" loop: stage 1 retrieves for the question, then `decide(question, hits_so_far)` (injected; the answer-writer model will be the real decider) may ask for up to 2 extra queries. It stops when `need_more` is false, a query repeats, or a query finds nothing new. Hits are deduplicated by `chunk_id` with a `step` field (0 = stage 1). **Today `decide` is a stub that never asks for more**, so only stage 1 runs.

## How lightweight uses it (`lightweight/src/run.py`)

1. `gather(question, decide, Scope(owner=user_id, policy=selected_policy))` with the original question text.
2. Sources = attachment hits then KB hits, ids prefixed `att:` and `kb:`, `Source.text` = the chunk text.
3. The answer text is a **placeholder**: `[lightweight stub] answer writer not implemented yet (N passages retrieved)`.

## Private library

`pipeline/library.py`, called by `POST /library` (the chat's ＋ button and the Private library view use the same endpoint): the PDF is checked (magic bytes, 10 MB), parsed, chunked (`generic`) with `owner`, `filename`, `pages` and `uploaded_at` in each chunk's metadata, and the chunks go through `safety.run_chunks`. **One passage that is unsafe or has no verdict rejects the whole document** and nothing is stored; the broker is told how many passages failed. Otherwise the chunks are embedded and stored. The document id is `att_` + sha256 of owner and bytes: the same file of the same user is not ingested twice. Deleting removes the document's chunks. A PDF with no selectable text (a scan) is refused; there is no OCR.

Limits: the ingestion runs inside the request under the API's global lock, so a long upload delays every answer (and can exceed the UI server's 140 s timeout); see [known-issues.md](known-issues.md). With the safety **stub** every passage passes, so the rejection path is only exercised by tests.

## Measured quality, and how far to trust it

On the 792 answerable train and validation QA questions whose gold chunk is in the two seeded policies (both searched, k = 5): gold chunk in the top 5 for 782 (98.7%): single_value 98.2%, conditional 99.2%, multi_fact 99.3%. 11 questions had their top-1 hit in the wrong policy (typos in the product name, generic wording).

**This is optimistic.** The data build kept only questions whose gold chunk passed this same bge top-5 check, so the figure measures consistency with the build, not quality on real broker questions. There is no retrieval evaluation on human-written questions.

## Known limitations

See [known-issues.md](known-issues.md): retrieval ignores the conversation (follow-up questions are not rewritten), has no relevance threshold, the generic chunker is untested on real documents, and the KB is not reproducible from git alone.
