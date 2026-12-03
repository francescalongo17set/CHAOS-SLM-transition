# Lightweight: RAG + answer writer

The Lightweight path answers single-lookup questions. It retrieves 5 passages from the policy documents (BAAI/bge-m3) and an SLM, **Qwen3.5-4B with a LoRA adapter**, writes the answer as JSON from those passages only:

```json
{"risposta": "...", "fonte": "exact quote from a passage", "chunk_ids": ["zurich_impresa_p054_c03"]}
```

When the passages do not contain the answer, the expected output is `{"risposta": "Non indicato nei documenti.", "fonte": null, "chunk_ids": []}`.

**Status (3 Dec 2026):** run A (the saved adapter) is trained and evaluated on the test set; run B (retraining, see below) is trained and evaluated on validation (74% accuracy); its test run (step C) is pending. The data step is rebuilt in code and checked against the files used on Kaggle. `src/run.py` (the pipeline entry point) is still a stub: retrieval and model loading are not wired in yet.

## Layout

```
lightweight/
  src/run.py                       # pipeline entry point (stub)
  baselines/                       # zero-shot models, no training
    llama/kaggle_llama_baseline.ipynb
    runs/qwen-3.5-4b/              # Qwen zero-shot on test
    runs/llama-3.2-3b/             # Llama zero-shot on test (benchmark only)
  fine-tuning/
    common/                        # shared code, stdlib only
      prompt.py                    # the prompt template (train, eval, pipeline)
      build_data.py                # dataset v2 QA -> train.jsonl (746) + eval_test.jsonl (493)
      evaluate.py                  # metrics: format, citations, content accuracy, latency
      score.py                     # re-scores a predictions file, writes summary_<split>.json
      compare.py                   # paired McNemar test between two models
      tests/                       # run by the root `pytest -q`
    qwen/
      kaggle_qwen_train.ipynb      # run A: LoRA training + check on 24 validation questions
      kaggle_qwen_eval_test.ipynb  # run A: zero-shot and LoRA on the 493 test questions
      excluded_ids.json            # run A: 7 training rows over 1536 tokens
      kaggle_qwen_ft_b.ipynb       # run B: training + validation + test, calls the two scripts below
      train_qwen.py                # run B training (5 retrieved chunks, 3 epochs, checkpoint per epoch)
      eval_qwen.py                 # generation + scoring on validation or test
      make_bundle.py               # builds the zip to upload to Kaggle
    data/                          # generated, git-ignored; manifest.json committed
    provenance/                    # test-set audit, 24-question validation manifest
    runs/qwen-3.5-4b-lora-a/       # LoRA predictions, summaries, run.json
```

Every run folder holds the raw predictions (`*.jsonl`, one line per test question with the generated text) and `summary_test.json`. A test checks that each summary can be recomputed from its predictions.

## Results (test, 493 questions, Zurich Impresa)

The test set has 396 answerable questions and 97 that the documents do not answer. For 340 of the answerable questions, retrieval found all the gold passages; for the other 56, at least one is missing from the 5 passages.

**Accuracy** (automatic estimate, see "Metrics" below): a question counts as right when the answer contains the right fact *and* quotes it from a cited passage, or, for an unanswerable question, when the model correctly says "Non indicato nei documenti.".

| | Llama-3.2-3B zero-shot | Qwen3.5-4B zero-shot | **Qwen3.5-4B + LoRA (run A)** |
|---|---|---|---|
| **accuracy, all 493** | 16.6% | 67.1% | **74.4%** |
| accuracy, answerable (396) | 20.2% | 62.6% | **70.0%** |
| accuracy, unanswerable (97) | 2.1% | 85.6% | **92.8%** |
| right fact in the answer (396) | 145 | 284 | 287 |
| quote found in a cited passage (396) | 108 | 306 | **349** |
| cites a gold passage (396) | 150 | 325 | 333 |
| "Non indicato" on an answerable question | 2 | 11 | 25 |
| word-overlap F1 with the gold answer | 0.21 | 0.39 | **0.56** |
| valid JSON (493) | 250 | 458 | **489** |

Accuracy by question type and by retrieval:

| | Llama | Qwen zero-shot | Qwen + LoRA |
|---|---|---|---|
| single value (198) | 30.3% | 79.3% | 83.3% |
| conditional (124) | 14.5% | 66.9% | 80.6% |
| multi fact (74) | 2.7% | 10.8% | 16.2% |
| unanswerable (97) | 2.1% | 85.6% | 92.8% |
| answerable, all gold retrieved (340) | 22.9% | 71.2% | 78.5% |
| answerable, gold partly missing (56) | 3.6% | 10.7% | 17.9% |

