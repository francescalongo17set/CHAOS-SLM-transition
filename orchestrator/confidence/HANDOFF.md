# Handoff: confidence score and τ for Laya

Branch `orchestrator/confidence` (rebased on main after PR #11). Nothing is pushed. Updated 3 Dec 2026.
Read `RESULTS.md` for the results and `PROGRESS.md` for the original plan and the findings that corrected the brief.

## Goal
A confidence score and a threshold τ for the Laya router. Confidence > τ goes to Lightweight, ≤ τ goes to Agentic. The unsafe rate among Lightweight-routed rows must stay within tolerance, backed by a Wilson 95% upper bound.
Unsafe = the model sends the row to Lightweight, but the gold route is not lightweight.

## Rules (still binding)
- Do not tune on test. **The test split has now been scored once and `run_test.py` refuses to run again. Do not regenerate it.**
- Never hand-edit gold data files.

## Decisions (owner)
- **Formula:** D, a weighted geometric mean of the top-label probabilities (scope, feature, complexity). Weights **provisional at 5:1:5**, to be refit on a human-verified gold set. Not frozen as final. A_min stays as the baseline.
- **Tolerance:** 10% for now. 5% was not certifiable as measured, and D does not hold at 7.5%.
- **Refuse gate:** left out until there is a gold set.
- The 5% result that depends on the partial label audit is not used as a headline.
- Why D and not A_min: A_min was only the simplest. D uses all three heads and says something explainable. The ranking gain is not statistically significant, and A_min was the steadier formula in the nested check (see `RESULTS.md` §3–4).

## State
| Step | State |
|---|---|
| 4–5. OOF folds, fold models, analysis | Done (`oof_*.py`, `oof_runs/`, `oof_strategies.csv`, `oof_gates.csv`) |
| 5b. Label audit | 7 of 86 rows judged (3 gold_wrong, 3 model_wrong, 1 ambiguous). 4 rows in the 5% region unjudged |
| 6. Freeze config and run test | Done: `config/confidence.json` (`freeze_config.py`), `test_result.json` (`run_test.py`) |
| 7. `RESULTS.md` | Done |
| 8. Dispatcher patch behind a flag | Only if the team agrees |

## Frozen config and test result
- Temperatures (scope, feature, complexity): 7.05, 6.17, 9.67, fitted on all OOF folds. Calibrated = `retemper(retemper(logged, 5.0), 1/T)`.
- τ = 0.9205 at 10% (OOF: 598 of 885 sent, 45 unsafe, nested 8.0% on 578 rows). A_min baseline τ = 0.8687.
- Test: 221 predicted Lightweight, 82 sent by D, 3 unsafe (3.7%), Wilson upper bound 10.2%, so not certified. A_min sent 119 with 6 unsafe (5.0%).
- Coverage fell from 68% (OOF) to 37% (test). Probable causes (not verified): OOF models used 80% of the data and the shipped model used all of it, so the OOF temperatures may over-soften the shipped model. Test may also have a different mix of rows.

## Next steps
1. Collect the human-verified gold set.
2. Recalibrate as in `RESULTS.md` §9: refit temperatures on the shipped model, refit weights on a pre-declared grid, re-derive τ with the Wilson bound and nested check. Keep A_min as the baseline.
3. Revisit the refuse gate with real labels. 31 of the 66 false refusals are gold lightweight with high confidence (median 0.93), so no confidence gate catches them. The likely fix is the labels or the scope head.
4. Optionally judge the 4 unjudged audit rows (orc-001785, orc-001143, orc-001990, orc-002155) or extend the audit beyond the top-confidence tail.
5. Step 8 (dispatcher patch behind a flag) only if the team agrees.

## How to run
- Python: `.venv/bin/python` in this folder (gitignored venv, pyyaml installed).
- Tests: `.venv/bin/python -m pytest test_oof_laya.py test_oof_analysis.py`.
- Analysis: `.venv/bin/python oof_analysis.py [--tolerance 0.05] [--boot N] [--seed S]`. It **overwrites** `oof_strategies.csv`, `oof_gates.csv` and `risk_coverage_oof.png`. If you run other tolerances, restore them with `git checkout` afterwards.
- Freeze config from OOF only: `.venv/bin/python freeze_config.py` (does not read test).
- Audit pack: `.venv/bin/python oof_audit.py --top 20` **overwrites** `audit_list.csv`, including the verdicts, so back it up first.
- Kaggle: `python make_bundle_oof.py`, upload `dist/laya-oof-bundle/` as a private Dataset, and run `kaggle_oof_laya.ipynb` on a T4. A fold takes about 15 min. A blocked fold writes `BLOCKED.txt`, and finished folds are skipped on rerun.

## Gotchas
- MacOS `sed -i` fails, so use Python for scripted edits.
- `oof_runs/fold-*/data/` and `dist/` are gitignored.
- The wide-grid D\* experiment (weights 0–10, no ordering) was an ad hoc script in a scratch folder and is not in the repo. Its numbers are in `RESULTS.md` §3–4.
- Pushing the rebased branch needs `--force-with-lease`. Not requested yet.
