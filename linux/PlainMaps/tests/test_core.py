"""Without a network or a display: python3 -m unittest discover -s tests"""
from array import array
import io
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from plainmaps import cities, codec, db, details, download, geo, lang, live, native, net, osm, overture, style, sync, text, tiles, trek  # noqa: E402
from plainmaps.land import Cover, parse as land_parse, render  # noqa: E402

lang.init("en")


class Text(unittest.TestCase):
    def test_turkish(self):
        self.assertEqual(text.norm("ŞİŞLİ - Kağıthane"), "sisli kagithane")
        self.assertEqual(text.title("KADIKÖY - KİRAZLITEPE"), "Kadıköy - Kirazlıtepe")
        self.assertEqual(text.lower("IŞIK İL"), "ışık il")


class Geo(unittest.TestCase):
    def test_projection(self):
        for la, lo in ((41.01, 28.97), (-33.9, 151.2)):
            self.assertAlmostEqual(geo.lat(geo.my(la)), la, 9)
            self.assertAlmostEqual(geo.lon(geo.mx(lo)), lo, 9)
        self.assertAlmostEqual(geo.dist(41, 29, 41, 30) / 1000, 84.0, 0)


class Best(unittest.TestCase):
    """What Enter in the search goes to."""

    def test_best(self):
        def hit(kind, title, dist=1000, badge=None):
            h = db.Hit(kind, None, 1, title, "", 41, 29, 0, badge)
            h.dist = dist
            return h
        line, town, shop = hit("line", "Kadıköy - Taksim", 0, "110"), hit("place", "Kadıköy"), hit("place", "Kadıköy Pide")
        town.rank, same = 0, hit("place", "Kadıköy", 100)
        same.rank = 4
        self.assertIs(db.best([same, town], "kadıköy"), town)
        self.assertIs(db.best([same, stop := hit("stop", "Kadıköy", 900)], "kadıköy"), stop)
        self.assertIs(db.best([line, shop, town], "kadıköy"), town)
        self.assertIs(db.best([shop, line], "110"), line)
        self.assertIs(db.best([hit("place", "Yeni Kadıköy"), shop], "kadıköy"), shop)
        self.assertIs(db.best([hit("place", "Merkez", 300_000), here := hit("stop", "Merkez")], "merkez"), here)
        self.assertIs(db.best([line], "taksim"), line)
        self.assertIsNone(db.best([], "x"))


class Details(unittest.TestCase):
    """Each button hides its own kind and nothing else."""

    def test_hidden(self):
        pc = native.Pieces()
        lon, lat = (lambda f: geo.lon((9000 + f) / (1 << 14))), (lambda f: geo.lat((6000 + f) / (1 << 14)))
        line = lambda y: array("d", (lon(.1), lat(y), lon(.9), lat(y)))  # noqa: E731
        at = {"bus": .1, "rail": .2, "ferry": .3, "stops": .4, "places": .5, "streets": .6, "towns": .7, "paths": .8, "dolmus": .9}
        pc.line(osm.BUS, line(at["bus"]), 0)
        pc.line(osm.RAIL, line(at["rail"]), 0, color=0xFF0000)
        pc.point(osm.STATION, lon(.5), lat(at["rail"]), 1, "Station", 0xFF0000, 7)
        pc.line(osm.FERRY, line(at["ferry"]), 0, color=0xFF)
        pc.point(osm.STATION, lon(.5), lat(at["ferry"]), 1, "Pier", 0xFF, 9)
        pc.point(osm.STOP, lon(.5), lat(at["stops"]), 2, ref=3)
        pc.point(osm.POI, lon(.5), lat(at["places"]), 2, "Place", ref=osm.FOOD)
        pc.line(osm.MINOR, line(at["streets"]), 2, "Long Street")
        pc.point(osm.PLACE, lon(.5), lat(at["towns"]), 0, "Town", ref=5)
        pc.line(osm.PATH, line(at["paths"]), 2)
        pc.line(33, line(at["dolmus"]), 0, color=0x5B8DEF)
        cell = next(d for lvl, x, y, d in pc.cells() if (lvl, x, y) == (2, 9000, 6000))
        size, z = 1024, 17
        region = [(cell, 0, 0, size)], (-9, -9, size + 9, size + 9), None, array("q", (9,))

        def rows(*hidden):
            b = native.draw(size, z, 1, [region], style.colors(True), (1, 1, 1, details.mask(hidden)))
            return {k: bytes(b[round((y - .035) * size) * size * 4:round((y + .035) * size) * size * 4]) for k, y in at.items()}
        everything, nothing = rows(), rows(*at)
        self.assertEqual(list(at), [k for k, *_ in details.ALL])
        for id in at:
            self.assertNotEqual(everything[id], nothing[id], id)
            self.assertEqual(rows(id), {**everything, id: nothing[id]}, id)
        self.assertGreater(len(set(nothing["streets"][::4])), 1)  # the street itself stays


