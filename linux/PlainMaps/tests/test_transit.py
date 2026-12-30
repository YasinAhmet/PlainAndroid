"""The journey planner against a plain search that tries everything, on small random networks, and by hand on one line of thought each."""
import random
import sys
import threading
import unittest
from array import array
from math import cos, hypot
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from plainmaps import journeys as J  # noqa: E402
from plainmaps.db import Mode  # noqa: E402
from plainmaps.native import lib  # noqa: E402

KLAT, KLON = 111_320.0, 111_320.0 * 0.7547095802227720  # at 41°


def network(stops, patterns):
    """[stops]: (x, y) in metres; [patterns]: (line, mode, stops, how far along, trips, bands)."""
    n = J.Network.__new__(J.Network)
    n.lat, n.lon = array("d", (41 + y / KLAT for _, y in stops)), array("d", (29 + x / KLON for x, _ in stops))
    n.name, n.of, n.hub, n.labels, n.lock = [f"s{i}" for i in range(len(stops))], [None] * len(stops), bytearray(len(stops)), {}, threading.Lock()
    n.patterns = [J.Pattern(None, 0, line, line, line, mode, 0, st, far, trips, bands) for line, mode, st, far, trips, bands in patterns]
    n._build()
    return n


def place(x, y):
    return 41 + y / KLAT, 29 + x / KLON


def trip_time(start, dur, far, j):
    return start + dur * far[j] // far[-1]


def slowly(stops, patterns, a, b, t, rides, margin, day, back=False):
    """The earliest arrival at b for leaving a at t, or with [back] the latest start for being there by t: every trip, tried in turn."""
    def metres(p, q):
        (la, lo), (a, o) = place(*p), place(*q)
        return hypot((la - a) * KLAT, (lo - o) * KLAT * cos(la * 0.017453292519943295))

    def walk(p, q):
        return int(metres(p, q) * 0.975)
    near = [[j for j, q in enumerate(stops) if metres(p, q) <= 250] for p in stops]
    trips = [(st, [trip_time(s + d * 86400, dur, far, j) for j in range(len(st))]) for _, _, st, far, tr, _ in patterns for days, s, dur in tr for d in (-1, 0, 1) if days >> (day + d) % 7 & 1]
    inf = 10 ** 9
    if not back:
        at, best = {i: t + walk(p, a) for i, p in enumerate(stops) if metres(p, a) <= 500}, inf
        for _ in range(rides):
            got = {}
            for st, times in trips:
                on = False
                for s, x in zip(st, times):
                    if on:
                        got[s] = min(got.get(s, inf), x)
                    on = on or at.get(s, inf) <= x
            for s, x in got.items():
                if metres(stops[s], b) <= 500:
                    best = min(best, x + walk(stops[s], b))
                for q in near[s]:
                    at[q] = min(at.get(q, inf), x + walk(stops[s], stops[q]) + margin)
        return best if best < inf else None
    drop, best = {i: t - walk(p, b) for i, p in enumerate(stops) if metres(p, b) <= 500}, -inf
    for _ in range(rides):
        got = {}
        for st, times in trips:
            on = False
            for s, x in zip(reversed(st), reversed(times)):
                if on:
                    got[s] = max(got.get(s, -inf), x)
                on = on or drop.get(s, -inf) >= x
        for s, x in got.items():
            if metres(stops[s], a) <= 500:
                best = max(best, x - walk(stops[s], a))
            for q in near[s]:
                drop[q] = max(drop.get(q, -inf), x - walk(stops[s], stops[q]) - margin)
    return best if best > -inf else None


def ask(n, a, b, t, arrive=False, rides=4, margin=60, day=2, r=500):
    q = lib.pt_plan(n.h, day, *place(*a), *place(*b), r, r, t, arrive, 0, rides, 255, margin)
    if not q:
        return None
    try:
        return J._text(lib.pt_journeys(q, 8))
    finally:
        lib.pt_plan_free(q)


