# Progress and handoff for the next agent (confidence and τ for Laya)

Brief: `confidence_calibration.md` (the plan). This file records what has been done, what was found, and what to do next. Last updated 3 Dec 2026. Read `RESULTS.md` and `HANDOFF.md` first for the current state. Everything lives in this folder; nothing outside it was written.

## Status

| Step | State |
|---|---|
| 1. Reproduce known test numbers | Done (`sanity_check.py`) |
| 2. Calibration prerequisites | Done (`calibration.py`) |
| 3. Aggregators A–E, H, tests, validation comparison | Done (`confidence.py`, `test_confidence.py`, `run_confidence_sweep.py`) |
| 4a. Fold assignment (`build_oof_folds.py` → `oof_folds.json`) | Done 27 Nov. Grouped by `family` only (owner choice): grouping on family+bundle_id+pair_id collapses train+validation into 9 components, so 149 of 925 bundles and 44 of 358 pairs straddle folds. Mention in RESULTS.md. Owner decisions: tolerance 5%, gate low-confidence refuse/quick_reply by τ, complexity retrain only if needed. |
| 4b. Train 5 fold models and score held-out folds | Done. All 5 folds valid (`oof_runs/fold-0..4/`). |
| 5. Refit temperatures, choose formula and τ on OOF, Wilson bound | Done (`oof_analysis.py`). No formula certifies 5%. Owner chose D (weighted geometric mean) with provisional weights 5:1:5, to be refit on a human-verified gold set. |
| 6. Freeze `config/confidence.json`, run test **once** | Done 3 Dec (`freeze_config.py`, `run_test.py`, `test_result.json`). τ = 0.9205 at 10% tolerance. Test: 82 sent, 3 unsafe (3.7%), Wilson upper bound 10.2%. Do not rerun. |
| 7. `RESULTS.md`, WP3 paragraph, audit list | Done (`RESULTS.md`, `audit_list.csv`). 7 of 86 audit rows judged. |
| 8. Dispatcher patch behind a flag | Only if the team agrees |

## How to run

```
cd orchestrator/confidence
python3 -m unittest test_confidence          # 8 tests, stdlib only
.venv/bin/python sanity_check.py             # numpy/sklearn/matplotlib live in the local .venv (gitignored)
.venv/bin/python calibration.py
.venv/bin/python run_confidence_sweep.py     # validation only, seed 0, 2000 bootstrap resamples over bundle_id
```
If `.venv` is missing: `python3 -m venv .venv && .venv/bin/pip install numpy scipy scikit-learn matplotlib`.

## Where the inputs are

- Laya logs: `orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/{validation,test}.jsonl` (298 and 593 rows), `run.json`, `train_report.json`, `checkpoint/` (weights, tokenizer, `rl_agent_config.json`).
- Gold: `data-generation/data/final_v2/{train,validation,test}/router.jsonl` (2092 / 298 / 593 rows).
- Training code for the OOF run: `orchestrator/fine-tuning/laya/{train_laya.py,run_ft_laya.py,make_bundle_laya.py,kaggle_laya_ft.ipynb}`, data builders in `orchestrator/fine-tuning/common/`. Not yet read in detail; check `build_data.py` and `split.py` before building folds.

## Findings that correct or extend the brief