class Transit(unittest.TestCase):
    def setUp(self):
        self.sync = sync.Sync(cities.BY_ID["istanbul"], lambda *_: None)
        self.db = self.sync.db = sqlite3.connect(":memory:", isolation_level=None)
        for s in db.SCHEMA:
            self.db.execute(s)

    def rows(self, sql):
        return self.db.execute(sql).fetchall()

    def test_metrobus(self):
        stops = (("900011", "Söğütlüçeşme"), ("900012", "Söğütlüçeşme"), ("900021", "Fikirtepe"), ("900022", "Fikirtepe"),
                 ("900031", "B.Sondurak"), ("900033", "Sondurak"), ("121481", "Garaj"), ("900", "Not a platform"))
        for i, (code, name) in enumerate(stops, 1):
            self.db.execute("INSERT INTO stop VALUES(?,?,?,?,?,?,0)", (i, code, name, text.norm(name), 41 + i / 1000, 29))
        self.db.execute("INSERT INTO line VALUES(1,'34G','','34g',0,1)")
        self.db.execute("INSERT INTO line VALUES(2,'500T','Bus','500t bus',0,1)")
        for id, line, seq, dists in ((1, 1, (1, 3, 5, 6), (0, 10, 20, 25)), (2, 1, (7, 6, 4, 2), (0, 5, 15, 25)), (3, 1, (5, 6), (0, 5)), (4, 2, (8, 7), (0, 9))):
            self.db.execute("INSERT INTO variant VALUES(?,?,0,'x','',0,?,?,?)", (id, line, codec.ints(seq), codec.ints(dists), 9 - id))
            self.db.execute("INSERT INTO trip VALUES(?,127,0,60)", (id,))
            self.db.executemany("INSERT INTO stop_variant VALUES(?,?,?)", ((s, id, i) for i, s in enumerate(seq)))
        for _ in range(2):  # data kept from the last sync comes through here again
            self.sync.metrobus()
            self.assertEqual(self.rows("SELECT id,name,norm,mode FROM stop ORDER BY id"), [
                (1, "Söğütlüçeşme", "sogutlucesme metrobus", 6), (3, "Fikirtepe", "fikirtepe metrobus", 6),
                (5, "Beylikdüzü Sondurak", "beylikduzu sondurak metrobus", 6), (7, "Garaj", "garaj", 0), (8, "Not a platform", "not a platform", 0)])
            self.assertAlmostEqual(self.rows("SELECT lat FROM stop WHERE id=1")[0][0], 41.0015)  # between its platforms
            self.assertEqual(self.rows("SELECT ref,name,mode FROM line ORDER BY id"), [("34G", "Söğütlüçeşme - Beylikdüzü Sondurak", 6), ("500T", "Bus", 0)])
            got = [(id, codec.numbers(s), codec.numbers(d), head) for id, s, d, head in self.rows("SELECT id,stops,dists,headsign FROM variant ORDER BY id")]
            self.assertEqual(got, [(1, [1, 3, 5], [0, 10, 20], "Beylikdüzü Sondurak"), (2, [7, 5, 3, 1], [0, 5, 15, 25], "Söğütlüçeşme"), (4, [8, 7], [0, 9], "x")])
            self.assertEqual(self.rows("SELECT variant FROM trip ORDER BY variant"), [(1,), (2,), (4,)])
            self.assertEqual(self.rows("SELECT stop,idx FROM stop_variant WHERE variant=1 ORDER BY idx"), [(1, 0), (3, 1), (5, 2)])

    def test_longest_route_first(self):
        class Ex:
            def ways(self, r, skip):
                lon = 29.9 if r.id == 3 else 29.0
                return [array("d", (lon, 41.0, lon + .1, 41.0))]

            def node(self, id):
                return 41.0, 29.0 + id / 100, {"name": f"Stop {id}"}
        route = lambda id, n, **t: osm.Relation(id, {"type": "route", "route": "train", "ref": "B1", **t}, [(0, i, "stop") for i in range(n)])  # noqa: E731
        self.sync.rail(Ex(), [route(1, 3, name="Marmaray: short", colour="#112233"), route(2, 5, name="Marmaray: whole"), route(3, 4, name="Elsewhere")])
        # a line of the same number in another city stays apart
        self.assertEqual(self.rows("SELECT id,ref,name,color FROM line"), [(100000, "B1", "Marmaray: whole", 0x112233), (100001, "B1", "Elsewhere", db.mode_color(db.Mode.TRAIN))])
        self.assertEqual([(line, len(codec.numbers(s))) for line, s in self.rows("SELECT line,stops FROM variant ORDER BY id")], [(100000, 5), (100001, 4), (100000, 3)])
        self.assertEqual(self.rows("SELECT count(*) FROM stop WHERE norm LIKE '% marmaray'"), [(5,)])


