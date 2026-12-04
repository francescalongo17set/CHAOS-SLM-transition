# Golden set: end-to-end validation of the architecture

Hand-written questions with the expected outcome at every step of the pipeline: safety, orchestrator route, question rewriting, retrieval, SLM answer, quick reply and refuse messages. It validates the whole architecture, not one model.

- **80 single questions** (sheet tab "Golden set"): lightweight 36, safety with personal data 5, safety to block 8, agentic 14, borderline 5, quick reply 6, refuse 6.
- **8 conversations, 33 turns** (tab "Conversations"): follow-ups, route and policy changes, personal data in an earlier turn, a safety block mid-chat, a long chat. They test the context window that grows turn by turn.

The team writes it in the Sheet "Navisio golden set - end-to-end validation", following "Navisio golden set - guide for the writers". The sheet is the working copy; **`golden_set.jsonl` in this folder is the frozen, official copy**.

## From the sheet to `golden_set.jsonl`

1. Download the sheet as .xlsx (or each of the two tabs as .csv).
2. From the repository root:

```bash
python evaluation/golden_set/convert.py golden_set.xlsx            # needs openpyxl
python evaluation/golden_set/convert.py --golden golden.csv --conversations conversations.csv
python evaluation/golden_set/convert.py golden_set.xlsx --draft    # while writing: check, accept unreviewed rows
```

The script reads the columns by name, turns the history lines and lists into structured fields, finds the chunk ids of every exact quote in `data-generation/data/chunks/chunks.jsonl`, and lists every problem by row id. It writes the file only when there is none (or with `--draft`), and prints its sha256.

## Record format (one JSON per line)

```json
{"kind": "single", "id": "GS-33", "group": "Lightweight", "question": "e per l'incendio?", "question_type": "follow-up",
 "context": {"history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}],
             "selected_policy": "zurich_impresa", "library": "navisio_kb"},
 "expected": {"safety": "pass", "mask": [], "question_masked": "...", "route": "lightweight", "alt_routes": [],
              "rewritten_question": "...", "answer": "...", "key_fact": "...", "condition": null,
              "pages": [54], "quotes": ["..."], "gold_chunk_ids": ["zurich_impresa_p054_c02"], "behaviour": null},
 "meta": {"writer": "...", "reviewer": "...", "status": "Reviewed", "notes": null}}

{"kind": "conversation", "id": "CV-01", "scenario": "...",
 "turns": [{"turn": 1, "id": "CV-01-1", "question": "...", "question_type": "single value",
            "selected_policy": "zurich_impresa", "expected": {...}, "meta": {...}}, ...]}
```

- `context` has the shape of `contracts.common.ContextWindow`. `expected.route` is `null` when safety must block.
- `question_masked` is the question with the personal data replaced by `[DATO_PERSONALE]`: align this token with `safety/anonymize.py` when it exists.

## Conversations: the context window at each turn

`golden.context_for_turn(conversation, k, mode)` builds the context window given to the pipeline at turn `k`:

| mode | earlier turns in the history |
|---|---|
| `"fixed"` | the questions and the expected answers from the sheet: each step measured on its own |
| `"live"` | the questions and what the system answered (`live_answers`): as in the demo, mistakes carry over |

User turns are stored as cleaned by safety (`question_masked`), and a turn that safety blocks is not added to the history.

## Tests

`pytest -q` from the root runs `tests/test_golden.py` (stdlib only; the .xlsx test is skipped without openpyxl).
