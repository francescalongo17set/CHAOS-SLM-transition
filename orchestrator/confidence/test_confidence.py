import math, unittest
from confidence import *

S = {"in_scope": 0.8, "out_of_scope": 0.15, "quick_reply": 0.05}
F = {"regulatory_consultation": 0.1, "product_policy_analysis": 0.6, "comparison": 0.1, "ibip_screening": 0.1, "client_drafting": 0.05, "none": 0.05}
C = {"simple": 0.7, "complex": 0.3}


class T(unittest.TestCase):
    def test_min_le_geo_le_mean(self):
        a, c, b = conf_min(S, F, C), conf_geo(S, F, C), conf_mean(S, F, C)
        self.assertLessEqual(a, c); self.assertLessEqual(c, b)

    def test_geo_is_exp_mean_nll(self):
        nll = -(math.log(0.8) + math.log(0.6) + math.log(0.7)) / 3
        self.assertAlmostEqual(conf_geo(S, F, C), math.exp(-nll))

    def test_wgeo_equal_weights_is_geo(self): self.assertAlmostEqual(conf_wgeo(S, F, C, (1, 1, 1)), conf_geo(S, F, C))

    def test_route_posterior_sums_to_one(self):
        self.assertAlmostEqual(sum(route_posterior(S, F, C).values()), 1.0)

    def test_route_lightweight_value(self):
        self.assertAlmostEqual(conf_route(S, F, C), 0.8 * (1 - 0.15) * (1 - 0.3))

    def test_retemper_keeps_argmax_and_sums(self):
        for f in (0.5, 1.0, 2.0):
            r = retemper(F, f); self.assertAlmostEqual(sum(r.values()), 1.0); self.assertEqual(max(r, key=r.get), max(F, key=F.get))
        self.assertTrue(all(abs(retemper(F, 1.0)[k] - F[k]) < 1e-12 for k in F))

    def test_scope_gate(self):
        self.assertTrue(scope_gate(S, 0.1)); self.assertFalse(scope_gate(S, 0.2))

    def test_stack_features_shape(self): self.assertEqual(len(stack_features(S, F, C, "selected")), 3); self.assertEqual(len(stack_features(S, F, C, "posterior")), 3)


if __name__ == "__main__": unittest.main()
