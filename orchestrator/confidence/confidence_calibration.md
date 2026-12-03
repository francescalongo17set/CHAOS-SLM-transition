# Handoff: overall confidence and τ selection for the Laya decision model

Project: Navisio SLM Transition (Team CHAOS, PoliTO challenge). Written 25 Nov 2026 as a brief for a code agent working in the private repo.

> **Status (25 Nov 2026): steps 1–3 are done. Read `PROGRESS.md` first.** It records the results so far and corrects two points below: the `T = [5.0, 1, 1]` temperature is per question type (it applies to all three heads, §6.2), and the logged probabilities are already temperature-scaled with T=5 (§3). Validation was also used for epoch selection, so it is not a clean held-out set.

## 1. Goal

The dispatcher currently uses `min(selected-label probability)` over the three heads as the request confidence, and sends a request to Agentic when that confidence is ≤ τ (WP2 report §1.1, §5.1). Replace it with a better confidence, compare alternatives on labelled data, and choose τ honestly.

Success looks like:
- A comparison of confidence strategies, scored on whether the final route is right.
- A recommended confidence formula and a τ, chosen on data that is not the test set and then frozen.
- One test-set run, reported once, with uncertainty.

## 2. Background the agent needs

**Decision model (Laya, fine-tuned, `laya-ft-multilingual-a`).** One call per request returns a probability distribution for each of three heads:

| Head | Labels |
|---|---|
| `scope_check` | `in_scope`, `out_of_scope`, `quick_reply` |
| `feature_classification` | `regulatory_consultation`, `product_policy_analysis`, `comparison`, `ibip_screening`, `client_drafting`, `none` |
| `complexity_estimation` | `simple`, `complex` |

**Dispatcher v2 (first match wins; four routes):**
1. `scope = out_of_scope` → `refuse`
2. `scope = quick_reply` → `quick_reply`
3. feature in {`ibip_screening`, `client_drafting`}, or complexity = `complex`, or confidence ≤ τ → `agentic`
4. otherwise → `lightweight`

Rules 1–2 are not gated by τ today. Whether that is intended is an open question (see §8).

**Gold routes on the 593-row test split:** agentic 243, lightweight 201, refuse 95, quick_reply 54. The gold route is `support.expected_route` in the dataset, and the dispatcher applied to gold labels reproduces it on 593/593 rows.

**Known results to reproduce as a sanity check (test, uncalibrated probabilities):**
- Route accuracy 0.916; 50 wrong routes. By first wrong head: scope 24, complexity 18, feature 8.
- Laya predicts Lightweight for 221 rows. 190 are correct and 31 are unsafe. The 31 split into: 15 complexity misses (gold agentic), 11 scope misses (gold refuse), 4 sensitive-feature misses, 1 quick_reply.
- Refuse recall 0.853 (14 of 95 missed).
- Raw ECE: scope 0.018, feature 0.046, complexity 0.084 (in-scope rows only).

If these don't reproduce, stop and find out why before going further.

## 3. Inputs

Find these in the repo (paths are placeholders; locate the real ones):

1. **Laya prediction logs**, JSONL, one row per request, one file per split. Needed: **test** (593 rows; already seen) and **validation and calibration** (not yet seen, and required).
   Row schema: `query_id`, `split`, `is_warmup`, `temperature_applied` (null in the test log, so probabilities are probably raw), `answers.{scope_check,feature_classification,complexity_estimation}.{label, probs{label: p}, option_order}`, plus latency and token fields.
   - `probs` are keyed by label name. Use the keys; don't rely on position.
   - Ten test rows have `is_warmup: true`. Exclude them from latency only; keep them for accuracy so counts match the report.
2. **Router dataset (v2)**, JSONL, one row per request, keyed by `query_id`. Needed fields: `labels.{scope_check, feature, complexity, missing_info}` and `support.expected_route`.
   - `labels.complexity` is **absent for out-of-scope and quick-reply rows**. Use `.get`, and score complexity only on rows where gold scope is `in_scope`.
   - Useful extras: `support.noise_tags`, `support.leak_type`, `support.pair_id`, `support.family`, `support.bundle_id`.
3. If validation and calibration logs don't exist in the repo, regenerate them from the saved Laya checkpoint with the same inference code and the same temperature handling as the test run. Do not regenerate the test log.

## 4. Strategies to compare

Let `pin = P(scope=in_scope)`, `s = P(ibip_screening) + P(client_drafting)`, `c = P(complex)`, and let `p_scope, p_feat, p_cx` be the probability of each head's selected label.

