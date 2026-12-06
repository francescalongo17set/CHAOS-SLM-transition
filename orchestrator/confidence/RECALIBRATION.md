# Recalibrating the router confidence on the verified calibration set

Plan: `RESULTS.md` section 9. Input: `evaluation/router_calibration/calibration.jsonl` (300 rows, labels reviewed by Antonio and Francesca).
Nothing here edits `config/confidence.json` (the frozen config) or reads the test split.

## 1. Score the 300 rows with the shipped model (Kaggle T4, about 3 minutes)
1. `python orchestrator/confidence/make_bundle_calibration.py` builds `orchestrator/confidence/dist/laya-calibration-bundle/` (refuses if a row is not verified).
2. Upload that folder as a **private** Kaggle Dataset.
3. Import `kaggle_calibration_laya.ipynb`. Inputs: the bundle Dataset and the private Dataset `ft-laya` (shipped weights, sha256 starts `d0f3f358744a4a5c`; the notebook stops if the weights differ). T4, Internet on. Save & Run All.
4. Download `calibration_log.tgz` from the Output tab, unpack it to `orchestrator/confidence/runs/calibration/` (`calibration.jsonl` + `run.json`).

## 2. Recalibrate (laptop, no GPU, a few seconds)
```
cd orchestrator/confidence
python recalibrate.py --log runs/calibration/calibration.jsonl
```
Writes `recalibration/{recalibration.json, recalibration.md, confidence_recalibrated.json}`. Needs only numpy.
What it does, in a fixed order: per-head temperatures by minimum NLL; weights from a grid fixed in advance (integers 1..6, scope >= complexity >= feature);
tau for tolerances 10%, 7.5% and 5% with the Wilson and Clopper-Pearson 95% bounds; a nested check (everything chosen on four folds, applied to the fifth;
folds grouped by scenario); the frozen config applied unchanged to the same rows; A_min as baseline throughout.

## 3. How to read it
- A tolerance is supported only if tau exists **and** the nested rate is also within it.
- With about 175 gold-lightweight rows and a router that sends part of them to Lightweight, 5% is unlikely to be certifiable (needs roughly 300 Lightweight rows). Say so instead of forcing it.
- The questions are human-reviewed but still synthetic and written by one generator: trust rankings and the direction of the temperature change more than absolute levels.
- `confidence_recalibrated.json` is a **proposal**. Replace the frozen config only by a team decision, and keep the old file in git history.
- Tests: `python -m unittest test_recalibrate`.
