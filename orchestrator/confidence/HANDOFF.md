# Handoff: confidence score and τ for Laya

Branch `orchestrator/confidence` (rebased on main after PR #11). Nothing is pushed. Last commit: `01f8615`.
Read `PROGRESS.md` for the original plan and rules. This file records what happened after step 4 and where to resume.

## Goal
A confidence score and a threshold τ for the Laya router. Confidence > τ goes to Lightweight, ≤ τ goes to Agentic. The unsafe rate among Lightweight-routed rows must stay within tolerance (owner set **5%**), backed by a 95% upper bound.
Unsafe = the model sends the row to Lightweight, but the gold route is not lightweight.

## Rules (from PROGRESS.md, still binding)
- Do not tune on test. Do not regenerate the test log. Never hand-edit gold data files.
- The test split has not been read by any code. It is read once, at step 6.

## Done
| Step | What | Where |
|---|---|---|
| 4a | 5 family-grouped folds over train+validation (2,390 rows, 120 families). Grouping by family only, because adding bundle_id and pair_id collapses the data into 9 components. 149/925 bundles and 44/358 pairs straddle folds. | `build_oof_folds.py`, `oof_folds.json` |
| 4b | One Laya model per fold (laya-ft-multilingual-a recipe, epoch fixed at 4, seed 0, about 80% of the data), scored on its held-out fold. All 5 folds valid. | `oof_laya.py`, `make_bundle_oof.py`, `kaggle_oof_laya.ipynb`, `test_oof_laya.py`, `oof_diagnose.py`, `oof_runs/fold-0..4/` |
| 5 | Analysis: leave-one-fold-out (LOFO) temperatures, strategies A–F plus the D* grid, certified τ with a nested check, gates, family bootstrap. | `oof_analysis.py`, `test_oof_analysis.py`, `oof_strategies.csv`, `oof_gates.csv`, `risk_coverage_oof.png` |
| 5b | Label audit pack and noise sensitivity (uncommitted, see below). | `oof_audit.py`, `audit_list.csv/.md`, `oof_noise_sensitivity.py` |

Commits: 7abf9f3, 2d1aa5c, eda1ae8, 003bfca, 01f8615.

## Uncommitted files
`audit_list.csv`, `audit_list.md` (contain the user's verdicts), `oof_audit.py`, `oof_noise_sensitivity.py`. Commit them when the user asks.

## Key results (pooled OOF, 5% tolerance, as measured)
- 885 rows predicted Lightweight, 152 unsafe (17.2%). Per-fold unsafe rate ranges from 8.6% to 30.5%.
- **No formula certifies 5% as measured.** A_min, B_mean, C_geo, D_wgeo 3:1:2 and E_route are statistically indistinguishable (paired family bootstrap against A). F (stacked) is unreliable, a pooling artifact. A_min is the simplest.
- Certified, as measured:
  - 7.5%: A_min τ ≈ 0.9163, about 49% coverage, nested rate 7.5% on 307 rows.
  - 10%: A_min τ ≈ 0.8746, about 63% coverage, nested rate 7.45% on 537 rows.
- Logged probabilities are temperature-scaled with T=5 and rounded to 4 decimals. `confidence.retemper` undoes this. τ ties at plateaus (63 rows tied at 0.9449), so τ is cut at tie boundaries only.

## Refuse gate (open decision)
- Out-of-scope refusals are the other failure. 66 false refusals, of which 31 are gold lightweight with high confidence (median 0.93), so no gate catches those.
- Escalating refused rows to Agentic when P(out_of_scope) ≤ 0.6 escalates 19 rows (12 wrongly refused, 7 correct). At ≤ 0.7 it escalates 32 (19 and 13).
- The user observed that quick_replies are often flagged out_of_scope at 50–60% confidence, which fits the gate. The user has **not yet decided** whether to adopt it as an operating mode. If yes, select its cutoff out-of-fold, like τ.

## Label audit (the ongoing question)
`audit_list.csv` has 86 rows. Group 1 is the top 20 most confident unsafe rows by A. Group 2 is the 66 false refusals. The user judged 7 of group 1 and declined to judge the rest.

| Verdict | Rows |
|---|---|
| gold_wrong | orc-001762, orc-002172, orc-001123 |
| model_wrong | orc-002071, orc-002061, orc-002030 |
| ambiguous (the typo "ambigous" is accepted) | orc-001328 |

- Applying the 3 gold_wrong verdicts literally: unsafe falls from 152 to 149. A_min becomes certifiable at 5% with τ ≈ 0.9304, 326 rows sent (37% coverage), 8 unsafe (8/326 is just under 5%). D is not certifiable. At 7.5%, τ ≈ 0.9072 with 53% coverage.
- **This is fragile.** Only the top rows were corrected. Errors in the other direction (gold lightweight that should be agentic, with the model agreeing) are invisible. 3 of 7 is a noise share with a roughly 16–75% interval, taken from the most confident rows.
- Noise what-if (random share f of unsafe rows are label errors), 5% for A_min is certifiable in 6% / 35% / 77% / 96% of draws at f = 10 / 20 / 30 / 43%. At 7.5% it is always certifiable.
- Region the 5% claim would cover: confidence > 0.9304, 326 rows, 11 unsafe. 7 are judged. **4 are unjudged:** orc-001785 (refuse, 0.9436), orc-001143 (agentic, 0.9436), orc-001990 (quick_reply, 0.9369), orc-002155 (agentic, 0.9359). They are counted as unsafe now.
- A question was put to the user: judge those 4, or go straight to freezing with 7.5% as the headline. **No answer yet.**

## Decision on retraining
Not now. Order of preference: finish the audit, then consider a label-corrections file (needs owner sign-off, never hand-edit gold), then target the complexity head, and use the gates in the meantime.

## Next steps
1. Get the user's answer on the 4 rows and on the refuse gate.
2. Rerun `oof_noise_sensitivity.py`, `oof_analysis.py` (defaults give the committed CSVs) with any new verdicts.
3. **Step 6:** freeze `config/confidence.json`. It records formula, weights, temperatures, θ, τ, split, date, seed and package versions. Then run the test split **once**. Confirm with the user first.
4. **Step 7:** write `RESULTS.md` with the comparison table, τ and its bound, the single test result, and the WP3 paragraph.
   - Headline: 7.5% holds with no label corrections. 5% is conditional on the audit.
   - Caveats: family-only folds (bundle and pair leakage), 80%-data models, nondeterministic training (fold 1 hit the collapse guard once and passed on rerun), a single reader for the audit, and label noise.
5. Update `PROGRESS.md` with the OOF results (it still shows step 4b as "not run").
6. **Step 8** (dispatcher patch behind a flag) only if the team agrees.

## How to run
- Python: `.venv/bin/python` in this folder (gitignored venv, pyyaml installed).
- Tests: `.venv/bin/python -m pytest test_oof_laya.py test_oof_analysis.py`.
- Analysis: `.venv/bin/python oof_analysis.py [--tolerance 0.05] [--boot N] [--seed S]`. If you run other tolerances, restore the committed CSVs afterwards.
- Audit pack: `.venv/bin/python oof_audit.py --top 20` (this **overwrites** `audit_list.csv`, including the verdicts, so back it up first).
- Kaggle: `python make_bundle_oof.py`, upload `dist/laya-oof-bundle/` as a private Dataset, and run `kaggle_oof_laya.ipynb` on a T4. A fold takes about 15 min. A blocked fold writes `BLOCKED.txt`, and finished folds are skipped on rerun.

## Gotchas
- MacOS `sed -i` fails, so use Python for scripted edits.
- `oof_runs/fold-*/data/` and `dist/` are gitignored.
- Pushing the rebased branch needs `--force-with-lease`. Not requested yet.
