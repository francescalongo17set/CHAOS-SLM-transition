# Confidence score and τ for Laya: results

Branch `orchestrator/confidence`. Date: 3 Dec 2026. Status: **provisional**. The training data is synthetic, and the weights and τ will be refit on a human-verified gold set.

## 1. Summary

- Confidence is a **weighted geometric mean** of the top-label probabilities of Laya's three heads (scope, feature, complexity), with provisional weights **5 : 1 : 5**.
- Routing rule: confidence > τ goes to Lightweight, confidence ≤ τ goes to Agentic. **τ = 0.9205**, chosen for a **10%** unsafe-rate tolerance with a Wilson 95% upper bound.
- **5% was not reached as measured, and 7.5% does not hold for the chosen formula.** Only 10% is supported for it. A_min is the only formula that held at 7.5% in the nested check.
- **Test (one pass):** 82 of 221 predicted-Lightweight rows were sent to Lightweight, 3 were unsafe (**3.7%**). The Wilson upper bound is 10.2%, marginally above the 10% target, because 82 rows is too few to certify.
- The refuse gate is **not used** (owner decision).

Unsafe means Laya routes a row to Lightweight but the gold route is not lightweight. The unsafe rate is the share of Lightweight-routed rows that are unsafe.

## 2. Method

1. **Out-of-fold (OOF) data.** 5 folds over train+validation (2,390 rows, 120 families), grouped by family. One Laya model per fold (the `laya-ft-multilingual-a` recipe, epoch fixed at 4, seed 0, about 80% of the data), scored on its held-out fold. All 5 folds are valid. Pooled, 885 rows are predicted Lightweight and 152 are unsafe (17.2%). The per-fold unsafe rate ranges from 8.6% to 30.5%.
2. **Temperatures.** Logged probabilities carry T = 5 and 4-decimal rounding. They were undone and refit per head on the OOF rows (leave-one-fold-out for the comparison, all folds for the frozen config).
3. **Formulas** (functions of the three head probabilities) were compared on pooled OOF with a paired family bootstrap against A_min.
4. **τ** is the highest-coverage cut, made at tie boundaries only, whose Wilson 95% upper bound on the unsafe rate is within tolerance. A nested check chooses τ on four folds and applies it to the fifth.

## 3. Formula comparison (pooled OOF, 885 rows)

AUROC is the chance a safe row outscores an unsafe one (higher is better). AURC is the average unsafe rate over all coverage levels (lower is better).

| Formula | AUROC | Δ vs A_min (95% CI) | AURC |
|---|---|---|---|
| A_min | 0.755 | n/a | 0.0815 |
| B_mean | 0.761 | +0.007 (−0.005, +0.022) | 0.0804 |
| C_geo | 0.759 | +0.005 (−0.006, +0.019) | 0.0808 |
| D 3:1:2 (hand-set) | 0.770 | +0.018 (−0.001, +0.040) | 0.0795 |
| E route posterior | 0.767 | +0.017 (−0.029, +0.062) | 0.0913 |
| F stack (leave-fold-out) | 0.679 | −0.060 (−0.137, +0.024) | 0.1122 |
| D\* fitted weights (leave-fold-out, grid 1–6) | 0.775 | +0.023 (−0.015, +0.056) | 0.0750 |
| D\* wide grid (0–10, unconstrained) | 0.766 | +0.014 (−0.023, +0.047) | 0.0735 |

- No formula is separable from A_min. F is clearly worse, and its pooled number is partly a pooling artifact.
- The wide-grid row comes from an ad hoc run (`wide_grid.py`, not committed) and is not in `oof_strategies.csv`.
- **Head contribution.** Alone, the heads reach AUROC 0.620 (scope), 0.632 (feature) and 0.666 (complexity). Scope × complexity with no feature reaches 0.761. Best weights on all data (6:1:7) reach 0.778. The feature head adds about 0.016 AUROC and gets about 5–10% of the weight.
- **The optimum is a flat plateau.** The top 8 weight combinations all land at 0.777–0.7775. Per-fold choices vary from 10:2:5 to 5:1:10. The weights are not well identified on this data, which is why they are provisional.

## 4. Certified τ (pooled OOF, Wilson 95% bound)

| Tolerance | Formula | τ | Coverage | Unsafe in sample | Nested rate (rows) |
|---|---|---|---|---|---|
| 5% | any | not certifiable as measured | n/a | n/a | n/a |
| 7.5% | A_min | 0.9163 | 49% | 21 of 430 | 7.5% (307) |
| 7.5% | D\* (grid 1–6) | none | n/a | n/a | n/a |
| 7.5% | D\* (wide grid) | 0.9545 | 16% | 4 of 145 | 19% (130) |
| 10% | A_min | 0.8746 | 63% | 42 of 560 | 7.45% (537) |
| 10% | D\* (grid 1–6) | 0.9269 | 63% | 41 of 554 | 7.9% (482) |
| 10% | **D 5:1:5, frozen** | **0.9205** | 68% | 45 of 598 | 8.0% (578) |

The rows above 10% use leave-one-fold-out temperatures. The frozen row uses the all-folds temperatures (see `config/confidence.json`), so it is not directly comparable to them.

