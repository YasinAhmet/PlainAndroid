"""How likely fish are by month and depth, the lakes' depths, the pictures, the advice and the weather: the Android app's FishScoreTest and AdviceTest."""
from datetime import date, timedelta
import json
import math
from math import isnan
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from plainmaps import advice, depth, fishart, fishing, geo, store, weather

DAY = date(2026, 11, 15)


def point(w, wind=10, gust=20, rain=0, code=2, wave=None, cloud=30, fall=0):
    def all(v):
        return [v] * 168
    r, s = advice.sun(w.lat, w.lon, DAY)
    return weather.Data(0, [weather.Point(w.lat, w.lon, DAY, [r] * 7, [s] * 7, None if wave is None else all(wave), temp=all(12), rain=all(rain), cloud=all(cloud), wind=all(wind),
                                          dir=all(45), gust=all(gust), press=[1015 - fall * i for i in range(168)], code=all(code))])


class Likely(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = fishing.Guide()

    def c(self, id, day, month, *at):
        return self.g.fish[id].chance((day, month), at)

    def test_months(self):
        for x in self.g.fish.values():
            self.assertTrue(len(x.months) == 12 and all(len(m) == 12 and i in self.g.by_id for i, m in x.months_at.items()), x.id)
            for m in range(1, 13):  # no jump from day to day, over the new year too
                self.assertLessEqual(abs(x.chance((30, m)) - x.chance((1, m % 12 + 1))), 10, x.id)
        self.assertGreaterEqual(self.c("lufer", 15, 11), 95)
        self.assertLess(self.c("lufer", 15, 3), 30)
        self.assertGreater(self.c("hamsi", 1, 1, "karadeniz"), 90)
        self.assertLess(self.c("hamsi", 1, 7, "karadeniz"), 30)
        self.assertGreater(self.c("palamut", 15, 12, "ege"), self.c("palamut", 15, 12, "marmara"))

    def test_depth_fit(self):
        lufer, karagoz, hake = (self.g.fish[i] for i in ("lufer", "karagoz", "bakalyaro"))
        self.assertEqual(lufer.fits(900), 1)
        self.assertLess(karagoz.fits(900), .05)
        self.assertEqual((karagoz.fits(12), karagoz.fits(0), karagoz.fits(None)), (1, 1, 1))
        self.assertLess(hake.fits(10), .5)
        self.assertEqual(self.g.around(40.73, 29.6), ["izmit", "marmara"])
        self.assertEqual(self.g.around(40.7172, 30.242), ["sapanca"])

    def test_lakes(self):
        for w in self.g.waters:
            if w.kind == "lake" and w.id != "marmarag":
                self.assertTrue(depth.lake(w.lat, w.lon), w.id)
        s, o = self.g.by_id["sapanca"], self.g.by_id["omerli"]
        self.assertTrue(25 < depth.lake(s.lat, s.lon) < 56)
        self.assertTrue(250 < depth.lake(38.6, 42.9) < 460)
        self.assertLess(depth.lake(38.75, 33.35) or 0, 2)
        self.assertIsNone(depth.lake(40.6, 30.24))
        self.assertIsNone(depth.lake(41.0, 29.0))
        self.assertTrue(depth.measured(36.5546, 32.1696) and not depth.measured(s.lat, s.lon))
        self.assertGreater(depth.lake(41.0597, 29.36), depth.lake(o.lat, o.lon) * .5)

    def test_pictures(self):
        for id in self.g.fish:
            x, m = fishing.look(id), fishing.marks(id)
            self.assertTrue(fishart.exists(id) and x and x.note and int(x.most) > 5 and len(m) == 3, id)
            p = fishart.numbers(m, 330, 154, 22)
            for a in range(3):
                self.assertTrue(11 <= p[a][0] <= 319, id)
                for b in range(a):
                    self.assertTrue(p[a][1] != p[b][1] or abs(p[a][0] - p[b][0]) >= 21.9, id)
        # no number hides what it or another one points at
        for id in [*self.g.fish, *("b_" + i for i in self.g.wiki)]:
            for w in (320, 340, 380, 520):
                m, h = fishing.marks(id), w * 560 / 1200
                p = fishart.numbers(m, w, h, 23)
                for a, (x, y) in enumerate(p):
                    self.assertTrue(11 <= x <= w - 11 and 11 <= y <= h - 11, id)
                    self.assertTrue(all(math.dist((x, y), (u * w, v * h)) > 13 for u, v, _ in m), (id, w, a + 1))
                    self.assertTrue(all(math.dist((x, y), q) > 19 for q in p[:a]), (id, w, a + 1))
        self.assertEqual(self.g.wiki["dropshot"].both, "Drop shot")


class Advice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = fishing.Guide()
        cls.w = cls.g.by_id["m_rumeli"]

    def test_sun(self):
        for d, r, s in ((date(2026, 6, 21), 5.55, 20.65), (date(2026, 12, 30), 8.47, 17.75)):
            a, b = advice.sun(41, 29, d)
            self.assertAlmostEqual(a, r, delta=.15)
            self.assertAlmostEqual(b, s, delta=.15)

    def test_season(self):
        d = advice.day(self.g, self.w, DAY)
        self.assertGreaterEqual(d.score, 70)
        self.assertIsNone(d.sky)
        self.assertGreaterEqual(advice.day(self.g, self.w, DAY, None, 12).start, 12)
        self.assertIsNone(advice.day(self.g, self.w, DAY, None, 23))
        s = self.g.by_id["sapanca"]
        june, january = advice.day(self.g, s, date(2026, 6, 25)), advice.day(self.g, s, date(2027, 1, 10))
        self.assertGreater(june.score, january.score + 20)
        self.assertNotIn("turna", [f.id for f, _ in january.fish])

    def test_weather(self):
        def day(**k):
            return advice.day(self.g, self.w, DAY, point(self.w, **k))
        fine = day()
        self.assertIsNone(fine.danger)
        self.assertEqual(fine.sky.wind, 10)
        self.assertLess(day(wind=33, gust=50).score, fine.score - 20)
        self.assertLess(day(rain=4).score, fine.score - 20)
        self.assertGreaterEqual(day(fall=.4).score, fine.score)
        for bad in (dict(gust=75), dict(code=95), dict(wave=2.6)):
            d = day(**bad)
            self.assertTrue(d.score == 0 and d.danger)
        for id, rough in (("levrek", True), ("kefal", False)):
            a, b = (advice.weather(self.g.fish[id], point(self.w, wave=x).points[0], 40) for x in (.8, .1))
            self.assertEqual(a > b, rough)
        one = point(self.w)
        one.points[0].gust[fine.start + 1] = 80
        d = advice.day(self.g, self.w, DAY, one)
        self.assertTrue(d.score > 0 and not d.start <= fine.start + 1 < d.end and d.tips)
        self.assertIsNone(advice.day(self.g, self.w, DAY + timedelta(days=8), point(self.w)).sky)

    def test_places(self):
        l = advice.places(self.g, self.g.waters, DAY, None, 41, 29)
        self.assertTrue(len(l) > 50 and not any(d.water.kind == "sea" or d.water.id in advice.ASK for d in l))
        self.assertLess(geo.dist(41, 29, l[0].water.lat, l[0].water.lon), 60_000)
        for m in range(1, 13):
            for d in advice.places(self.g, self.g.waters, date(2027, m, 10), None, 41, 29):
                self.assertTrue(0 <= d.score <= 100 and 2 <= d.end - d.start <= 3 and d.end <= 24 and d.fish)
                self.assertFalse([f.id for f, _ in d.fish if f.id in advice.NOT or f.closed_now(d.water.lat, d.water.lon, (10, m))])
        p = weather.places(self.g.waters)
        self.assertTrue(30 <= len(p) <= 100 and {c for *_, c in p} == {True, False})

    def answer(self):
        def n(v):
            return [v] * 48
        return {"hourly": {"time": [f"2026-12-{30 + i // 24}T{i % 24:02d}:00" for i in range(48)], "temperature_2m": n(7.4), "precipitation": n(.1), "cloud_cover": n(90), "wind_speed_10m": n(12.2),
                           "wind_direction_10m": n(225), "wind_gusts_10m": n(30), "pressure_msl": n(1012.5), "weather_code": n(None)},
                "daily": {"time": ["2026-12-30", "2026-12-31"], "sunrise": ["2026-12-30T08:22", "2026-12-31T08:22"], "sunset": ["2026-12-30T17:41", "2026-12-31T17:42"]}}

    def test_answers(self):
        one, wave = self.answer(), json.dumps({"hourly": {"wave_height": [.42] * 48}})
        l = weather.parse([(40.72, 30.24), (41.02, 28.98)], json.dumps([one, one]), wave, [1])
        self.assertTrue(l[0].wave is None and l[1].wave[5] == .42 and isnan(l[0].code[0]))
        self.assertAlmostEqual(l[0].rise[1], 8.367, places=2)
        self.assertEqual((l[0].day(date(2026, 12, 31)), l[0].day(date(2027, 1, 1))), (24, -1))
        self.assertEqual(advice.day(self.g, self.g.by_id["sapanca"], date(2026, 12, 31), weather.Data(0, l)).sky.wind, 12)
        self.assertEqual(len(weather.parse([(40.72, 30.24)], json.dumps(one))), 1)

    def test_fetch(self):
        """What is asked for never depends on where the user looks; a failed sea or a broken file does no harm."""
        asked, one = [], self.answer()

        def request(url, **k):
            asked.append(url)
            if "marine" in url:
                raise OSError("down")
            return json.dumps([one] * len(weather.places(self.g.waters))).encode()
        with tempfile.TemporaryDirectory() as t, mock.patch.object(weather, "DATA", Path(t)), mock.patch.object(weather, "_kept", None), mock.patch.object(weather.net, "request", request):
            self.assertIsNone(weather.data())
            self.assertEqual(len(weather.fetch(self.g.waters).points), len(weather.places(self.g.waters)))
            weather._kept = None
            self.assertIsNone(weather.data().points[0].wave)
            (Path(t) / "fishing_weather.json").write_text("{}")
            weather._kept = None
            self.assertIsNone(weather.data())
        self.assertEqual(len(asked), 2)


if __name__ == "__main__":
    unittest.main()
