"""Saved places, the sea's depths, the fishing guide, dolmuş lines and journeys at a chosen time. Without a network or a display."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from plainmaps import cities, codec, db, depth, fishing, geo, journeys, lang, native, places, store, style, tiles  # noqa: E402
from plainmaps.db import Mode, Times  # noqa: E402

lang.init("en")


def city(folder, stops, lines, name="city.db", meta=(("version", "1"), ("area", "28,40,30,42"))):
    """A small database. [stops]: id: (name, lat, lon, mode); [lines]: (line, ref, mode, variant, stops, ride, starts on weekdays)."""
    f = Path(folder) / name
    c = sqlite3.connect(f)
    for s in db.SCHEMA:
        c.execute(s)
    c.executemany("INSERT INTO meta VALUES(?,?)", meta)
    c.executemany("INSERT INTO stop VALUES(?,'',?,?,?,?,?)", ((i, n, n.lower(), la, lo, m) for i, (n, la, lo, m) in stops.items()))
    for line, ref, mode, v, seq, dur, starts in lines:
        c.execute("INSERT INTO line VALUES(?,?,?,?,?,255)", (line, ref, ref, ref.lower(), mode))
        d = [0]
        for a, b in zip(seq, seq[1:]):
            d.append(d[-1] + round(geo.dist(*stops[a][1:3], *stops[b][1:3])))
        c.execute("INSERT INTO variant VALUES(?,?,0,'end','',0,?,?,?)", (v, line, codec.ints(seq), codec.ints(d), len(starts)))
        c.executemany("INSERT INTO trip VALUES(?,?,?,?)", ((v, 0x1F, t, dur) for t in starts))
        c.executemany("INSERT INTO stop_variant VALUES(?,?,?)", ((s, v, i) for i, s in enumerate(seq)))
    c.commit()
    c.close()
    return f


STOPS = {1: ("A", 41.00, 29.00, 0), 2: ("Change", 41.00, 29.05, 0), 3: ("B", 41.00, 29.10, 0)}
A, B = (41.0, 29.0), (41.0, 29.1)
H = 3600


class Journeys(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        f = city(self.dir.name, STOPS, ((1, "1", 0, 1, (1, 2), 600, [h * H + m * 60 for h in range(7, 22) for m in (0, 30)]),
                                        (2, "2", 0, 2, (2, 3), 600, [h * H + m * 60 for h in range(7, 22) for m in (15, 45)])))
        self.store = db.Store(cities.BY_ID["istanbul"], f, Path(self.dir.name) / "none.db")
        self.addCleanup(self.store.close)
        self.net = journeys.Network([self.store])

    def at(self, hour, minute=0, day=1, net=None, **kw):
        """The first journey found, on a Tuesday unless another [day]."""
        a = journeys.plan(net or self.net, A, B, hour * H + minute * 60, day, **kw)
        return a and a.journeys and a.journeys[0]

    def test_around(self):
        trips = self.store.trips(1)
        self.assertEqual([t for t, _ in Times.around(trips, [0, 10], 0, 8 * H, 1)], [8 * H, 8 * H + 1800, 9 * H])
        self.assertEqual([t for t, _ in Times.around(trips, [0, 10], 0, 8 * H, 1, before=True)], [8 * H, 7 * H + 1800, 7 * H])
        self.assertEqual(Times.around(trips, [0, 10], 0, 22 * H, 1, 1), [(31 * H, 600)])  # the next morning
        self.assertEqual(Times.around(trips, [0, 10], 0, 22 * H, 5, 1), [])  # Saturday night: Sunday has none

    def test_leave(self):
        o = self.at(8, 5)
        self.assertEqual([(l.ref, l.dep, l.arr) for l in o.legs], [("1", 8 * H + 1800, 8 * H + 2400), ("2", 8 * H + 2700, 8 * H + 3300)])
        self.assertTrue(o.sure)
        self.assertEqual((o.leave, o.arrive), (8 * H + 1800, 8 * H + 3300))

    def test_arrive(self):
        def ways(hour, minute):
            return [(j.leave, j.arrive, j.tags) for j in journeys.plan(self.net, A, B, hour * H + minute * 60, 1, True).journeys]
        # the one with time for a missed change first, then the last one that is there in time
        self.assertEqual(ways(9, 0), [(8 * H, 8 * H + 1500, []), (8 * H + 1800, 8 * H + 3300, ["latest"])])
        self.assertEqual(ways(8, 54), [(7 * H + 1800, 7 * H + 3300, []), (8 * H, 8 * H + 1500, ["latest"])])  # a minute too early for that one
        self.assertFalse(self.at(7, 5, day=0, arrive=True, modes=1 << Mode.BUS))  # Monday morning: nothing before, also not on Sunday

    def test_forks(self):
        """Every ride has its plan B; taking it is a journey with its own."""
        o = self.at(8, 5)
        self.assertEqual([[(w.dep, w.arrive, w.same) for w in l.missed] for l in o.legs], [[(9 * H, 9 * H + 1500, True)], [(9 * H + 900, 9 * H + 1500, True)]])
        self.assertEqual((o.late, o.risk), (9 * H + 1500, 2))
        x = journeys.switch(self.net, o, 1, o.legs[1].missed[0], B, 1)
        self.assertEqual((x.leave, x.arrive, [l.dep for l in x.legs], x.legs[1].at), (o.leave, 9 * H + 1500, [8 * H + 1800, 9 * H + 900], 8 * H + 2400))
        self.assertEqual(x.legs[1].missed[0].dep, 9 * H + 2700)
        x = journeys.switch(self.net, o, 0, o.legs[0].missed[0], B, 1)
        self.assertEqual((x.leave, [l.dep for l in x.legs]), (9 * H, [9 * H, 9 * H + 900]))

    def test_last(self):
        o = self.at(21, 20)  # the last two of the day; after them only tomorrow
        self.assertEqual([l.dep for l in o.legs], [21 * H + 1800, 21 * H + 2700])
        self.assertTrue(all(l.last for l in o.legs))
        self.assertTrue(all(w.dep >= 31 * H for l in o.legs for w in l.missed))

    def test_dolmus(self):
        """Attached to the city: found, routed when wanted, without a timetable."""
        stops = {20_000_000: ("A", 41.0, 29.0, 7), 20_000_001: (db.HAIL, 41.0, 29.05, 7), 20_000_002: ("B", 41.0, 29.1, 7)}
        f = city(self.dir.name, stops, ((200_000, "D1", 7, 2_000_000, tuple(stops), 0, ()),), "dolmus.db", (("version", "1"), ("source", "Test")))
        s = db.Store(self.store.city, self.store.path, f)
        self.addCleanup(s.close)
        self.assertEqual((s.stop(20_000_002).name, s.stop(3).name), ("B", "B"))
        self.assertEqual((s.variant(2_000_000).ref, s.variant(1).ref, s.variants(200_000)[0].id, s.line(200_000)[0]), ("D1", "1", 2_000_000, "D1"))
        self.assertTrue(s.variant(2_000_000).anywhere)
        self.assertIsNone(s.line_by_ref("D1"))
        self.assertIn("1 dolmuş lines", s.counts())
        self.assertIn("2 bus lines · 0 rail", s.counts())
        self.assertEqual([h.badge for h in db.search([s], "d1", A)], ["D1"])
        self.assertEqual({x.id for _, x in s.stops_near(41.0, 29.05, 50)}, {2})
        self.assertEqual({x.id for _, x in s.stops_near(41.0, 29.05, 50, hail=True)}, {2, 20_000_001})
        self.assertEqual(s.where(s.stop(20_000_001)), "near Change")
        net, dolmus = journeys.Network([s]), 1 << Mode.DOLMUS
        o = self.at(8, 5, net=net, modes=dolmus)
        self.assertEqual((o.key, o.sure), ("D1", False))
        self.assertGreater(o.arrive, o.leave)
        self.assertLessEqual(self.at(8, 5, net=net, modes=dolmus, arrive=True).arrive, 8 * H + 300)
        self.assertEqual(self.at(8, 5, net=net, modes=journeys.ALL_MODES & ~dolmus).key, "1>2")

    def test_shipped_dolmus(self):
        for id in ("istanbul", "izmir", "antalya"):
            f = store.shared(f"dolmus_{id}.db")
            if f.exists():
                self.assertTrue(db.Store._readable(f), id)
        self.assertFalse(db.Store._readable(Path(self.dir.name) / "none.db"))


class Saved(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.file = Path(self.dir.name) / "places.json"

    def test_store(self):
        l = places.Places(self.file)
        a = l.put(name="Çay bahçesi", note="Akşam güzel", icon="coffee", color="#112233", lat=41, lon=29)
        b = l.put(name="Mera", note="", icon="nonsense", color="?", lat=41.1, lon=29, ref="stop:istanbul:5")
        self.assertEqual((b["icon"], b["color"]), ("star", "#F5A623"))
        self.assertIsNone(l.put(name="Nowhere", lat=float("nan"), lon=2))
        l.put(id=a["id"], note="Sabah güzel")
        again = places.Places(self.file)
        self.assertEqual(again.all, l.all)
        self.assertEqual([(p["name"], p["note"]) for p in again.all], [("Mera", ""), ("Çay bahçesi", "Sabah güzel")])
        self.assertEqual([p["id"] for p in again.find("cay sab")], [a["id"]])
        self.assertEqual(again.near(41.00005, 29)["id"], a["id"])
        self.assertIsNone(again.near(41.001, 29))
        self.assertEqual(again.near(41.1005, 29, "stop:istanbul:5")["id"], b["id"])
        again.remove(a["id"])
        self.assertEqual(len(places.Places(self.file).all), 1)

    def test_exchange(self):
        l = places.Places(self.file)
        p = l.put(name="X", icon="fish", lat=41, lon=29)
        text = l.dump()
        self.assertEqual(set(json.loads(text)["places"][0]), {"id", "name", "note", "icon", "color", "lat", "lon", "ref", "at"})
        other = places.Places(Path(self.dir.name) / "other.json")
        self.assertEqual((other.merge(text), other.merge(text)), (1, 0))
        self.assertEqual(other.all, [p])
        older = json.dumps({"plainmaps_places": 1, "places": [{**p, "name": "Old", "at": 5}, {"lat": "?"}, 7]})
        self.assertEqual((other.merge(older), other.all[0]["name"]), (0, "X"))
        for bad in ("[]", "{}", '{"places":[]}'):
            self.assertRaises(ValueError, other.merge, bad)


@unittest.skipUnless(store.shared("depth.bin").exists(), "shared/maps is not here")
class Sea(unittest.TestCase):
    def test_depth(self):
        self.assertTrue(depth.load())
        self.assertGreater(depth.at(40.85, 28.6), 200)  # the northern Marmara basin
        self.assertGreater(depth.at(36, 28), 100)
        for la, lo in ((39.0, 35.0), (41.0, 60.0), (0, 0)):
            self.assertIsNone(depth.at(la, lo))
        self.assertTrue(depth.open_sea(40.85, 28.6))
        self.assertFalse(depth.open_sea(41.06, 28.99))

    def test_paint(self):
        depth.load()
        z, (la, lo) = 10, (40.85, 28.6)
        x, y = geo.tile(la, lo, z)
        n, c = 1 << z, style.colors(True)
        px = bytearray(3 * 64 * 64)
        native.sea(px, bytes((163, 221, 232)) * 64 * 64, 64, x / n, y / n, 1 / n, c)  # all water, as the topo map paints it
        self.assertTrue({tuple(v.to_bytes(3, "big")) for v in style.sea(True)} & {tuple(px[i:i + 3]) for i in range(0, len(px), 3)})
        px = bytearray(3 * 64 * 64)
        native.sea(px, bytes((216, 238, 162)) * 64 * 64, 64, x / n, y / n, 1 / n, c)
        self.assertFalse(any(px))  # land stays

    def test_tone(self):
        for dark in (True, False):
            c = style.colors(dark)
            land, water = (tuple(c[k].to_bytes(4, "big")[1:]) for k in (1, 2))
            px = bytearray((240, 240, 240, 163, 221, 232, 132, 192, 108, 0, 0, 0))  # bare land, sea, lowland, a letter, as the topo map paints them
            native.tone(px, c)
            near = lambda i, want, by: max(abs(a - b) for a, b in zip(px[3 * i:3 * i + 3], want)) <= by  # noqa: E731
            self.assertTrue(near(0, land, 1))
            self.assertTrue(near(1, water, 1))
            self.assertTrue(near(2, land, 14))
            self.assertFalse(near(3, land, 60))

    def test_same_ground(self):
        self.assertEqual((tiles.SEA.num, tiles.SEA.template), (tiles.STREETS.num, tiles.STREETS.template))


@unittest.skipUnless(store.shared("fishing.json").exists(), "shared/maps is not here")
class Guide(unittest.TestCase):
    def setUp(self):
        self.g = fishing.Guide()

    def test_where(self):
        self.assertEqual(self.g.sea(40.75, 28.5).id, "marmara")
        self.assertEqual(self.g.sea(41.12, 29.07).id, "bogaz")
        self.assertIsNone(self.g.sea(0, 0))
        self.assertEqual(self.g.lake(40.7172, 30.242).id, "sapanca")
        self.assertIsNone(self.g.lake(40.80, 30.242))
        for w in self.g.waters:
            self.assertTrue(all(i in self.g.fish for i in w.ids), w.id)
            self.assertIn(w.kind, ("sea", "lake", "spot"))

    def test_seasons(self):
        f = lambda closed, best="1-12": fishing.Fish("x", dict(en="", tr="", la="", sea=True, size="", most="1", closed=closed, best=best, deep="", bait=(), gear=(), how=()))  # noqa: E731
        for closed, day, shut in (("", (1, 1), False), ("X", (1, 1), True), ("1.4-14.8", (1, 4), True), ("1.4-14.8", (14, 8), True), ("1.4-14.8", (15, 8), False),
                                  ("15.12-31.3", (1, 1), True), ("15.12-31.3", (14, 12), False), ("15.12-31.3", (1, 4), False)):
            self.assertEqual(f(closed).closed_now(day=day), shut, (closed, day))
        izmir, sapanca = (38.4, 27.1), (40.7, 30.2)
        self.assertEqual([f("cyp").closed_now(*p, day=(5, 3)) for p in (izmir, sapanca)], [True, False])
        self.assertEqual([f("cyp").closed_now(*p, day=(10, 6)) for p in (izmir, sapanca)], [False, True])
        keban, van, isikli = (38.8, 39.0), (38.6, 42.9), (38.2, 29.9)
        self.assertEqual([f("cyp").season_text(*p)[:2] for p in (keban, van, isikli, sapanca)], ["15", "15", "1 ", "15"])
        self.assertEqual([f("cyp").closed_now(*p, day=(1, 7)) for p in (keban, van, isikli, sapanca)], [True, True, False, False])
        self.assertEqual([f("cyp").closed_now(*p, day=(1, 5)) for p in (keban, van, isikli, sapanca)], [True, False, True, True])
        self.assertEqual([f("", "10-3").in_season(m) for m in (9, 10, 1, 3, 4)], [False, True, True, True, False])
        self.assertEqual(f("").most_text(), "1 fish a day")
        for x in self.g.fish.values():
            x.season_text(), x.best_text(), x.closed_now(), x.in_season()

    def test_carps_by_province(self):
        """Every lake of the guide against table 6 of the communiqué (as changed by 2026/26)."""
        special = {"1.3-31.5": "gumuldur golcukode beydag guzelhisar demirkopru marmarag bafa koycegiz oymapinar manavgatb alakir dim isikli seyhan",
                   "15.4-15.7": "keban hazar ataturk", "15.5-15.8": "van cildir"}
        of = {i: s for s, l in special.items() for i in l.split()}
        for w in self.g.waters:
            if w.kind == "lake":
                self.assertEqual(fishing.carps(w.lat, w.lon), of.get(w.id, "15.3-15.6"), w.id)

    def test_notes(self):
        """Every fish has both names, its life, the reason for its baits and tips, in both languages."""
        for x in self.g.fish.values():
            self.assertTrue(all(n in x.both for n in x.names), x.id)
            for pair in (x.life, x.why, x.tips):
                self.assertTrue(len(pair) == 2 and all(len(t) > 60 for t in pair) and pair[0] != pair[1], x.id)
            self.assertEqual([t.count(" • ") for t in x.tips], [2, 2], x.id)

    def test_wiki(self):
        """Every link leads to a page, none to its own; every fish that is sought says how its bait is hooked."""
        pages = {**self.g.fish, **self.g.wiki}
        self.assertEqual(len(pages), len(self.g.fish) + len(self.g.wiki))
        self.assertGreaterEqual(len(self.g.wiki), 45)
        for x in pages.values():
            for pair in ((x.bait, x.gear, x.how, x.life, x.why, x.tips, x.hook) if x.id in self.g.fish else (x.about, x.steps, x.keep)):
                for t in pair or ():
                    self.assertTrue(t and all(i in pages and i != x.id for i in fishing.links(t)), (x.id, t))
                    self.assertNotIn("[[", fishing.plain(t))
        for x in self.g.fish.values():
            self.assertEqual(bool(x.hook), x.bait[0] != "—", x.id)
        for x in self.g.wiki.values():
            self.assertTrue(x.fish and set(x.fish) <= set(self.g.fish) and set(x.see) <= set(self.g.wiki), x.id)
            self.assertEqual(x.steps[0].count(" • "), x.steps[1].count(" • "), x.id)
            if x.pic:
                self.assertTrue(store.shared(f"fish/b_{x.id}.webp").exists() and fishing.marks("b_" + x.id), x.id)
        for t in ("tube", "kurt"):
            self.assertIn("borukurdu", [x.id for x in self.g.search(t)[0]])
        self.assertIn("cipura", [x.id for x in self.g.search("sparus")[1]])

    def test_order(self):
        w = next(w for w in self.g.waters if w.id == "marmara")
        l = self.g.listed(w)
        self.assertEqual(len(l), len(w.ids))
        k = [(x.closed_now(w.lat, w.lon), -n) for x, n in l]
        self.assertEqual(k, sorted(k))
        self.assertEqual(self.g.find("sapanca")[0][0].id, "sapanca")
        self.assertEqual(self.g.find("lüfer")[1][0].id, "lufer")


class Packs(unittest.TestCase):
    def test_edit(self):
        from plainmaps import packs
        self.assertEqual(packs.split("a101, migros\nbim,,\n şok \nbim"), ["a101", "migros", "bim", "şok"])
        l = packs.put([{"name": "A", "terms": ["a"]}, {"name": "B", "terms": ["b"]}], "C", ["c"], "B")
        self.assertEqual([p["name"] for p in l], ["A", "C"])
        self.assertEqual([p["name"] for p in packs.put(l, "D", ["d"])], ["D", "A", "C"])
        self.assertEqual([p["name"] for p in packs.put(l, "A", ["x"], "C")], ["A"])

    def test_last(self):
        from plainmaps.citypanel import CityPanel
        lang = __import__("plainmaps.lang", fromlist=["x"])
        last = lang.tr(" (last)", " (son)")
        self.assertTrue(CityPanel.departures([60, 7200], 0).endswith(last))
        self.assertNotIn(last, CityPanel.departures([60, 120, 180, 240], 0))


if __name__ == "__main__":
    unittest.main()