class Random(unittest.TestCase):
    def test_first_and_last(self):
        """The two waves are exact, and what is shown can be ridden."""
        rnd, found = random.Random(7), 0
        for case in range(250):
            stops = [(rnd.randrange(0, 4000), rnd.randrange(0, 3000)) for _ in range(40)]
            patterns = []
            for l in range(rnd.randrange(4, 14)):
                st = rnd.sample(range(40), rnd.randrange(2, 9))
                far = [0]
                for _ in st[1:]:
                    far.append(far[-1] + rnd.randrange(100, 900))
                trips = [(rnd.choice((127, 31, 96, 4)), rnd.randrange(5 * 3600, 26 * 3600), rnd.randrange(300, 4000)) for _ in range(rnd.randrange(1, 30))]
                patterns.append((f"L{l}", rnd.choice((Mode.BUS, Mode.METRO, Mode.FERRY)), st, far, trips, []))
            n = network(stops, patterns)
            a, b, t = stops[rnd.randrange(40)], stops[rnd.randrange(40)], rnd.randrange(6 * 3600, 23 * 3600)
            rides, margin, day = rnd.randrange(1, 5), rnd.choice((0, 60, 180)), rnd.randrange(7)
            r = ask(n, a, b, t, False, rides, margin, day)
            want = slowly(stops, patterns, a, b, t, rides, margin, day)
            self.assertEqual(r and r["first"], want, case)
            for back in (False, True):
                r = ask(n, a, b, t, back, rides, margin, day)
                if not r:
                    continue
                if not back:
                    late = slowly(stops, patterns, a, b, 28 * 3600, rides, margin, day, True)
                    self.assertEqual(r["last"], -1 if late is None else late, case)
                else:
                    self.assertIsNotNone(slowly(stops, patterns, a, b, t, rides, margin, day, True))
                for j in r["journeys"]:
                    found += 1
                    self.check(n, patterns, j, margin, day)
                    self.assertTrue(j["arrive"] <= t if back else j["leave"] >= t)
                    self.assertLessEqual(len(j["legs"]), rides)
        self.assertGreater(found, 300)

    def check(self, n, patterns, j, margin, day):
        t, walk = j["leave"], 0
        for i, l in enumerate(j["legs"]):
            _, _, st, far, trips, _ = patterns[l["p"]]
            self.assertLess(l["i"], l["j"])
            self.assertEqual(l["at"], t + l["walk"])
            self.assertGreaterEqual(l["dep"], l["at"] + (margin if i else 0))
            self.assertIn((l["dep"], l["arr"]), [(trip_time(s + d * 86400, dur, far, l["i"]), trip_time(s + d * 86400, dur, far, l["j"])) for days, s, dur in trips for d in (-1, 0, 1) if days >> (day + d) % 7 & 1])
            t, walk = l["arr"], walk + l["walk"]
        self.assertEqual((j["arrive"], j["walk"]), (t + j["end"], walk + j["end"]))

    def test_boards(self):
        """What to do at a stop: whatever is offered is there no sooner than possible, and the soonest way is among it when changes are safe."""
        n = network([(0, 0), (2000, 0), (4000, 0), (6000, 0)], [
            ("A", Mode.METRO, [0, 1], [0, 1], [(127, 36000 + 600 * i, 300) for i in range(20)], []),
            ("B", Mode.METRO, [1, 2, 3], [0, 1, 2], [(127, 36000 + 1200 * i, 600) for i in range(10)], []),
            ("C", Mode.BUS, [1, 3], [0, 1], [(127, 37500 + 1800 * i, 1200) for i in range(6)], [])])
        r = J.plan(n, place(0, 0), place(6000, 0), 36000, 2)
        j = r.journeys[0]
        self.assertEqual(j.key, "A>B")
        self.assertEqual((j.legs[0].dep, j.legs[1].dep, j.arrive), (36600, 37200, 37800))
        m = j.legs[1].missed
        self.assertEqual(sorted(w.legs[0].ref for w in m), ["B", "C"])
        self.assertEqual([w.arrive for w in m], [38700, 39000])  # the other line first: it is there sooner
        self.assertEqual(j.legs[1].best(37201).dep, 37500)
        self.assertEqual(j.legs[1].best(37200).dep, 37200)
        a = j.legs[0]  # 36000 and 36600 both catch the B at 37200: the planned one; without it the next to come, not the last that will do
        self.assertEqual(a.best(35000).dep, a.dep)
        same = [w for w in a.ways if w.arrive == j.arrive and w.dep != a.dep]
        a.dep = -1
        self.assertEqual(a.best(35000).dep, min(w.dep for w in same + [a.best(35000)]))


