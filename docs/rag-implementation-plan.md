# RAG module: implementation plan

Branch: `feature/rag-module` (from `main`). Status: implemented (steps 1 to 10 of the work order). See "Deviations from the plan" at the end.

> **Update, 6 Dec 2026.** `safety.run.run_chunks` is no longer a pass-through stub: `feat/safety-check` was merged (PR #40) and screens every chunk; mentions below of a stub or of an unmerged safety branch are historical.
>
> **Update, 4 Dec 2026.** Superseded in three points by the private library work: attachments are now owned by the user (`ContextWindow.user_id`, which replaced `session_id`; the `attachments` field is gone), they enter through `POST /library` (`pipeline/library.py`, which rejects the whole PDF when one passage fails the safety check), and `Scope.policy` narrows round 2 to the policy chosen in the public library. Current behaviour: [retrieval-and-knowledge-base.md](retrieval-and-knowledge-base.md).

## Goal

Extract the RAG pipeline used to build the synthetic data (`data-generation/data/code/`: `extract.py`, `chunk.py`, `embed.py`, `retrieve.py`) into a reusable top-level module `rag/` that both the lightweight and agentic paths can use. The mockup wires only `lightweight`.

## Decisions

| # | Decision |
|---|---|
| Location | Top-level `rag/`. Types in `contracts/rag.py`. `rag` imports no system. The AST test in `pipeline/tests/test_pipeline.py` gets a "shared libraries" set (`rag`) that systems may import. |
| Steps | Parse, chunk, embed, store are separate protocols. No step knows its neighbours. Only `retrieval.py`, `ingest` and `build_kb.py` compose them. No hook framework: whoever composes puts safety (or anything else) between steps. |
| Parser | PDF only (PyMuPDF), at most 20 MB and 200 pages, output is an in-memory `ParsedDocument`. Other types return an "unsupported type" note. |
| Chunkers | `PolicyChunker` (port of `extract.py` + `chunk.py`, near verbatim) for the known policies; `GenericChunker` (paragraph/heading boundaries, ~1500 chars, same overlap) for attachments. Chosen by an explicit parameter. |
| Chunk | Fixed fields `chunk_id`, `doc_id`, `page`, `section_path`, `text`, plus `metadata: dict` (insurer, product, branch, pool, is_table, owner...). Deterministic ids `{doc_id}_p{page}_c{n}`. |
| Embedder | bge-m3, pinned revision, prefixes and k from the frozen `retrieval_config.json` copied into `rag/config.py`. Lazy in-process singleton. `FakeEmbedder` for tests (`RAG_EMBEDDER=fake`). The HTTP `retrieval_server.py` stays a data-generation tool. |
| Store | `VectorStore` protocol: `add`, `search(query_vec, k, filter)`, `delete(doc_id)`. Mockup backend: numpy, exact cosine. Two layers under `rag/store/` (git-ignored): `base/` (seeded policies, read-only at runtime) and `attachments/`. Each layer is `chunks.jsonl` + `vectors.npy` + `meta.json` (embedder name, revision, dim, schema version; load refuses a mismatch). Writes go to temp files then `os.replace`. Single process assumed. Attachments persist until `delete(doc_id)`, no expiry. |
| Attachments | `ContextWindow.attachments: list[Attachment]`. `doc_id` = content hash (re-attaching is a no-op; a retry after a failed check works). Chunks carry `metadata.owner`; search is owner-scoped. Seeded policies have no owner and are visible to all. |
| Safety | New per-chunk contract in `contracts/safety.py`: `ChunkSafetyIn(chunks)`, `ChunkSafetyOut(results: list[ChunkVerdict])`, verdict = `chunk_id`, `safe`, `status_code`. Pass-through stub `safety.run.run_chunks`, example in `contracts/examples/`. Unsafe chunks are dropped, the rest are inserted; the user is told the document was partly ingested. |
| Pipeline | `pipeline.run(question, context)` keeps its signature. Before the question is processed: parse, chunk, `safety.run_chunks`, embed, store. Ingestion failures are returned as a note and never block the question. |
| Retrieval, stage 1 | `retrieve(query, scope)` is the only retrieval entry point and accepts any query string. Round 1 searches the session's attachments, round 2 searches the seeded KB (all seeded policies; `selected_policy` is ignored for the mockup). k = 5 per round, no thresholds, both rounds always run. Result: `Retrieval(attachment_hits, kb_hits)`. No attachment (or blocked) means `attachment_hits` is empty. |
| Retrieval, stage 2 | `gather(question, decide, scope, max_extra=2)`. `decide(question, hits_so_far) -> Decision(need_more, query)` is injected, so `rag` never runs a model. The writer SLM is the real decider later (stub for now). Each extra query runs the same two-round retrieval. Stops on: `need_more` false, repeated query (case-insensitive, trimmed), no new chunk, or 2 extra rounds. Hits are deduped by `chunk_id`, first-seen order, with a `step` field (0 = stage 1). The trace `(step, query, n_new_hits)` goes to the log only. |
| Lightweight | `lightweight/src/run.py` calls `gather` with a stub `decide` that never asks for more. `Answer.sources` = attachment hits then KB hits, each ordered by step, ids prefixed `att:` and `kb:`, `Source.text` = chunk text. The answer writer stays a stub. No change to `Answer` or `LightweightOut`. |
| Agentic | Untouched. It can call the same API later. |
| Seeding | `python -m rag.build_kb` parses and chunks Zurich Salute and Generali Immagina Adesso from `data-generation/data/raw/` into `base/`. **Zurich Impresa is left out: it is the held-out test document** (its PDF is tracked so the upload can be tried with it). Allianz and Italiana R&I+ have no chunker config and are not seeded. `pipeline.run` fails with a clear message if the store is missing. |
| data-generation | Untouched (historical, reproducible build). |
| Dependencies | `rag` core needs only numpy. PyMuPDF and sentence-transformers are lazy imports behind an optional `rag` extra in `pyproject.toml`. CI keeps installing `pytest` (+ numpy). |

## Layout

```
rag/
  __init__.py        public API: parse, chunk, embed_chunks, embed_query, retrieve, gather, ingest
  config.py          model name/revision/prefixes, k, paths
  parsing/           base.py (Parser protocol), pdf.py (PyMuPDF)
  chunking/          base.py (Chunker protocol), policy.py (ported chunk.py), generic.py
  embedding/         base.py (Embedder protocol), bge.py, fake.py
  store/             base.py (VectorStore protocol), numpy_store.py (two layers, atomic writes)
  retrieval.py       retrieve() and gather()
  build_kb.py        seeds base/
  tests/
contracts/rag.py     Chunk, ParsedDocument, Hit, Retrieval, Attachment, Decision
```

Each step folder depends only on `contracts/rag.py` and `config.py`, never on a sibling step.

## Work order (small commits)

1. Docs: "shared libraries: `rag/`" in `docs/pipeline.md`, `README.md`, `CONTRIBUTING.md`; this plan.
2. `contracts/rag.py`, `ContextWindow.attachments`, chunk-safety contract and example, `rag` in the AST test's shared set.
3. `store/` (protocol, numpy two-layer backend) with tests.
4. `embedding/` (protocol, `FakeEmbedder`, bge-m3) with tests.
5. `parsing/pdf.py` with tests (generated PDF fixture, limits, unsupported type).
6. `chunking/`: port `PolicyChunker`, add `GenericChunker`, tests; parity test (marked `slow`).
7. `retrieval.py`: `retrieve`, `gather`, tests (owner scoping, two rounds, every stop rule).
8. `ingest` and `safety.run.run_chunks` stub.
9. Pipeline and lightweight wiring, integration test with a generated PDF attachment.
10. `build_kb.py`, `.gitignore` for `rag/store/`, `pyproject.toml` extra.

## Tests

- CI (default): fake embedder, each step alone, store add/delete/reload and model-mismatch refusal, owner scoping, both retrieval rounds, `gather` stop rules with a scripted `decide`, import rule, `pipeline.run` with a generated PDF and the stub safety (sources prefixed `att:` and `kb:`).
- `slow` marker (skipped by default): real bge-m3 retrieval, and the chunker parity test, which reproduces the 1,019 chunks of `data-generation/data/chunks/chunks.jsonl` from the three PDFs (skipped when a PDF is absent; the three are now tracked, Allianz and Italiana R&I+ are not). Parity runs on all three PDFs because it only checks the chunker; Zurich Impresa is excluded from the KB, not from this check.

## Open points and risks

- **Other owners.** The `ContextWindow.attachments` field and `run_chunks` change contracts used by the safety and pipeline owners (CONTRIBUTING rule 2): tell them. `origin/feat/safety-check` rewrites most of `safety/` and is not merged, so `run_chunks` may need reconciling when it lands.
- **`selected_policy` is ignored** in retrieval for the mockup. Narrowing round 2 to the selected policy, or widening when the best score is low, is a possible follow-up once there is a threshold worth tuning.
- **Stage 2 is stubbed.** The real `decide` (prompt, model) belongs to the answer-writer work.
- **Generic chunker quality** is untested on real user documents; the policy chunker's heading heuristics do not carry over.
- **Memory.** bge-m3 needs several GB of RAM; the singleton is loaded once per process.

## Deviations from the plan (found while implementing)

- **Store directory:** `rag/store_data/` (git-ignored), not `rag/store/`, because `rag/store/` is the package holding the store code.
- **Attachment `doc_id`** hashes the owner together with the content (`att_` + sha256 of owner and bytes, 16 hex). A pure content hash made two owners attaching the same file collide on `chunk_id` and overwrite each other. Same owner and file is still a no-op.
- **`ContextWindow.session_id`** was added next to `attachments`: owner scoping needs an id. An attachment with an empty `session_id` is ignored with a note.
- **Module names:** the ingestion steps live in `rag/steps.py` (a module called `ingest` would be shadowed by the `rag.ingest()` function). `rag.ingest()` is the ungated convenience wrapper; the pipeline composes the steps itself to put the safety check in between (`pipeline/attachments.py`).
- **Parser:** margin stripping needs a line to repeat on at least 2 pages (`max(2, ...)`). The data build's rule (`min(0.30 * pages, 10)`) deleted the title of a one-page document. Parity on the three policy PDFs is unchanged (verified).
- **CI** installs `pymupdf` as well as `pytest` and `numpy`, so the parser and attachment tests run there. The real model and the parity tests stay `slow`.
- **`gather`** also takes `k`, and returns `(Retrieval, trace)`; the trace is logged and not part of `Answer`.
- **`KnowledgeBaseMissing`** is raised by `retrieve` (so by the lightweight path only) when `base/` is empty. Attachment ingestion does not need the base.

## Follow-ups (not in this PR)

- **Rewritten question.** The SLM rewrites the user question into a standalone one, and the answer writer and the RAG should receive that, not the original. `OrchestratorOut` has no field for it yet: add `rewritten_question: Optional[str]`, and have `pipeline/run.py` pass `rewritten_question or question` to the branch systems (verification keeps the original). `rag/` needs no change, since `retrieve` and `gather` accept any query. Open point for the safety owner: whether the rewritten text needs its own check.
- **Real stage 2:** the writer SLM's `decide` (prompt, model) replaces the stub in `lightweight/src/run.py`.
- **`selected_policy`** narrowing of round 2, once there is a score threshold worth tuning.

## Check on the real knowledge base (3 Dec 2026)

Built with `python -m rag.build_kb` (bge-m3, 164 Zurich Salute and 319 Generali chunks, about 2.5 minutes on a laptop). Retrieval was run on the 792 answerable train and validation QA questions whose gold chunks belong to the two seeded policies, searching both policies, k = 5:

| Question type | Gold chunk in top 5 |
|---|---|
| single_value | 390 / 397 (98.2%) |
| conditional | 243 / 245 (99.2%) |
| multi_fact | 149 / 150 (99.3%) |
| all | 782 / 792 (98.7%) |

- **Read with care:** the data build kept only questions whose gold chunk passed this same bge top-5 check, so the figure measures consistency with the build, not quality on real broker questions.
- 11 of the 792 had their top-1 hit in the wrong policy. The misses seen were typos in the product name ("Slaute", "Zurch") or generic wording. This supports the `selected_policy` narrowing follow-up above.
- The UI resolves a cited source only inside the active policy, so a hit from another policy shows "Source unavailable". Narrowing round 2 to the selected policy would also fix that.