class Trails(unittest.TestCase):
    def test_gpx_and_back(self):
        t = trek.Trail.new("A & <B>", [[(40.1, 29.1, 1000.0), (40.2, 29.2, None)], [(40.3, 29.3, 5.5), (40.4, 29.4, 6.0)]])
        name, segs = trek.parse(trek.gpx(t).encode())
        self.assertEqual((name, segs), (t.name, t.segs))

    def test_kmz(self):
        kml = b'<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>K</name><Placemark><LineString><coordinates>29,41,0 29.1,41.1,0</coordinates></LineString></Placemark></Document></kml>'
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("doc.kml", kml)
        self.assertEqual(trek.parse(b.getvalue()), ("K", [[(41.0, 29.0, None), (41.1, 29.1, None)]]))

    def test_bad_files(self):
        for d in (b"", b"PKxx", b"hello", b"<gpx/>", b'<!DOCTYPE a [<!ENTITY b "c">]><gpx/>'):
            with self.assertRaises(OSError):
                trek.parse(d)

    def test_stats(self):
        length, up, down, lo, hi, _ = trek.stats([[(40, 29, 100.0), (40.01, 29, 102.0), (40.02, 29, 150.0), (40.03, 29, 120.0)]])
        self.assertEqual((up, down, lo, hi), (50, 30, 100, 150))
        self.assertAlmostEqual(length, 3336, delta=5)

    def test_sun(self):
        rise, down = trek.sun(41.01, 28.97, 1782039600)  # 21 June 2026: 05:32 and 20:39 in Istanbul
        self.assertAlmostEqual((down - rise).total_seconds() / 3600, 15.1, delta=0.1)
        self.assertAlmostEqual(rise.timestamp() % 86400 / 3600, 2.53, delta=0.05)

    def test_coordinates(self):
        self.assertEqual(trek.coordinates("41.01, 28.97"), (41.01, 28.97))
        self.assertIsNone(trek.coordinates("500 12"))


class Land(unittest.TestCase):
    def test_render(self):
        way = '{"elements":[{"type":"way","tags":{"landuse":"farmland"},"geometry":[{"lat":40,"lon":29},{"lat":40.01,"lon":29},{"lat":40.01,"lon":29.01},{"lat":40,"lon":29}]}]}'
        s = land_parse(way)
        x, y = geo.tile(40.005, 29.003, 14)
        self.assertTrue(render(14, x, y, s, None).startswith(b"\x89PNG"))
        self.assertEqual(render(14, x + 50, y, s, None), b"")
        self.assertEqual(render(14, x, y, [], Cover(0, 0, 1, 1, 1 / 12000)), b"")


