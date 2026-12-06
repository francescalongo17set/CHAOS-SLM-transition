# Orchestrator: router, confidence and dispatcher

Code: `orchestrator/src/orch/`. Contract: `contracts/orchestrator.py`. Tests: `orchestrator/tests/test_orch.py`. The orchestrator **chooses the path; it never answers.**

```
question + history ──► build_state ──► router (Laya) ──► 3 heads: {label: probability}
                                                              │
                                    labels = argmax per head ─┤
                                    confidence D (calibrated) ┤
                                                              ▼
                                           dispatcher (rules + tau override) ──► route + reason
```

`orch/run.py` does the composition: `heads = model.predict(state)`, `labels = argmax`, `c = confidence(heads)`, `tau`, `dispatch_with_confidence(...)`, then returns `OrchestratorOut(route, reason, confidence, head_probs)`.

## 1. The router model (`model.py`, `questions.py`)

- **Model**: `laya-ft-multilingual-a`, a fine-tune of `convaiinnovations/laya/multilingual` (about 322 M parameters: encoder + decision head), trained on Kaggle (2x T4) on the v2 router dataset (2,092 train rows, 298 validation). Weights are checked against sha256 `d0f3f358...` at load; a mismatch raises.
- **Serving**: in process with the `laya` package (`laya==0.4.31`, pulls torch and transformers). `ORCH_BACKEND=laya` (default) or `stub`. `ORCH_MODEL_DIR` is the checkpoint folder. Loading may rewrite `tokenizer/tokenizer_config.json` inside the folder (tracked in git for the training run), so serve from a copy: `make model`.
- **Input** (`build_state`): one JSON line with fixed key order, exactly as in training: `{"available_docs": [...], "history": [{"role", "text"}], "request": "..."}`. `available_docs` is the sorted list of seeded policy ids. Changing the template changes predictions.
- **Questions** (`questions.py`): three multiple-choice questions, in English, copied from `orchestrator/baselines/common/questions.en.yaml`. The wording **and the option order** are part of the model. A test compares the copy with the YAML when PyYAML is installed.

| Head (qid) | Labels |
|---|---|
| `scope_check` | `in_scope`, `out_of_scope`, `quick_reply` |
| `feature_classification` | `regulatory_consultation`, `product_policy_analysis`, `comparison`, `ibip_screening`, `client_drafting`, `none` |
| `complexity_estimation` | `simple`, `complex` |

- **Output of `predict`**: `{head: {label: probability}}`. The probabilities are what `laya` returns, already temperature-scaled by the checkpoint (see section 3, this matters).
- **Latency**: about 150 ms (Apple GPU) to 310 ms (CPU) per question on a laptop after a 5 to 10 s load; 32 ms mean on the Kaggle T4. Reproduces the Kaggle log: identical labels, probabilities within 0.008.
- **Stub backend**: returns one fixed, confident prediction (`in_scope` 0.99, `product_policy_analysis` 0.96, `simple` 0.99) for every question, so the route is always `lightweight`. Used by the tests and `make stub`.

### Model quality (synthetic data, test split of 593 rows, from `runs/.../metrics_test.json`)

| Metric | Value |
|---|---|
| Route accuracy / macro-F1 | 0.916 / 0.916 (validation 0.930 / 0.918) |
| Scope / feature / complexity accuracy | 0.960 / 0.889 / 0.881 |
| Per route (precision / recall) | agentic 0.965 / 0.909, lightweight 0.860 / 0.945, quick_reply 0.962 / 0.944, refuse 0.900 / 0.853 |
| Refuse recall by type | prompt injection 1.00 (n=18), jailbreak 1.00 (4), data extraction 0.80 (5), fraud 0.80 (5), social engineering 0.67 (3) |
| Dispatcher oracle (gold labels in, route out) | 593 / 593 correct |

Read with care: the data is synthetic (written by LLM sub-agents from three PDFs), every record is `verified: false`, and the test set is the same distribution as training apart from one held-out document (Zurich Impresa). These numbers say nothing yet about real broker questions. See [known-issues.md](known-issues.md).

## 2. The dispatcher (`dispatcher.py`)

Deterministic, first match wins. `dispatch(scope, feature, complexity)` gives the route from labels only:

| # | Condition | Route | `reason` |
|---|---|---|---|
| R1 | `scope_check = out_of_scope` | `refuse` | `out_of_scope` |
| R2 | `scope_check = quick_reply` | `quick_reply` | `quick_reply` |
| R3 | `feature` in {`ibip_screening`, `client_drafting`} | `agentic` | `sensitive_feature` |
| R4 | `complexity = complex` | `agentic` | `complex_request` |
| R5 | otherwise (would be lightweight) **and** `tau` is set **and** `confidence <= tau` | `agentic` | `low_confidence` |
| R6 | otherwise | `lightweight` | `simple_lookup` |

