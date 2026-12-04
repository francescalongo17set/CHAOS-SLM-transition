# Router recalibration

300 verified rows, 16 scenario groups, fold sizes [75, 60, 57, 54, 54].
Argmax routes to Lightweight: **182** rows, of which **29** unsafe (15.9%) before any tau. Unsafe by gold route: {'agentic': 20, 'refuse': 9}.

Temperatures fitted on these rows (scope, feature, complexity): [6.7782, 5.9436, 8.8083] (frozen config: 7.05, 6.17, 9.67). Head accuracy (argmax): {'scope_check': 0.9067, 'feature_classification': 0.84, 'complexity_estimation': 0.8962}.

**Frozen config on these rows:** tau 0.9205 sends 89 of 182, 4 unsafe (0.0449), Wilson upper bound 0.1099.

| Formula | AUROC | Tolerance | tau | Sent | Unsafe | Wilson UB | CP UB | Nested rate (rows) |
|---|---|---|---|---|---|---|---|---|
| A_min | 0.7399 | 0.1 | 0.9011 | 87 | 3 | 0.0965 | 0.0975 | 0.4091 (22) |
| A_min | 0.7399 | 0.075 | not certifiable | | | | | 0.2308 (13) |
| A_min | 0.7399 | 0.05 | not certifiable | | | | | n/a |
| D_5:1:5 (frozen weights) | 0.7622 | 0.1 | 0.9334 | 86 | 3 | 0.0976 | 0.0986 | 0.1562 (32) |
| D_5:1:5 (frozen weights) | 0.7622 | 0.075 | not certifiable | | | | | 0.2941 (17) |
| D_5:1:5 (frozen weights) | 0.7622 | 0.05 | not certifiable | | | | | n/a |
| D*_grid 6:1:6 | 0.7634 | 0.1 | 0.9372 | 75 | 2 | 0.0921 | 0.093 | 0.2 (35) |
| D*_grid 6:1:6 | 0.7634 | 0.075 | not certifiable | | | | | 0.2941 (17) |
| D*_grid 6:1:6 | 0.7634 | 0.05 | not certifiable | | | | | n/a |

Reading guide: a tolerance is supported only if tau exists AND the nested rate is also within it. Weights come from a fixed grid; the AUROC gain over A_min is not a significance test. Labels are human-reviewed but still synthetic questions: trust rankings more than absolute levels.