Latency per answer (Kaggle T4, float32, 4-bit base, greedy, max 256 new tokens):

| | Llama | Qwen zero-shot | Qwen + LoRA |
|---|---|---|---|
| mean / median | 6.7 s / 7.2 s | 7.5 s / 6.9 s | **5.9 s / 6.3 s** |
| 90th / 95th percentile | 8.2 s / 8.3 s | 11.8 s / 12.6 s | **8.0 s / 8.8 s** |
| max | 11.6 s | 121.1 s | 13.8 s |
| mean prompt / generated tokens | 2,679 / 210 | 2,311 / 123 | 2,311 / 86 |
| generated tokens per second | 31.4 | 16.6 | 14.5 |

Is the LoRA really better than zero-shot Qwen? Paired McNemar test on the same questions (`common/compare.py`):

| metric | zero-shot | LoRA | only LoRA right | only zero-shot right | p |
|---|---|---|---|---|---|
| accuracy (493) | 331 | 367 | 65 | 29 | < 0.001 |
| right fact in the answer (396) | 284 | 287 | 32 | 29 | 0.80 |
| quote found in a cited passage (396) | 306 | 349 | 69 | 26 | < 0.001 |
| "Non indicato" on an answerable question (396, lower is better) | 11 | 25 | 16 | 2 | 0.001 |
| correct abstention (97) | 83 | 90 | 7 | 0 | 0.016 |
| valid JSON (493) | 458 | 489 | 33 | 2 | < 0.001 |

How to read it:

- The LoRA is clearly better on format, citations and abstentions, and faster (shorter answers, no 2-minute outliers).
- It does **not** find the right fact more often (287 vs 284, p = 0.80): the accuracy gain comes from quoting correctly and abstaining correctly.
- It says "Non indicato" on answerable questions more often (25 vs 11): look at these cases.
- Multi-fact questions are the weak point (16%), mostly because retrieval misses part of the evidence.
- Llama often breaks the JSON format zero-shot, which is why it is far behind. It is kept as a reference and is not fine-tuned here.

## Metrics

All metrics are computed by `common/evaluate.py` from the raw answers saved in the predictions files, so they can be recomputed at any time (`common/score.py`) without a GPU.

| metric | what it checks | questions |
|---|---|---|
| `valid_json` | the output is one JSON object | all |
| `correct_abstention` | "Non indicato nei documenti.", `fonte: null`, `chunk_ids: []` | unanswerable |
| `citation_aligned` | every quote in `fonte` appears in one of the cited chunks | answerable |
| `gold_value_match` | the gold value (the key fact, e.g. "30 giorni dalla verbalizzazione") appears in the answer, ignoring case and spacing | answerable |
| `gold_numbers_match` | every number of the gold value appears in the answer ("50.000" = "50000") | answerable with a number |
| `content_match` | `gold_value_match` or `gold_numbers_match` ("right fact") | answerable |
| `token_f1` | word overlap with the gold answer, partial credit for paraphrases | answerable |
| `cites_gold_chunk` | at least one cited chunk is a gold chunk | answerable |
| `false_abstention` | "Non indicato" although the answer is in the documents | answerable |
| **`correct`** (accuracy) | answerable: `content_match` and `citation_aligned`; unanswerable: `correct_abstention`; not generated: wrong | all |
| latency | seconds per answer (mean, median, p90, p95, max), tokens, tokens per second | generated |

Limits of these metrics:

- **They are estimates.** The ceiling is below 100%: scoring the gold answers themselves gives 404 / 437 (92%) on the questions with full evidence, because in 33 gold answers the key fact is reworded. A model can also contain the right fact in a wrong sentence.
- The gold labels are LLM-written and unreviewed (`verified: false`).
- The real check is human review on a hand-written golden set.

## Run B: retraining (trained; test pending)

Same dataset, three changes, everything else as in run A so the effect is measurable:

| | run A (saved adapter) | run B |
|---|---|---|
| evidence in the training prompt | only the right chunks | the 5 retrieved chunks, as at test time |
| training length | 60 steps, about 1/3 of an epoch | 3 epochs, about 567 steps |
| checkpoint | the last one | one per epoch, all kept and zipped; the final adapter is the epoch with the lowest validation loss |
| training rows | 746 | 753 before the length filter (limit 4096 tokens) |

How to run it:

1. From the repository root: `python lightweight/fine-tuning/qwen/make_bundle.py`. This writes `lightweight/fine-tuning/dist/lightweight-qwen-bundle.zip` (git-ignored).
2. On Kaggle: upload the zip as a private Dataset; import `fine-tuning/qwen/kaggle_qwen_ft_b.ipynb` (File → Import Notebook), attach the Dataset, GPU T4, Internet on.
3. Follow the first cell of the notebook:
   - **A, interactive (~15 min):** cells 1-3, smoke test.
   - **B, saved version (~8 h, estimate):** `RUN_SMOKE = False`, then Save Version → Save & Run All. Trains 3 epochs and evaluates on validation; the browser can be closed.
   - **C, test (~1 h), once:** only when run B is final, with the step B output attached and `RUN_TEST = True`.
