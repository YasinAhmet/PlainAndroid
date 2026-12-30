import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from plainfps import ring  # noqa: E402


class Numbers(unittest.TestCase):
    def test_steady(self):
        t = [100 + i / 60 for i in range(1201)]
        s = ring.stats(t, t[-1])
        for k in ("avg", "low1", "low01"):
            self.assertAlmostEqual(s[k], 60, places=3)
        self.assertAlmostEqual(s["now"], 60, delta=1)
        for _, v in ring.per_second(t, 90, t[-1], 0.5):
            self.assertAlmostEqual(v, 60, delta=2)

    def test_lows(self):
        t = [0.0]
        for i in range(1000):
            t.append(t[-1] + (0.05 if i % 100 == 0 else 0.01))
        s = ring.stats(t, t[-1])
        self.assertAlmostEqual(s["low1"], 20)
        self.assertAlmostEqual(s["worst"], 50)

    def test_few(self):
        self.assertIsNone(ring.stats([], 5)["now"])
        self.assertIsNone(ring.stats([1.0], 5)["avg"])
        self.assertEqual(ring.per_second([], 0, 5, 1), [])


if __name__ == "__main__":
    unittest.main()
