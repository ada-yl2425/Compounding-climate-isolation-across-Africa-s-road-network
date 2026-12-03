from decimal import Decimal, localcontext
import unittest
import numpy as np
from hpc.result3_robustness49 import (
    score_values,
    stable_pair_difference,
    rank_metrics,
    specs,
)


class Result3FormulaChecks(unittest.TestCase):
    def test_stable_objective_difference_against_decimal(self):
        p = np.array([2.000000000001, 3.0, 0.0001, 1.0])
        r = np.array([2.0, 2.0, 0.0002, 1.0])
        for exponent in [1, 2]:
            with localcontext() as ctx:
                ctx.prec = 60
                expected = np.array(
                    [
                        float(
                            Decimal.from_float(float(b)) ** (-exponent)
                            - Decimal.from_float(float(a)) ** (-exponent)
                        )
                        for a, b in zip(p, r)
                    ]
                )
            np.testing.assert_allclose(
                stable_pair_difference(p, r, exponent), expected, rtol=2e-15, atol=1e-20
            )

    def test_score_eta_is_not_distance_beta(self):
        # One road carries two OD contributions, each population product=1.
        times = np.array([1.0, 2.0])
        ni_beta2 = np.sum(1 / times**2)
        true_ni_beta15 = np.sum(1 / times**1.5)
        self.assertNotAlmostEqual(true_ni_beta15, ni_beta2**1.5)
        names = {s["name"] for s in specs()}
        self.assertIn("beta1.5_product_eta1", names)
        self.assertIn("beta2_product_eta1.5", names)
        self.assertEqual(len(names), 15)
        ni = np.array([0.0, 1.0, 2.0])
        cv = np.array([3.0, 2.0, 1.0])
        normalized = score_values(ni, cv, "product", 1.5)
        np.testing.assert_allclose(normalized, (ni / 2) ** 1.5 * (cv / 3))

    def test_rank_ties_are_stable_and_zero_membership_exposed(self):
        ids = np.array(["c", "b", "a"])
        base = np.array([1.0, 0.0, 0.0])
        other = np.array([0.0, 1.0, 0.0])
        m = rank_metrics(base, other, ids, 2)
        self.assertEqual(m["intersection"], 1)
        self.assertEqual(m["same_k_overlap"], 0.5)
        self.assertEqual(m["baseline_positive_score_in_top_k"], 1)


if __name__ == "__main__":
    unittest.main()