| ID | Confidence | Note |
|---|---|---|
| A | `min(p_scope, p_feat, p_cx)` | current baseline |
| B | arithmetic mean of the three | soft vote |
| C | geometric mean (equal weights) | equals exp of the mean cross-entropy against the argmax labels |
| D | weighted geometric mean: `exp((w_scope·ln p_scope + w_feat·ln p_feat + w_cx·ln p_cx)/Σw)` | start with 3:1:2; then grid-search weights on validation with the constraint `w_scope ≥ w_cx ≥ w_feat` |
| E | route posterior for Lightweight: `pin · (1−s) · (1−c)` | parameter-free; marginalises over the dispatcher rules; assumes heads are independent |
| F | logistic regression on `[ln p_scope, ln p_feat, ln p_cx]` and on `[ln pin, ln(1−s), ln(1−c)]`, trained with log-loss | CV only; use class weighting if needed |
| G | per-head thresholds (a vector of τ's) | conjunctive rule; report the Pareto front, not one point |
| H | any of A–F plus a **scope gate**: escalate if `P(out_of_scope) ≥ θ` even when the argmax is in_scope | sweep θ in {0.02, 0.05, 0.1, 0.2, 0.3} |

Variant to test for every strategy: probabilities raw versus temperature-scaled per head (see §6).

## 5. Evaluation protocol

**Unit of analysis.** The rows the dispatcher would send to Lightweight (rule 4 reached, confidence > τ). Define:
- **unsafe** = predicted Lightweight but gold route ≠ lightweight (under-escalation; this is the metric that matters);
- **over-escalation** = gold lightweight but sent to Agentic only because confidence ≤ τ (a cost, not a safety issue);
- **coverage** = share of all requests sent to Lightweight (the cost saving; the ceiling is gold Lightweight, 201/593 ≈ 34% on test).

**Metrics per strategy:**
1. AUROC of the confidence for "gold is lightweight", restricted to rows predicted Lightweight. Threshold-free. (AUROC over all rows is misleading for strategy E because E is low on refuse and quick_reply rows by construction.)
2. Risk–coverage curve: sweep τ, plot unsafe rate (and the count) against the number of rows sent to Lightweight. Report the maximum rows sent with ≤ 0, 1, 3, 5 unsafe, and AURC.
3. ECE and Brier of the confidence against "route correct", raw and calibrated.
4. For strategy H: how many missed refuse rows each θ catches, and how many clean Lightweight rows it costs.

**Uncertainty.** Use a paired bootstrap (≥ 2,000 resamples, resampling at the family or bundle level where possible) for AUROC differences and for unsafe rate at a fixed coverage. Do not claim a ranking if the interval spans zero. With ~31 unsafe rows on test, small gaps will not be significant.

**Choosing τ.**
1. Pick the confidence formula and τ on validation/calibration only.
2. Set an agreed tolerance on the unsafe rate (ask the team; propose 2% and 5%) and choose the highest-coverage τ whose **upper confidence bound** (Wilson or Clopper–Pearson, 95%) on the unsafe rate is within tolerance.
3. Freeze formula and τ, write them to a config file, then run the test split **once**.
4. Report the test result next to the validation estimate. If they differ a lot, say so.

**More data for τ.** The validation set is small (298 router rows, roughly 60 predicted Lightweight), so a 1% tolerance is about two errors. Laya trains in about 15 minutes on a Kaggle T4, so 5-fold out-of-fold predictions on train+validation are feasible. Use grouped folds by `family`/`bundle_id`/`pair_id` so that contrastive pairs and families never straddle folds. Calibrate and pick τ on the out-of-fold predictions, then confirm on test once.

## 6. Calibration prerequisites

Do these before comparing aggregators, because products and minimums across heads assume comparable scales.

1. Compute raw ECE and Brier for each head on validation and test. The report's calibration section notes raw ECE was not computed.
2. Laya's scope temperature was fitted at 5.62 but clamped to 5.0 (`T = [5.0, 1, 1]`). On test, raw scope ECE is already 0.018, so a temperature of 5 looks suspicious. Find out which split it was fitted on, and whether the test log was written with or without it (`temperature_applied` is null). Refit without the clamp and compare.
3. Complexity is the overconfident head (mean confidence 0.964 against accuracy 0.881 among in-scope rows). Fit a temperature, or try isotonic or Platt scaling, on validation only. Report ECE before and after.
4. Temperature scaling leaves each head's argmax unchanged, so route accuracy must not move. Assert this.

## 7. Deliverables

Write into the repo (suggest `experiments/confidence/`):
1. `confidence.py`: the aggregators A–H as pure functions of the per-head probability dicts, with unit tests (including that C equals the exponential of the mean negative log-probability of the argmax labels, and that E sums to 1 across the four routes when computed for all routes).
2. `run_confidence_sweep.py`: loads logs and gold, runs everything in §5, and writes tables (CSV) and plots (PNG): risk–coverage curves for all strategies on one axes, reliability diagrams, and a scope-gate trade-off table.
3. `config/confidence.json`: the frozen formula, weights, per-head temperatures, θ and τ, with the split and date they were chosen on.
4. `RESULTS.md`: a short results note with the comparison table, the chosen τ and its bound, the single test result, and the caveats below. Add a short paragraph that can be pasted into WP3.
5. A list of the top 20 most confident unsafe rows and all false refusals, with query text, gold, predicted and confidence, for label auditing.
6. If the team agrees, a patch to the dispatcher that uses the new confidence, behind a flag, with the old `min` rule still available.

## 8. Findings so far (test split only; do not treat as tuned)

Within rows predicted Lightweight, AUROC for "gold is lightweight":

| Strategy | AUROC |
|---|---|
| A, `min` | 0.715 |
| B, mean | 0.748 |
| C, geometric | 0.746 |
| D, weighted geometric 3:1:2 | 0.766 |
| E, route posterior | 0.784 |
| F, logistic stack (5×20 repeated CV) | 0.742–0.78 |

Rows sent to Lightweight with at most 0 / 1 / 3 / 5 unsafe: A 12/13/49/103; B 22/25/77/114; C 21/25/77/114; D 44/48/89/116; E 33/39/79/117.

Fitted logistic weights (stack on `[ln pin, ln(1−s), ln(1−c)]`): scope ≈ 1.1, complexity ≈ 1.05, feature ≈ 0.75. So feature matters least for routing, but scope and complexity are close.

Scope gate on `P(out_of_scope) ≥ θ` among predicted-Lightweight rows: θ = 0.1 removes 7 of the 11 unsafe refuse rows and 7 clean rows; θ = 0.02 removes 13 and 21 clean ones. Four missed refuse rows have P(out_of_scope) < 0.03, so no probability rule catches them.

Interpretation: these numbers are descriptive and in-sample for any τ read off them. The route posterior and the weighted geometric mean look best; `min` looks worst at low risk. The gaps between D, E and the stack are not significant with ~31 errors.

## 9. Pitfalls and rules

- **Never tune on test.** Choose everything on validation/calibration or out-of-fold predictions, then run test once.
- **Synthetic labels are not ground truth.** Several top-confidence "errors" look like label ambiguity (for example, a complexity label on "Quali obblighi valgono se il cliente cambia qualcosa a metà contratto?"). Audit before concluding the model is wrong.
- **Writer and blind checker are the same model family** and test shares the writer with validation, so absolute numbers will look optimistic. Trust relative rankings more than absolute error rates.
- **Heads are probably correlated** (one encoder, three heads). Strategy E assumes independence; check calibration of E against observed route correctness, and prefer F if it is miscalibrated.
- **Small groups.** Refuse has 95 test rows and prompt-injection subgroups are tiny. Report counts next to rates.
- **The 30 planned "unsettled" questions were never built**, so one escalation case has no test coverage.
- **τ semantics.** Per the README, above τ goes to Lightweight and at or below τ goes to Agentic. Keep that convention. Note also that rules 1–2 are not gated by τ; propose, but do not silently implement, routing low-confidence refuse/quick_reply to Agentic or review.
- **End-to-end outcome.** WP1 §4.3 says τ should eventually be chosen on the end-to-end outcome after verification. The Lightweight path and verifier are not built yet, so use route correctness now and say so. Feature confusions that don't change the route (for example product_policy vs comparison) may still hurt tool selection downstream; report feature accuracy separately.
- **Pass budget.** At most 2 passes per request (decided). A lower τ means more escalations, so include the extra Agentic share in any cost statement.
- **Reproducibility.** Fix seeds, log package versions, and write all outputs deterministically. Don't hand-edit data files.

## 10. Open questions for the team (ask before building on them)

1. Agreed unsafe-rate tolerance for Lightweight (2%? 5%?).
2. Should low-confidence refuse/quick_reply be gated by τ?
3. Is the saved test log raw or temperature-scaled, and which split was the scope temperature fitted on?
4. Where are the validation and calibration logs and their gold labels?
5. Should complexity be retrained or recalibrated, given it causes about half of the unsafe Lightweight rows?