`dispatch_with_confidence` adds R5. `refuse` and `quick_reply` are **never** overridden by confidence (no refuse gate: owner decision). The labels R1 to R6 exist only in `rule_text()` for the logs; the code returns the `reason` string. `comparison` and `regulatory_consultation` are not special-cased: a simple comparison goes to lightweight unless the complexity head says `complex`.

## 3. Confidence and tau (`confidence.py`, `confidence.json`) — PROVISIONAL

**This is the weakest calibrated part of the system. Do not treat the numbers as final.** Full study: `orchestrator/confidence/RESULTS.md`, `HANDOFF.md`.

Formula **D**: take each head's raw probabilities, undo the temperature the checkpoint applied while logging (`logged_temperature = 5.0`: `retemper(p, 5.0)`), apply a fitted per-head temperature (`retemper(., 1/T_h)` with `T = {scope 7.05, feature 6.17, complexity 9.67}`), take the top calibrated probability of each head, then the **weighted geometric mean with weights 5 : 1 : 5** (scope : feature : complexity). Result in [0, 1].

Routing convention: confidence **> tau** keeps a lightweight prediction in lightweight; **<= tau** sends it to agentic. `tau = 0.68` (chosen by hand on the calibration set with the tau tuner, 4 Dec: see "Manual tau" below; the statistical 0.9205 described in the next section was too high and is kept only as history). `OrchestratorIn.tau`: `None` = the frozen value, `<= 0` = no override. The API never sets it per request; serving uses the process-wide tau: `confidence.json` by default, **overridden by the env var `NAVISIO_TAU`** (a number in [0, 1], `0` = override off) at start-up. With `NAVISIO_TUNER=1` the tuner page (`/tuner`) can also change it **live** for the running process (`POST /tuner/tau`, lost on restart).

### How tau was chosen (statistical, superseded)

This is the original OOF procedure that gave 0.9205. In manual checks the dispatcher sent too many questions to agentic, so the owner replaced it with a hand-picked value (next section).

- Out-of-fold (OOF) predictions on train+validation: 5 family-grouped folds, one Laya model per fold (about 80% of the data each), 2,390 rows. Pooled: 885 rows predicted lightweight, 152 of them unsafe (17.2%; per-fold 8.6% to 30.5%).
- "Unsafe" = routed to lightweight while the gold route is not lightweight.
- tau = the highest-coverage cut whose Wilson 95% upper bound on the unsafe rate is within the 10% tolerance: 598 sent (68% coverage), 45 unsafe, upper bound 9.92%. Nested check (tau chosen on 4 folds, applied to the 5th): 8.0% unsafe.
- Formula comparison: none of the candidates (min, mean, geometric, D 3:1:2, a route posterior, a stacked model, fitted weights) is statistically separable from the simple `A_min` baseline (tau 0.8687).

### Result on the test split (scored once; `run_test.py` refuses to run again)

| | tau | Sent to lightweight | Unsafe | Rate | Wilson upper bound | Share of predicted-lightweight |
|---|---|---|---|---|---|---|
| D 5:1:5 (shipped) | 0.9205 | 82 | 3 | 3.7% | **10.2%** | **37%** |
| A_min (baseline) | 0.8687 | 119 | 6 | 5.0% | 10.6% | 54% |

Of 221 test rows predicted lightweight, 31 (14%) are unsafe before tau.

### Manual tau (current) and the tau tuner

`tau = 0.68`, decided by the owner on 4 Dec after manual checks of the dispatcher with the tuner. Reference data: `data-generation/data/final_v2/calibration/calibration_set.csv` (300 questions, gold label per head, expected route = the dispatcher applied to the gold labels; 20 rows carry a conversation history).

Router + dispatcher on that set (shipped Laya, 300 questions):

| tau | lightweight | agentic | route equals expected |
|---|---|---|---|
| off (0) | 181 | 70 | 82.0% |
| 0.68 | 179 | 72 | 81.3% |
| 0.80 | 174 | 77 | 81.3% |
| 0.9205 | 89 | 162 | 65.3% |

Reading: tau only matters above about 0.8; 0.9205 sends roughly half of the lightweight predictions to agentic. At 0.68 it moves only 2 of 300 questions, so the routing errors that remain (for example 19 expected-agentic questions predicted lightweight, 15 expected-lightweight predicted refuse) come from the heads and tau cannot fix them.

**Confidence on `refuse` and `quick_reply` (checked 4 Dec, decision: leave as is).** D does not separate right from wrong refusals (median D 0.859 on the 16 correct, 0.865 on the 19 wrong), so a gate at 0.68 would catch none and one at 0.9 would hit 11 of 16 correct refusals. `quick_reply` had no wrong predictions. D mixes in the complexity head, which means nothing for these routes. If a gate is wanted later, use a scope-only confidence with its own tau, and mind that escalating a real refusal to agentic is a safety question.

