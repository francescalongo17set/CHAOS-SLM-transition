"""Tests for the bound and tau code in oof_analysis.py (no data needed). Run: .venv/bin/python -m unittest test_oof_analysis"""
import unittest

import numpy as np

import oof_analysis as O


class BoundTests(unittest.TestCase):
    def test_wilson_matches_progress_note(self):          # about 190 clean rows give a Wilson 95% bound of 2%
        self.assertAlmostEqual(O.wilson_ub(0, 190), 0.0199, places=3)
        self.assertEqual(O.wilson_ub(0, 0), 1.0)

    def test_clopper_pearson_known_value(self):           # k=0: 1 - 0.025**(1/n)
        self.assertAlmostEqual(O.cp_ub(0, 100), 1 - 0.025 ** 0.01, places=6)
        self.assertEqual(O.cp_ub(5, 5), 1.0)

    def test_tau_sends_the_largest_certified_prefix_and_respects_ties(self):
        s = np.array([0.99] * 100 + [0.9] * 100 + [0.5] * 50)
        u = np.array([0] * 100 + [0] * 99 + [1] + [1] * 50)
        tau, sent, bad = O.choose_tau(s, u, 0.05, O.wilson_ub)
        self.assertEqual((sent, bad), (200, 1))           # cuts only between tied scores, so the whole 0.9 block is sent or not
        self.assertEqual(tau, 0.5)
        self.assertEqual(int((s > tau).sum()), sent)       # confidence > tau sends exactly those rows

    def test_tau_none_when_nothing_is_certifiable(self):
        self.assertIsNone(O.choose_tau(np.linspace(1, 0, 40), np.ones(40, dtype=int), 0.05, O.wilson_ub))

    def test_nested_never_uses_the_held_out_fold_to_pick_tau(self):
        s = np.concatenate([np.linspace(1, 0.5, 300)] * 2)
        u = np.concatenate([np.zeros(300, dtype=int)] * 2)
        fo = np.array([0] * 300 + [1] * 300)
        sent, bad = O.nested(s, u, fo, 0.05, O.wilson_ub)
        self.assertEqual(bad, 0)
        self.assertGreater(sent, 0)


if __name__ == "__main__":
    unittest.main()