class Loading(unittest.TestCase):
    """The tile loader and the area downloads with a pretended network."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = net.get, tiles.CACHE, tiles.PACKS
        tiles.CACHE, tiles.PACKS = Path(self.dir.name) / "c", Path(self.dir.name) / "p"
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", (256, 256), (10, 20, 30)).save(b, "PNG")
        self.png, self.asked = b.getvalue(), []
        net.get = lambda url, timeout=20: self.asked.append(url) or self.png

    def tearDown(self):
        net.get, tiles.CACHE, tiles.PACKS = self.old
        self.dir.cleanup()

    def test_asked_once(self):
        """A tile that is not on this computer must arrive without the view asking a second time."""
        ready = threading.Event()
        t = tiles.Tiles(lambda w, h, d, m: (w, h), ready.set, 50)
        k = "SAT", 5, 18, 12, 0
        t.request([k])
        self.assertTrue(ready.wait(5))
        self.assertEqual(t.get(k), (256, 256))
        self.assertEqual(len(self.asked), 1)
        # the map mode shows the topo tiles that the trekking mode has loaded
        ready.clear()
        t.request([("TOPO", 5, 18, 12, 0)])
        ready.wait(5)
        ready.clear()
        t.request([("STREETS", 5, 18, 12, 0)])
        self.assertTrue(ready.wait(5))
        self.assertEqual(len(self.asked), 2)

    def test_offline(self):
        t = tiles.Tiles(lambda *a: a, lambda: None, 50)
        t.offline = True
        t.request([("SAT", 5, 18, 12, 0)])
        time.sleep(0.3)
        self.assertEqual(self.asked, [])

    def test_area(self):
        t = tiles.Tiles(lambda *a: a, lambda: None, 50)
        p = tiles.Pack.create("x", (29.0, 40.0, 29.1, 40.1), [tiles.TOPO], 12)
        t.packs = [p]
        d = download.Downloads(t, lambda: None)
        d.start()
        d.thread.join(20)
        self.assertEqual(p.info["state"], "done")
        self.assertEqual(len(self.asked), download.estimate(p.bbox, [tiles.TOPO], 12)[0])
        t.offline = True
        self.assertEqual(t.read(tiles.TOPO, 12, *geo.tile(40.05, 29.05, 12)), self.png)


class Overture(unittest.TestCase):
    def test_wanted(self):
        w = overture.wanted
        self.assertTrue(w("Ali Emlak", "services_and_business", 0.8, None, "Moda Cd. No:5"))
        self.assertFalse(w("Ali Emlak", "services_and_business", 0.8, None, "İstanbul"))
        self.assertFalse(w("Kuaför", "lifestyle_services", 0.8, None, ""))
        self.assertTrue(w("Kahveci", "food_and_drink", 0.7, None, ""))
        self.assertFalse(w("Kahveci", "food_and_drink", 0.69, None, "Moda Cd. 5"))
        self.assertFalse(w("Kahveci", "food_and_drink", 0.9, "permanently_closed", "Moda Cd. 5"))

    def test_merge(self):
        def p(name, la, lo, sure):
            return name, la, lo, sure, 1, "Cafe", ""
        got = overture.merge([p("Midpoint Restaurant", 41.0, 29.0, 0.9), p("Kahve Dünyası", 41.0, 29.0, 0.8), p("KAHVE DUNYASI", 41.0003, 29.0, 0.95), p("Kahve Dünyası", 41.01, 29.0, 0.8),
                              p("Simit Sarayı", 41.0, 29.0, 0.8)], [("Midpoint", 41.0005, 29.0)], 41.0)
        self.assertEqual([(r[0], r[1]) for r in got], [("KAHVE DUNYASI", 41.0003), ("Kahve Dünyası", 41.01), ("Simit Sarayı", 41.0)])


class Live(unittest.TestCase):
    def test_planned(self):
        old = net.request
        net.request = lambda *a, **k: ('<x><GetPlanlananSeferSaati_jsonResult>[{"SGUZERAH":"1_G_D0","SGUNTIPI":"C","DT":"06:10"},{"SGUZERAH":"1_G_D0","SGUNTIPI":"I","DT":"07:00"}]'
                                       '</GetPlanlananSeferSaati_jsonResult></x>').replace('"', "&quot;").encode()
        try:
            self.assertEqual(live.planned("1"), {"1_G_D0": {(32, 22200), (31, 25200)}})
        finally:
            net.request = old


if __name__ == "__main__":
    unittest.main()