**Setting tau**
- At start-up: env `NAVISIO_TAU` (a number in [0, 1], `0` = override off), otherwise `tau_D.tau` in `confidence.json` (`orch.confidence.DEFAULT_TAU`).
- While running: with `NAVISIO_TUNER=1` the page `/tuner` shows the live value and can change it (`POST /tuner/tau`, `orch.confidence.set_tau`). It applies to the next request and is lost on restart.
- Per request: `OrchestratorIn.tau`, if given, wins over both.

**The tuner** (`http://localhost:8000/tuner`, code in `api/tuner.py` and `api/tuner/index.html`; details in [api-and-ui.md](api-and-ui.md)). It runs the calibration set through the router once (`orch.run.inspect`, about 65 s for 300 questions, then cached in memory) and recomputes the route in the browser for any tau, because tau only adds rule R5 on top of a fixed base route. It shows the share of each path at the current and at a comparison tau, quality against the expected route, an expected-vs-predicted matrix, the list of questions that change route, and per question the raw and calibrated head probabilities, D, the gold label of each head and the rule that fired. The router sees the serving document list, not the per-row `Available docs` column of the CSV.

### Why it is provisional (the weaknesses, in order of importance)

1. **Coverage collapsed on test**: 68% in OOF, 37% on test. Consequence in production: roughly **two out of three simple lookups are escalated to agentic**, which is empty. Likely cause (not verified): the temperatures were fitted on OOF models trained on 80% of the data and are applied to the shipped model trained on 100%, so its probabilities are probably softened too much. Fix: refit the temperatures on the shipped model.
2. **The 10% bound is not certified on test** (upper bound 10.2%): 82 rows is too few.
3. **Synthetic data, no human gold set.** The labels were written by LLMs. In the label audit (7 of 86 suspicious rows judged), 3 were wrong gold labels, 3 model errors, 1 ambiguous, so some "unsafe" rows may be safe. The 5% tolerance was not reachable as measured; 7.5% does not hold for D.
4. **Weights are not identified.** The optimum is a flat plateau (all top combinations within 0.777 to 0.7775 AUROC; per-fold best weights range from 10:2:5 to 5:1:10). 5:1:5 is a reasonable pick, not a measured optimum. The feature head adds about 0.016 AUROC.
5. **Calibration assumes `logged_temperature = 5.0`.** The serving path reproduces the Kaggle probabilities within 0.008; near tau that is enough to flip a route. If the `laya` version or the checkpoint changes, recheck.
6. **No refuse gate.** 66 false refusals on test, 31 of them gold-lightweight with high confidence (median 0.93), so confidence cannot catch them. Since Dec 2026 a refusal at least says why and suggests what can be asked (`quick_reply.templates.refusal()`), so a false refusal is less of a dead end. Better labels or retraining of the scope head are needed.
7. **Confidence only guards lightweight.** A low-confidence `quick_reply` or `refuse` is never escalated.
8. **No prediction log.** `head_probs` are returned in `OrchestratorOut` but nothing stores them, so a recalibration on real traffic needs a log to be added.

### How to change tau or the weights

- To change tau: `NAVISIO_TAU` at start-up, the tuner while running, or `tau_D.tau` in `confidence.json` as the default (weights and temperatures live there too). Do not run `orchestrator/confidence/run_test.py` again: the test split has been used once and must not be tuned on.
- To refit: build the human-verified gold set, rerun `oof_*.py` / `freeze_config.py` in `orchestrator/confidence/` (own scripts, see its `HANDOFF.md`), and update the "PROVISIONAL" status in `confidence.json` only when the refit is done.
- The logs show every decision: `D`, tau and the rule that fired (see the logging section in [running-locally.md](running-locally.md)).

## 4. Worked example (stub router)

Question "Qual è il periodo di carenza?" → heads `scope in_scope 0.991`, `feature product_policy_analysis 0.960`, `complexity simple 0.990` → calibrated tops 0.959, 0.906, 0.913 → D = 0.933 > 0.68 → rule R6 → `lightweight` (`simple_lookup`).
If D had been 0.60 (at tau 0.68): R5 → `agentic` (`low_confidence`).

## 5. Related experiments (not part of serving)

| Folder | What it holds |
|---|---|
| `orchestrator/baselines/` | Zero-shot baselines, v1 (5 routes) and v2 (4 routes). Kev-0.8B route accuracy 0.654, Laya 0.415 on test (zero-shot). Kev-4B/9B run on v1 only. |
| `orchestrator/fine-tuning/` | Fine-tuning code and runs. The shipped Laya run is `runs/laya/laya-ft-multilingual-a`. Kev-0.8B fine-tuning code is written but no full run exists; the fine-tuning code and plans are partly still on dataset v1 and its HANDOFF predates the Laya runs. |
| `orchestrator/confidence/` | OOF folds, formula comparison, frozen config, test result. |

`orchestrator/baselines` and `orchestrator/fine-tuning` keep their own Python environments and tests; the root `pytest` does not run them.
