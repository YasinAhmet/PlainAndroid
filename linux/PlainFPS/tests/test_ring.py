import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from plainfps import history, ring, x11  # noqa: E402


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

    def test_totals(self):
        f = ring.Frames()
        t = 0.0
        for i in range(100_000):  # longer than what is kept in memory
            f.add(t)
            t += 0.05 if i % 100 == 0 else 0.01
        f.add(t + 60)  # a loading screen
        s = f.total.stats()
        self.assertAlmostEqual(s["low1"], 20, delta=0.1)
        self.assertAlmostEqual(s["avg"], 1 / 0.0104, delta=0.1)
        self.assertAlmostEqual(s["worst"], 50, delta=0.1)
        self.assertLess(f.times[-2] - f.times[0], ring.KEEP + 31)


class X11(unittest.TestCase):
    def test_stamp(self):
        self.assertAlmostEqual(x11.stamp(1000.0123, 1000001), 1000.001)
        late = 2**32 / 1000 + 0.004  # the server's clock starts over between the frame and its copy
        self.assertAlmostEqual(x11.stamp(late, 2**32 - 3), 2**32 / 1000 - 0.003, places=4)

    def test_frames(self):
        def req(minor, window, ms, words=4, op=145):
            return struct.pack("<IBBHI", ms, op, minor, words, window) + bytes(4 * words - 8)
        d = req(5, 7, 10, 22) + req(2, 8, 11) + req(1, 9, 12) + req(1, 9, 13, op=140)
        self.assertEqual(x11.frames(d, x11.WITH_TIME, 0, 145), [(7, 10), (9, 12)])

    def test_two_windows(self):
        s = x11.Source(os.getpid(), "me")
        for i in range(100):
            s.frame(1, i / 100)
            s.frame(2, i / 100)
        self.assertEqual(len(s.times), 100)
        s.frame(2, 5)
        self.assertEqual(s.last, 5)


class History(unittest.TestCase):
    def test_keep(self):
        history.FILE = os.path.join(tempfile.mkdtemp(), "x", "history.jsonl")
        s = x11.Source(os.getpid(), "me")
        for i in range(60 * 20):
            s.frame(1, i / 60)
        self.assertIsNone(history.entry(s))
        for i in range(60 * 20, 60 * 40):
            s.frame(1, i / 60)
        history.add(history.entry(s))
        history.add({**history.entry(s), "game": "new"})
        self.assertEqual([e["game"] for e in history.load()], ["new", s.name])
        self.assertAlmostEqual(history.load()[1]["avg"], 60, delta=0.1)


if __name__ == "__main__":
    unittest.main()
