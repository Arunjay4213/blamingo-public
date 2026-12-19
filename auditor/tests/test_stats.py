"""The Wilson interval against values worked out from its formula. Nothing here is a result."""

import unittest

from blamingo_auditor.stats import wilson

# With z = 1.959964 and z² = 3.841459:
# 0 of n gives 0 to z² / (n + z²), and n of n gives n / (n + z²) to 1, so 10 gives 3.841459 / 13.841459 = 0.2775.
# 5 of 10 has centre 0.5 and half = z · √(0.025 + z² / 400) / (1 + z² / 10) = 1.959964 · 0.186021 / 1.384146 = 0.2634.
# 27 of 30 has centre (0.9 + z² / 60) / (1 + z² / 30) = 0.854595 and half = 0.110805.
REFERENCE = {
    (0, 10): (0.0000, 0.2775),
    (10, 10): (0.7225, 1.0000),
    (5, 10): (0.2366, 0.7634),
    (27, 30): (0.7438, 0.9654),
}


class WilsonTest(unittest.TestCase):
    def test_the_interval_matches_the_formula_to_four_decimals(self):
        for (passed, total), (low, high) in REFERENCE.items():
            with self.subTest(passed=passed, total=total):
                found_low, found_high = wilson(passed, total)
                self.assertAlmostEqual(found_low, low, delta=0.00005)
                self.assertAlmostEqual(found_high, high, delta=0.00005)
                self.assertGreaterEqual(found_low, 0.0)
                self.assertLessEqual(found_high, 1.0)

    def test_a_rate_of_nothing_or_of_more_than_all_is_an_error(self):
        for passed, total in ((0, 0), (3, 0), (11, 10), (-1, 10)):
            with self.subTest(passed=passed, total=total):
                with self.assertRaises(ValueError):
                    wilson(passed, total)


if __name__ == "__main__":
    unittest.main()