## 5. Label audit and the 5% question

- The audit pack lists the 20 most confident unsafe rows and the 66 false refusals (86 rows). **7 were judged:** 3 gold_wrong, 3 model_wrong, 1 ambiguous. The rest were not judged.
- Counting the 3 gold_wrong rows as safe, A_min becomes certifiable at 5% (τ ≈ 0.9304, 326 rows sent, 8 unsafe). D is not.
- **This is fragile and is not used as a headline.** Only the top of the ranking was checked, errors in the other direction are invisible, there was a single reader, and 3 of 7 has a roughly 16–75% interval. In the noise what-if, 5% is certifiable in 6%, 35%, 77% and 96% of draws at label-error rates of 10%, 20%, 30% and 43%. 7.5% is always certifiable for A_min.
- 4 rows inside the 5% region are still unjudged: orc-001785, orc-001143, orc-001990, orc-002155.

## 6. Refuse gate (not adopted)

There are 66 false refusals, and 31 of them are gold lightweight with high confidence (median 0.93), so no confidence gate can catch them. Escalating refused rows when P(out_of_scope) ≤ 0.6 would move 19 rows (12 wrongly refused, 7 correctly refused). The owner chose to leave it out until there is a gold set. The better fix is probably better labels or retraining of the scope head.

## 7. Test result (single pass, frozen config)

593 test rows. 221 are predicted Lightweight and 31 of those (14%) are unsafe before any τ is applied.

| | τ | Sent | Unsafe | Unsafe rate | Wilson upper bound | Share of predicted-LW sent |
|---|---|---|---|---|---|---|
| **D 5:1:5 (frozen)** | 0.9205 | 82 | 3 (2 agentic, 1 refuse) | **3.7%** | 10.2% | 37% |
| A_min (baseline) | 0.8687 | 119 | 6 (5 agentic, 1 refuse) | 5.0% | 10.6% | 54% |

- The observed rate is under the 10% tolerance and better than the OOF nested estimate (about 8%). The upper bound is **not** under 10%, so this is not a certification. With 82 rows and 3 errors, the interval is too wide.
- D and A_min differ by 3 versus 6 errors. This is not evidence for choosing either.
- **Coverage fell from 68% (OOF) to 37% (test).** Likely causes: the shipped model was trained on all the data, whereas the OOF models used about 80%, and the all-fold temperatures (7.0, 6.2, 9.7) may soften the shipped model's probabilities too much. Test may also have a different mix of rows. I did not check which one applies. Refit the temperatures on the shipped model during recalibration.
- `test_result.json` holds these numbers. `run_test.py` refuses to run a second time.

## 8. Caveats

- **Family-only folds.** 149 of 925 bundles and 44 of 358 pairs straddle folds, so there is leakage between folds.
- **80%-data fold models** differ from the shipped model, which affects temperatures and coverage (see §7).
- **Nondeterministic training.** Fold 1 hit the collapse guard once and passed on rerun.
- **Test was not clean for strategy choice.** Earlier brief findings (the 3:1:2 weights, "E and D look best") were read off test. Test protects τ and the frozen config, not the choice of formula family.
- **Synthetic labels** are not ground truth, the writer and the checker share a model family, and absolute rates are probably optimistic. Trust rankings more than levels.
- **Heads share one encoder,** so they are correlated. E assumes independence.
- **Route correctness only.** WP1 §4.3 says τ should eventually use the end-to-end outcome. The extra Agentic share from a pass budget of at most 2 per request is not in any cost statement here.
- **Single reader** for the audit.

## 9. Recalibration plan (when the human-verified gold set exists)

1. Refit per-head temperatures on the shipped model's outputs on the gold set.
2. Refit the weights. Fix the grid and its limits in advance, and state the penalty for overfitting (the OOF estimate dropped when the grid was widened).
3. Re-derive τ with the same Wilson bound and nested check. At 5% with a 95% bound, roughly 300 or more Lightweight rows are needed.
4. Keep A_min as the baseline in every comparison.
5. Revisit the refuse gate with real labels.

## 10. WP3 paragraph

Laya's confidence is the weighted geometric mean of the top-label probabilities of its three heads, calibrated with per-head temperatures, and a single threshold τ routes rows with confidence above it to the Lightweight model and the rest to Agentic. On out-of-fold data, the threshold was chosen so that the Wilson 95% upper bound on the share of Lightweight-routed requests that should have gone elsewhere stays within 10%. A 5% target could not be certified, and 7.5% was certified only for the simple minimum rule. On the held-out test split, the frozen configuration sent 82 requests to Lightweight with 3 errors (3.7%, upper bound 10.2%). Because the labels are synthetic, the weights and τ are provisional and will be refit on a human-verified gold set.

## 11. Files

`config/confidence.json` (frozen config), `freeze_config.py`, `run_test.py`, `test_result.json`, `oof_analysis.py`, `oof_strategies.csv`, `oof_gates.csv`, `risk_coverage_oof.png`, `audit_list.csv`, `oof_noise_sensitivity.py`, `HANDOFF.md`.
