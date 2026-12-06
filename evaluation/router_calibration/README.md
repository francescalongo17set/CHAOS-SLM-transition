# Router calibration set

300 broker requests with the three Laya labels (scope, feature, complexity), to recalibrate the router confidence: temperatures, head weights and τ (see `orchestrator/confidence/RESULTS.md`, "Next steps").

- **Draft:** written by Claude on 4 Dec 2026 (`verified: false`; the draft file is only in the `slm` branch history).
- **Final:** `calibration.jsonl` (300 rows, `verified: true`, Antonio odd IDs, Francesca even IDs), built from the draft on the team's confirmation that every row was checked and good. The review sheet's Status column was never filled in, so the file was not made by `convert.py`; if a label or a query was edited in the sheet, rebuild with `convert.py`.
- **Review:** Antonio and Francesca check every row in the sheet [Router calibration set - review](https://claude.ai/artifact/4SbXQdkYbBiaaUyVR6Kk3A). The "Read me" tab of the sheet has the rules.
- **Rebuild:** download the sheet as .xlsx, then `python evaluation/router_calibration/convert.py <file>.xlsx`. It writes `calibration.jsonl` only when every row is Reviewed and has valid labels; the route is recomputed with the v2 dispatcher.

| Route | Rows | What |
|---|---|---|
| lightweight | 175 | product lookups (Zurich Salute, Generali Immagina Adesso, 20 follow-ups with history, 10 with a policy selected), 25 simple comparisons, 45 regulatory lookups |
| agentic | 85 | complex analysis, complex comparison, complex regulatory, client drafting, IBIP screening |
| refuse | 25 | out of scope (11 near misses) and 7 leaked unsafe requests |
| quick_reply | 15 | greetings, thanks, capability questions |

Most rows are lightweight or agentic look-alikes because τ only acts on requests the router sends to Lightweight: certifying a 10% unsafe rate with the Wilson bound needs about 100-150 Lightweight-routed rows.

Rules: separate from the golden set (which stays the final check and is never used to tune), no real personal data, no near-duplicates of the router train/validation/test queries (checked with word overlap, threshold 0.6), Zurich Impresa not used (test document).