4. Put `run_b_outputs.zip` in `fine-tuning/runs/qwen-3.5-4b-lora-b/` (no weights), then `pytest -q`.
5. Each evaluation writes `summary_<split>.json` with accuracy, the content metrics and latency. To compare run B with run A on the test set:
   `python lightweight/fine-tuning/common/compare.py lightweight/fine-tuning/runs/qwen-3.5-4b-lora-a/qwen_lora.jsonl lightweight/fine-tuning/runs/qwen-3.5-4b-lora-b/qwen_lora_b_test.jsonl --names "run A" "run B"`

The time estimates come from run A (about 15 s per step with shorter prompts); prompts with 5 chunks are about 3 times longer.

### Run B results so far

Training ran on 3 Dec 2026: 3 epochs, 567 steps, 4 h 16 min on a T4, no rows dropped by the length limit. Details and hashes: `fine-tuning/runs/qwen-3.5-4b-lora-b/run.json`.

| epoch | validation loss |
|---|---|
| 1 | **0.2337** (kept) |
| 2 | 0.2343 |
| 3 | 0.2503 |

The model learned almost everything in the first epoch; epoch 3 starts to overfit. The kept adapter is the end of epoch 1.

Validation, 150 questions (`summary_validation.json`):

| measure | run B |
|---|---|
| accuracy | 74.0% (111/150) |
| answerable / absent | 70.0% / 90.0% |
| valid JSON | 100% |
| false "Non indicato" | 4.2% (5/120) |
| cites a gold chunk | 81.7% |
| single value / conditional / multi fact | 91.7% / 60.5% / 27.3% |
| all gold retrieved / gold partly missing | 78.6% / 17.6% |
| latency mean / p95 | 5.0 s / 7.0 s |

These questions differ from the test set, so they cannot be compared with the run A and zero-shot tables above. The comparison is made on the test set (step C). The weak spot is multi-fact questions whose gold chunks are not all retrieved: a retrieval problem, to be tested separately (neighbour chunks) without retraining.

## Reproduce

From the repository root, no GPU needed:

```bash
python lightweight/fine-tuning/common/build_data.py      # writes fine-tuning/data/
python lightweight/fine-tuning/common/score.py lightweight/fine-tuning/runs/qwen-3.5-4b-lora-a/qwen_lora.jsonl
pytest -q
```

Training and evaluation run on a free Kaggle T4 with the notebooks in `fine-tuning/qwen/`. The adapter weights are not in git: they are in the Kaggle Dataset `devarion/navisio-final` (`model_adapters/qwen/`), and `runs/qwen-3.5-4b-lora-a/run.json` stores their sha256.

## How the data is built

Source: `data-generation/data/final_v2/{train,test}/qa.jsonl`. Each record already carries its 5 retrieved passages (`evidence_record`, bge-m3, top 5).

- **Training (842 -> 746 rows):** drop the 89 answerable questions whose gold passages were not all retrieved; show only the gold passages (the first 2 passages for unanswerable questions); drop 7 rows longer than 1536 tokens; the completion is the gold JSON.
- **Test (493 rows):** all 5 retrieved passages, in rank order.
- The validation split is used only for the 24-question check in the training notebook.

## Known limits

1. **Training and use see different evidence.** Training shows only the right passages; the test and the pipeline show 5 retrieved passages, some of them irrelevant. The model is trained on an easier task than the one it does.
2. **Prompt spacing differs slightly:** training prompts have two extra newlines before `REGOLE OBBLIGATORIE`. The pipeline must use the evaluation form (`build_prompt(..., training=False)`), the one the numbers come from.
3. **Test labels are draft** (`verified: false`) and the test covers one document (Zurich Impresa).
4. **Speed:** the T4 has no bfloat16, so Qwen3.5 runs in float32, and `causal_conv1d` is not installed. Expect 5 to 7 s per answer.

## Open points

- The loss printed by the training notebook (0.31411) differs slightly from the `training_summary.json` saved with the evaluated adapter (0.31391): the notebook is probably a re-run of the same code. To confirm with Arion. The Kaggle Dataset version number was not recorded.
- `src/run.py`: wire retrieval (bge-m3 index; the `.npy` matrices are not in git) and the model, and map the JSON to `Answer` / `Source` (`chunk_ids` -> `Source.id`, passage text -> `Source.text`).
