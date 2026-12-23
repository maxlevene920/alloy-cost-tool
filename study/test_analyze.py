import unittest

from analyze import paired, wilson


class Analyze(unittest.TestCase):
    def test_known_values(self):
        lo, hi = wilson(5, 10)
        self.assertAlmostEqual(lo, .2366, 3); self.assertAlmostEqual(hi, .7634, 3)
        self.assertEqual(paired([1] * 5 + [0], [0] * 5 + [1]), (5, 1, 2 * 7 / 64))
        self.assertEqual(paired([1, 0], [1, 0]), (0, 0, 1))