1. **The temperature is per question type, not per head.** `T = [5.0, 1, 1]` in `rl_agent_config.json` is indexed by type; the 5.0 is the "choice" type and applies to **scope, feature and complexity**. The brief's "scope temperature 5.0" (§6.2) is a misreading.
2. **The logged probabilities are temperature-scaled** (T=5) even though `temperature_applied` is null (Laya does not report it). Raw probabilities are `softmax(5·log p_logged)`, exact up to the 4-decimal rounding. Handled in `sanity_check.raw` and `confidence.retemper`.
3. **That T was fitted on train-calibration data** (514 questions from 189 train records), not on validation or test. Fitted 5.62, clamped to 5.0. Refitting unclamped on validation gives scope 5.5, feature 4.8, complexity 6.8, so the clamp is immaterial.
4. **Validation was used to select the training epoch** (epoch 4, scored on the 298 validation rows). Validation is therefore not a clean held-out set; its absolute numbers are slightly optimistic. Trust relative comparisons only. This is the main reason step 4 matters.
5. **Raw ECE is worse than shipped on test**: scope 0.039 / feature 0.104 / complexity 0.114, against 0.019 / 0.031 / 0.084 shipped. So T=5 helps. Complexity stays the weakest head: a separate fitted T≈6.8 gives test ECE 0.055, Platt 0.043 (Platt moves 2 argmaxes, so it is not pure temperature scaling). Isotonic overfits at about 224 rows (val ECE 0, test 0.047, NLL 0.88). Details in `calibration_results.csv`.
6. **Test numbers reproduce** with the brief's definitions: accuracy 0.916, 50 wrong; first wrong head by order scope > feature > complexity gives 24 / 8 / 18; 221 predicted Lightweight, 190 correct, 31 unsafe (15 complexity misses, 11 scope misses, 4 feature misses, 1 quick_reply); refuse recall 0.853; complexity ECE 0.084. Scope and feature ECE differ from the brief's 0.018 and 0.046 by binning only (this repo's report gives 0.019 and 0.031). Validation: accuracy 0.930, 108 predicted Lightweight, 11 unsafe (4 refuse, 3 quick_reply, 3 complexity, 1 feature).

## Validation comparison (108 predicted-Lightweight rows, 11 unsafe, 74 bundles)

AUROC for "gold is lightweight", paired bootstrap difference vs A over bundles:

| Strategy | Shipped probs | Val-fit temperatures |
|---|---|---|
| A min | 0.795 | 0.826 |
| B mean | 0.825 | 0.836 |
| C geo | 0.828 | 0.834 |
| D 3:1:2 | 0.830 | 0.832 |
| **E route posterior** | **0.874** (+0.086, CI 0.01 to 0.21) | **0.872** (+0.045, CI 0.001 to 0.098) |
| F stack (pooled OOF, standardised) | 0.65–0.68 | 0.70–0.72 |

- E is the only strategy whose interval excludes zero (barely), and has the lowest AURC. It is a lead, not a verdict: validation was used for epoch selection and there are only 11 unsafe rows.
- B, C, D cannot be separated from A. Grid-searched D weights (6:1:6) reach 0.84–0.85 in-sample, no better than E.
- **F is not evaluable at this size.** A first run gave pooled OOF AUROC 0.10: a pooling artifact (tiny feature scale, so per-fold intercepts dominate). Standardising fixed the scale, but pooled OOF is still 0.65–0.72 while per-fold AUROC is 0.84–1.0 and in-sample 0.88. Do not read F's pooled number as its true quality; reassess on the larger OOF set, and consider reporting per-fold or rank-normalised scores.
- "Rows sent at ≤0 unsafe" flips with the probability variant (A 38 vs 43, D 15). Do not use it as a headline; use AUROC, AURC and unsafe rate at fixed coverage.
- Scope gate H (validation): θ=0.02 catches 3 of 4 unsafe refuse rows plus 1 quick_reply but loses 12 clean Lightweight rows (18 with val-fit probs); θ ≥ 0.1 catches almost nothing. Consistent with the test finding that missed refuse rows have P(out_of_scope) < 0.03. The scope head is the lever, not a gate.

## Do next (in order)

**Superseded 3 Dec 2026.** Steps 1–6 below are done. What remains: collect the human-verified gold set, then follow the recalibration plan in `RESULTS.md` §9. The refuse gate is left out (owner decision). The list below is the original plan, kept for reference.

1. **Ask the team** (Q1, Q2, Q5 in the brief; Q3 and Q4 are answered above): unsafe-rate tolerance (2% or 5%), whether low-confidence refuse/quick_reply should be gated by τ, and whether complexity is retrained first. If complexity is retrained, redo everything after it.
2. **Build grouped 5-fold OOF** on train+validation, grouping by `support.family`, `bundle_id` and `pair_id` so contrastive pairs and families never straddle folds (union-find over the three keys). Train each fold with `fine-tuning/laya/train_laya.py` (about 15 minutes on a Kaggle T4), score the held-out fold with the same inference path as the test run, store logs in the same JSONL schema. Pin the same recipe as `laya-ft-multilingual-a` (4 epochs, seed 0, same learning rates). Decide how to handle epoch selection without leaking: use a fixed 4 epochs, not per-fold selection on the held-out fold. Note OOF models see 80% of the data and will be slightly less confident than the final model; say so in RESULTS.md.
3. **On OOF only**: refit per-head temperatures, rerun the shortlist A, D, E, F (+ gate H), grid D's weights, and pick the formula. With roughly 1,500+ predicted-Lightweight rows a 2% tolerance becomes certifiable (about 190 clean rows are needed for a Wilson 95% upper bound ≤ 2%; validation alone, with 108 rows, cannot reach it).
4. Choose τ as the highest-coverage value whose Wilson (or Clopper-Pearson) 95% upper bound on the unsafe rate is within the agreed tolerance. Keep the convention: confidence > τ → Lightweight, ≤ τ → Agentic. Write `config/confidence.json` (formula, weights, temperatures, θ, τ, split, date, seed, package versions).
5. Run the test split **once** with the frozen config; report it next to the OOF estimate, with counts and intervals.
6. Write `RESULTS.md` (comparison table, τ and its bound, the single test result, caveats) and a WP3 paragraph; produce the top-20 most-confident unsafe rows and all false refusals with query text for label auditing.

## Caveats to carry into RESULTS.md

- **Test is no longer clean for strategy selection.** The brief's §8 findings (3:1:2 weights, "E and D look best") were read off test. Test still protects τ and the frozen config, not the choice of strategy family. Say so.
- Synthetic labels are not ground truth (several top-confidence "errors" look like label ambiguity); audit before concluding the model is wrong. Writer and blind checker share a model family, so absolute rates are optimistic; trust rankings more.
- Heads share one encoder and are probably correlated; E assumes independence. Check E's calibration against observed route correctness before trusting it as a probability.
- Scored on route correctness only; WP1 §4.3 says τ should eventually use the end-to-end outcome once the verifier exists. Report feature accuracy separately.
- Pass budget is at most 2 per request; include the extra Agentic share in any cost statement.
- Do not tune on test. Do not regenerate the test log. Do not hand-edit data files.

## Files in this folder

`confidence_calibration.md` (the brief), `PROGRESS.md` (this file), `sanity_check.py`, `calibration.py`, `calibration_results.csv`, `calibration_temperatures.json`, `confidence.py`, `test_confidence.py`, `run_confidence_sweep.py`, `strategies_validation.csv`, `scope_gate_validation.csv`, `risk_coverage_validation.png`, `.venv/` (local, gitignored).
