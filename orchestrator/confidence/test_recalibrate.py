"""Plumbing tests for recalibrate.py (pure functions, no model, no data files)."""
import math
import unittest

import numpy as np

import recalibrate as R


class Bounds(unittest.TestCase):
    def test_wilson_known_value(self):
        self.assertAlmostEqual(R.wilson_ub(0, 100), 0.0370, places=3)
        self.assertEqual(R.wilson_ub(0, 0), 1.0)

    def test_cp_at_least_wilson_for_small_k_and_zero_case(self):
        self.assertAlmostEqual(R.cp_ub(0, 100), 1 - 0.025 ** (1 / 100), places=4)   # exact: (1-p)^n = alpha
        self.assertEqual(R.cp_ub(5, 5), 1.0)


class Tau(unittest.TestCase):
    def test_cuts_only_at_ties_and_respects_tolerance(self):
        s = np.array([0.99] * 20 + [0.98] * 20 + [0.9, 0.5])
        u = np.array([0] * 40 + [1, 1])
        tau, sent, bad = R.choose_tau(s, u, 0.1)
        self.assertEqual((sent, bad), (40, 0))          # cut at the tie boundary, before the first unsafe row
        self.assertTrue(R.both_ub(bad, sent) <= 0.1)
        self.assertEqual(sum(s > tau), sent)

    def test_none_when_nothing_certifiable(self):
        self.assertIsNone(R.choose_tau(np.array([0.9, 0.8]), np.array([1, 1]), 0.05))


class Auroc(unittest.TestCase):
    def test_perfect_and_tied(self):
        self.assertEqual(R.auroc(np.array([0.9, 0.8, 0.2]), np.array([0, 0, 1])), 1.0)
        self.assertEqual(R.auroc(np.array([0.5, 0.5]), np.array([0, 1])), 0.5)


def _row(i, group, p_gold, gold="in_scope"):
    probs = lambda k, labs: {l: (k if l == labs[0] else (1 - k) / (len(labs) - 1)) for l in labs}
    return {"id": i, "group": group, "gold_route": "lightweight",
            "gold": {R.HEADS[0]: "in_scope", R.HEADS[1]: "product_policy_analysis", R.HEADS[2]: "simple"},
            "raw": {R.HEADS[0]: probs(p_gold, ["in_scope", "out_of_scope", "quick_reply"]),
                    R.HEADS[1]: probs(p_gold, ["product_policy_analysis", "comparison", "none"]),
                    R.HEADS[2]: probs(p_gold, ["simple", "complex"])}}


class Folds(unittest.TestCase):
    def test_groups_never_split_and_all_rows_get_a_fold(self):
        rows = [_row(f"r{i}", f"g{i % 11}", 0.9) for i in range(110)]
        sizes, n_groups = R.make_folds(rows)
        self.assertEqual(n_groups, 11)
        self.assertEqual(sum(sizes), 110)
        for g in {r["group"] for r in rows}:
            self.assertEqual(len({r["fold"] for r in rows if r["group"] == g}), 1)


class Temperature(unittest.TestCase):
    def test_overconfident_model_gets_T_above_one_and_calibrated_one_stays_near_one(self):
        rng = np.random.default_rng(0)
        over = []
        for i in range(400):                      # model says 0.99 but is right only 80% of the time
            r = _row(f"o{i}", "g", 0.99)
            if rng.random() > 0.8:
                r["gold"][R.HEADS[0]] = "out_of_scope"
            over.append(r)
        self.assertGreater(R.fit_T(over, R.HEADS[0]), 1.5)
        ok = []
        for i in range(2000):                     # says 0.8 and is right 80% of the time
            r = _row(f"c{i}", "g", 0.8)
            if rng.random() > 0.8:
                r["gold"][R.HEADS[0]] = "out_of_scope"
            ok.append(r)
        self.assertAlmostEqual(R.fit_T(ok, R.HEADS[0]), 1.0, delta=0.2)


class Scores(unittest.TestCase):
    def test_wgeo_between_min_and_max_and_equal_weights_is_geometric_mean(self):
        rows = [{"top": [0.9, 0.5, 0.8]}]
        self.assertAlmostEqual(R.score(rows, (1, 1, 1))[0], math.exp((math.log(.9) + math.log(.5) + math.log(.8)) / 3))
        self.assertEqual(R.score(rows, "min")[0], 0.5)
        self.assertTrue(0.5 <= R.score(rows, (5, 1, 5))[0] <= 0.9)


if __name__ == "__main__":
    unittest.main()