class Choices(unittest.TestCase):
    """Two ways from (0, 0) to (6000, 0)."""
    STOPS = [(0, 0), (3000, 0), (6000, 0), (0, 200), (6000, 200)]

    def test_a_safe_change_beats_a_tight_one(self):
        """Being there two minutes sooner is not worth missing an hourly ferry every other time."""
        n = network(self.STOPS, [
            ("bus", Mode.BUS, [0, 1], [0, 1], [(127, 36000, 1200)], []),
            ("ferry", Mode.FERRY, [1, 2], [0, 1], [(127, 37230 + 3600 * i, 600) for i in range(5)], []),
            ("tram", Mode.TRAM, [3, 4], [0, 1], [(127, 36300, 1700)], [])])
        r = ask(n, (0, 100), (6000, 100), 35000, margin=0)
        self.assertEqual(n.patterns[r["journeys"][0]["legs"][0]["p"]].ref, "tram")
        tight = next(j for j in r["journeys"] if len(j["legs"]) == 2)
        self.assertLess(tight["chance"], 50)

    def test_often_is_never_missed(self):
        """A line every two minutes is a sure change however tight."""
        n = network(self.STOPS, [
            ("bus", Mode.BUS, [0, 1], [0, 1], [(127, 36000, 1200)], []),
            ("metro", Mode.METRO, [1, 2], [0, 1], [(127, 36000 + 120 * i, 600) for i in range(60)], [])])
        self.assertGreaterEqual(ask(n, (0, 0), (6000, 0), 35000)["journeys"][0]["chance"], 90)

    def test_headway(self):
        """Every ten minutes: half of that is waited, at the start as well as at a change."""
        n = network(self.STOPS, [("m", Mode.METRO, [0, 2], [0, 1], [], [(127, 21600, 86400, 600, 1200, J.HEADWAY)])])
        j = ask(n, (0, 0), (6000, 0), 36000)["journeys"][0]
        l = j["legs"][0]
        self.assertEqual((l["every"], l["kind"]), (600, J.HEADWAY))
        self.assertGreaterEqual(j["arrive"] - 36000, 1200 + l["wait"])
        self.assertLessEqual(j["arrive"] - 36000, 1200 + 600)
        self.assertIsNone(ask(n, (6000, 0), (0, 0), 36000))

    def test_last_one(self):
        n = network(self.STOPS, [("m", Mode.METRO, [0, 2], [0, 1], [(127, 82800, 1200), (127, 21600, 1200)], [])])
        r = J.plan(n, place(0, 0), place(6000, 0), 80000, 2)
        l = r.journeys[0].legs[0]
        self.assertTrue(l.last)
        self.assertEqual(l.missed[0].dep, 86400 + 21600)
        self.assertEqual(r.last, 82800)

    def test_modes(self):
        n = network(self.STOPS, [("bus", Mode.BUS, [0, 2], [0, 1], [(127, 36600, 1200)], []), ("dolmus", Mode.DOLMUS, [0, 2], [0, 1], [(127, 36300, 1000)], [])])
        self.assertEqual(J.plan(n, place(0, 0), place(6000, 0), 36000, 2, modes=0xFF ^ 1 << Mode.DOLMUS).journeys[0].key, "bus")
        self.assertIsNone(J.plan(n, place(0, 0), place(6000, 0), 36000, 2, modes=1 << Mode.METRO))

    def test_a_trip_that_overtakes(self):
        n = network(self.STOPS, [("bus", Mode.BUS, [0, 2], [0, 1], [(127, 36000, 3600), (127, 36300, 1200)], [])])
        self.assertEqual(ask(n, (0, 0), (6000, 0), 35900)["first"], 37500)


if __name__ == "__main__":
    unittest.main()
