"""One full refresh of a city: timetables, map, places. Port of Sync.kt, run as a process of its own
(python3 -m plainmaps.sync istanbul) so that the window stays smooth and all its memory goes back afterwards.
Every line it prints is JSON: {"f": 0.4, "s": "what it is doing"} and at the end {"done": true} or {"error": "why"}.

Finished downloads stay in the cache for a day, so a sync that was stopped continues with them. The new database
replaces the old one only when it is complete."""
from array import array
import json
import os
import re
import sqlite3
import sys
import time
import zipfile

from . import cities, codec, ego, geo, gtfs, lang, native, net, osm, overture
from .db import BUS_COLOR, INDEXES, RAIL_LINE0, RAIL_STOP0, RAIL_VAR0, SCHEMA, Mode, decode_box, mode_color
from .lang import tr
from .store import CACHE, CITIES, Settings
from .text import norm, rows, title

VERSION = "2"
DL = CACHE / "sync"
METROBUS = "900[0-9][0-9][0-9]"  # the stop codes of the Metrobüs platforms: station (5 digits), side (1)
# İETT's abbreviations in the names of its stations
LONG = {"B.Sondurak": "Beylikdüzü Sondurak", "B.Belediye": "Beylikdüzü Belediye", "H.Sanayi": "Haramidere Sanayi", "Mrk.Ünv.Kmp.": "Merkez Üniversite Kampüsü",
        "Üniv.Mah.": "Üniversite Mahallesi", "İbb": "İBB"}
CKAN = "https://data.ibb.gov.tr/api/3/action/package_show?id="
TOL = gtfs.SHAPE_TOL


def clean(max_age=86_400):
    """Removes the downloads of syncs that were given up."""
    for f in DL.glob("*") if DL.exists() else ():
        try:
            if time.time() - f.stat().st_mtime > max_age:
                f.unlink()
        except OSError:
            pass


class Sync:
    def __init__(self, city, report):
        self.city, self.report, self.f = city, report, 0.0
        self.area = city.area
        self.new = CITIES / f"{city.id}.new"

    def say(self, f, s):
        self.f = f
        self.report(min(1.0, max(0.0, f)), s)

    def retry(self, what, fn):
        wait = 5
        for k in range(5):
            try:
                return fn()
            except OSError as e:
                if k == 4:
                    raise OSError(tr(f"{what} failed: {e}", f"{what} başarısız: {e}")) from None
                self.say(self.f, tr(f"{what} failed ({e}), retrying…", f"{what} başarısız ({e}), yeniden deneniyor…"))
                time.sleep(wait)
                wait *= 2

    def fetch(self, url, name, f0, f1, what):
        """A download, kept for a day."""
        p = DL / name
        if not (p.exists() and time.time() - p.stat().st_mtime < 86_400):
            def progress(d, t):
                self.say(f0 + (f1 - f0) * (d / t if t else 0), f"{what} ({d >> 20}{f' / {t >> 20}' if t else ''} MB)")
            self.retry(what, lambda: net.download(url, p, progress))
        return p

    def grow(self, box):
        """The city's area, grown to a box of stops plus 3 km but never beyond its search area."""
        if box:
            a, b, c = self.area, geo.pad(box, 3000), self.city.search
            self.area = max(c[0], min(a[0], b[0])), max(c[1], min(a[1], b[1])), min(c[2], max(a[2], b[2])), min(c[3], max(a[3], b[3]))

    def meta(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))

    def run(self):
        DL.mkdir(parents=True, exist_ok=True)
        CITIES.mkdir(parents=True, exist_ok=True)
        clean()
        self.new.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.new, isolation_level=None)
        self.db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-64000;")
        for s in SCHEMA:
            self.db.execute(s)
        self.db.execute("BEGIN")
        self.pieces = native.Pieces()
        bus = self.city.bus
        if bus == cities.IETT:
            self.iett()
            self.metrobus()
        elif bus == cities.GTFS:
            self.feed()
        elif bus == cities.EGO:
            self.say(0.01, tr("EGO: reading the line list", "EGO: hat listesi okunuyor"))
            self.lines = self.retry(tr("EGO timetables", "EGO saatleri"), lambda: ego.fetch_lines(
                lambda i, n: self.say(0.01 + 0.18 * i / n, tr(f"EGO: timetables, line {i} of {n}", f"EGO: saatler, hat {i} / {n}")) if i % 10 == 0 or i == n else None))
        self.map()
        self.overlay()
        self.more()
        self.finish()

    # ---------------------------------------------------------------- İETT
    def iett(self):
        self.say(0.01, tr("İETT: checking the open-data catalogue", "İETT: açık veri kataloğu denetleniyor"))

        def package(p):
            r = json.loads(self.retry(tr("İBB catalogue", "İBB kataloğu"), lambda: net.request(CKAN + p)))["result"]["resources"]
            return [((x.get("name") or "").lower().strip(), (x.get("format") or "").lower(), x.get("url") or "",
                     f"{x.get('id')}@{x.get('last_modified') or x.get('created') or ''}") for x in r]

        feed, drawn = package("iett-gtfs-verisi"), package("iett-hat-guzergahlari")

        def pick(name, fmt=None):
            return next((r for r in feed if r[0] == name and fmt in (None, r[1])), None)

        need = {n: pick(n) for n in ("stops", "routes", "trips", "calendar")}
        # the zipped stop_times is complete; the CSV copy is cut off at a spreadsheet's row limit
        need["stop_times"] = pick("stop_times", "zip") or pick("stop_times")
        for n, r in need.items():
            if not r:
                raise OSError(tr(f"İETT feed has no {n} file", f"İETT verisinde {n} dosyası yok"))
        shapes = next((r for r in drawn if "json" in r[1] or r[2].endswith(".geojson")), None)
        stamp = "|".join(r[3] for r in need.values()) + "|" + (shapes[3] if shapes else "")
        if self.keep_bus(stamp):
            return
        files = {**need, **({"shapes": shapes} if shapes else {})}
        got = {}
        for i, (n, r) in enumerate(files.items()):
            name = f"iett-{n}." + ("geojson" if n == "shapes" else r[1])
            got[n] = self.fetch(r[2], name, 0.01 + 0.13 * i / len(files), 0.01 + 0.13 * (i + 1) / len(files),
                                tr(f"İETT: downloading {n}", f"İETT: {n} indiriliyor"))
        self.say(0.14, tr("İETT: reading timetables", "İETT: saatler okunuyor"))
        t = gtfs.read(got["stops"], got["routes"], got["trips"], got["calendar"], got["stop_times"], self.city.search)
        if shapes:
            self.say(0.18, tr("İETT: reading route shapes", "İETT: güzergâh çizimleri okunuyor"))
            gtfs.read_iett_shapes(got["shapes"], {t.routes[p.route][2] for p in t.patterns} - {""}, t.shapes)
        self.write_bus(t)
        self.meta("transit_fp", stamp)
        self.meta("gtfs_date", need["stop_times"][3].partition("@")[2][:10])

    def keep_bus(self, stamp):
        """Takes the bus lines over from the last sync when İETT has not published anything new."""
        if not self.city.file.exists():
            return False
        self.db.execute("COMMIT")
        self.db.execute("ATTACH DATABASE ? AS o", (str(self.city.file),))
        try:
            old = dict(self.db.execute("SELECT k,v FROM o.meta"))
            if old.get("transit_fp") != stamp or old.get("version") != VERSION:
                return False
            self.say(0.18, tr("İETT: unchanged since the last sync", "İETT: son eşitlemeden beri değişmemiş"))
            self.db.execute("BEGIN")
            for q in (f"stop SELECT * FROM o.stop WHERE id<{RAIL_STOP0}", f"line SELECT * FROM o.line WHERE id<{RAIL_LINE0}", f"variant SELECT * FROM o.variant WHERE id<{RAIL_VAR0}",
                      "trip SELECT * FROM o.trip", f"stop_variant SELECT * FROM o.stop_variant WHERE variant<{RAIL_VAR0}", f"shape SELECT * FROM o.shape WHERE id<{RAIL_VAR0}"):
                self.db.execute("INSERT INTO " + q)
            self.meta("transit_fp", stamp)
            self.meta("gtfs_date", old.get("gtfs_date", ""))
            self.db.execute("COMMIT")
        except sqlite3.Error:
            raise OSError(tr("the old data is damaged: remove the city and download it again", "eski veri bozuk: şehri kaldırıp yeniden indirin")) from None
        finally:
            self.db.execute("DETACH DATABASE o")
            self.db.execute("BEGIN")
        w, s, e, n = self.db.execute("SELECT min(lon),min(lat),max(lon),max(lat) FROM stop").fetchone()
        self.grow((w, s, e, n) if w is not None else None)
        return True

    def metrobus(self):
        """İETT lists the Metrobüs as bus lines that call at numbered platforms. Here it becomes a network like the metro: the
        platforms of a station are one stop, and its lines have a colour of their own. Data kept from a sync that did this stays."""
        ex, many = self.db.execute, self.db.executemany

        def long(s):
            for a, b in LONG.items():
                s = s.replace(a, b)
            return s

        platforms, names = {}, {}
        for id, code, name, la, lo in ex("SELECT id,code,name,lat,lon FROM stop WHERE mode=0 AND code GLOB ? ORDER BY code", (METROBUS,)):
            platforms.setdefault(code[:5], []).append((id, long(name), la, lo))
        station = {p[0]: s[0][0] for s in platforms.values() for p in s}
        if not station:
            return
        lines = {}
        for vid, line, stops, dists in ex("SELECT id,line,stops,dists FROM variant WHERE id<?", (RAIL_VAR0,)):
            stops = codec.numbers(stops)
            lines.setdefault(line, []).append((vid, stops, codec.numbers(dists), sum(s in station for s in stops)))
        for s in platforms.values():
            id, name = s[0][:2]
            names[id] = name
            ex("UPDATE stop SET code='',name=?,norm=?,lat=?,lon=?,mode=? WHERE id=?", (name, norm(f"{name} metrobüs"), sum(p[2] for p in s) / len(s), sum(p[3] for p in s) / len(s), Mode.METROBUS, id))
            many("DELETE FROM stop WHERE id=?", ((p[0],) for p in s[1:]))
        for line, vs in lines.items():
            if not any(v[3] for v in vs):
                continue
            for vid, stops, dists, _ in vs:
                seq = [(station.get(s, s), d) for s, d in zip(stops, dists)]
                seq = [x for i, x in enumerate(seq) if not i or x[0] != seq[i - 1][0]]
                ex("DELETE FROM stop_variant WHERE variant=?", (vid,))
                if len(seq) < 2:  # from one platform of a station to another
                    ex("DELETE FROM variant WHERE id=?", (vid,))
                    ex("DELETE FROM trip WHERE variant=?", (vid,))
                    continue
                ids = [s for s, _ in seq]
                ex("UPDATE variant SET stops=?,dists=? WHERE id=?", (codec.ints(ids), codec.ints([d for _, d in seq]), vid))
                many("INSERT INTO stop_variant VALUES(?,?,?)", ((s, vid, i) for i, s in enumerate(ids)))
                if ids[-1] in names:
                    ex("UPDATE variant SET headsign=? WHERE id=?", (names[ids[-1]], vid))
            if sum(v[3] for v in vs) * 2 < sum(len(v[1]) for v in vs):
                continue  # a bus that only calls at a station
            ref, name = ex("SELECT ref,name FROM line WHERE id=?", (line,)).fetchone()
            if not name:
                ends = codec.numbers(ex("SELECT stops FROM variant WHERE line=? ORDER BY ntrips DESC,id", (line,)).fetchone()[0])
                name = " - ".join(ex("SELECT name FROM stop WHERE id=?", (s,)).fetchone()[0] for s in (ends[0], ends[-1]))
            name = long(name)
            ex("UPDATE line SET name=?,norm=?,mode=?,color=? WHERE id=?", (name, norm(f"{ref} {name} metrobüs"), Mode.METROBUS, mode_color(Mode.METROBUS), line))

    # ---------------------------------------------------------------- a plain GTFS feed: one zip (ESHOT) or a dataset's files (Kocaeli)
    def feed(self):
        op, url, id = self.city.operator, self.city.gtfs, self.city.id
        need, files, date = ("stops", "routes", "trips", "calendar"), {}, ""
        what = tr(f"{op}: downloading timetables", f"{op}: saatler indiriliyor")
        if url.endswith(".zip"):
            z = self.fetch(url, f"{id}-gtfs.zip", 0.01, 0.12, what)
            try:
                with zipfile.ZipFile(z) as f:
                    for n in f.namelist():
                        base = n.rsplit("/", 1)[-1].lower()
                        if base.endswith(".txt") and base[:-4] in need + ("shapes",):
                            files[base[:-4]] = p = DL / f"{id}-{base}"
                            with f.open(n) as src, open(p, "wb") as dst:
                                while b := src.read(1 << 20):
                                    dst.write(b)
            except zipfile.BadZipFile:
                z.unlink()
                raise OSError(tr(f"{op}'s file is damaged", f"{op} dosyası bozuk")) from None
            files["stop_times"] = z
        else:
            try:
                att = [(str(a.get("fileName", "")).rsplit("/", 1)[-1].strip().lower(), a.get("id"), str(a.get("uploadedAt", "")))
                       for a in json.loads(self.retry(tr(f"{op} catalogue", f"{op} kataloğu"), lambda: net.request(url)))["attachments"]]
            except (ValueError, KeyError, TypeError, AttributeError):
                raise OSError(tr(f"{op} catalogue unreadable", f"{op} kataloğu okunamadı")) from None
            # a re-upload can leave the old file listed next to the new one: the newest copy of each file
            want = {n: max((a for a in att if a[0] == n + ".txt" and a[1]), key=lambda a: a[2], default=None) for n in need + ("shapes", "stop_times")}
            want = {n: a for n, a in want.items() if a}
            for i, (n, a) in enumerate(want.items()):
                files[n] = self.fetch(f"{url.partition('/OpenDataPublic/')[0]}/OpenDataPublic/attachments/{a[1]}/download", f"{id}-{n}-{a[1]}.txt",
                                      0.01 + 0.11 * i / len(want), 0.01 + 0.11 * (i + 1) / len(want), what)
            date = max((a[2] for a in want.values()), default="")[:10]
        for n in need + ("stop_times",):
            if n not in files:
                raise OSError(tr(f"{op} feed has no {n} file", f"{op} verisinde {n} dosyası yok"))
        if not date:
            d = max((r.get("start_date", "") for r in rows(files["calendar"])), default="")
            date = f"{d[:4]}-{d[4:6]}-{d[6:]}" if len(d) == 8 else d
        self.say(0.12, tr(f"{op}: reading timetables", f"{op}: saatler okunuyor"))
        t = gtfs.read(*(files[n] for n in need), files["stop_times"], self.city.search, bus_only=True)
        if "shapes" in files:
            self.say(0.17, tr(f"{op}: reading route shapes", f"{op}: güzergâh çizimleri okunuyor"))
            gtfs.read_shapes(files["shapes"], {p.shape() for p in t.patterns} - {""}, t.shapes, self.city.search)
        self.write_bus(t)
        self.meta("gtfs_date", date)

    def write_bus(self, t):
        op = self.city.operator
        if not t.patterns:
            raise OSError(tr(f"{op} feed has no usable trips", f"{op} verisinde kullanılabilir sefer yok"))
        ex, many = self.db.execute, self.db.executemany
        many("INSERT INTO stop VALUES(?,?,?,?,?,?,0)", ((i + 1, c, n, norm(n), la, lo) for i, (c, n, la, lo) in enumerate(t.stops)))
        self.grow(geo.bbox((s[2], s[3]) for s in t.stops))
        by_ref = {}
        for p in t.patterns:
            by_ref.setdefault(t.routes[p.route][0], []).append(p)
        lines, shapes = {}, {}
        for i, ref in enumerate(sorted(by_ref, key=lambda r: (len(r), r)), 1):
            # one line per public number; its name is the one of its busiest variant
            name = t.routes[max(by_ref[ref], key=lambda p: len(p.trips)).route][1]
            lines[ref] = i
            ex("INSERT INTO line VALUES(?,?,?,?,0,?)", (i, ref, name, norm(f"{ref} {name}"), BUS_COLOR))
        for vid, p in enumerate(t.patterns, 1):
            ref, _, code = t.routes[p.route]
            k = p.shape() or code  # İETT keys shapes by route code, plain GTFS by the trips' shape_id
            if k in t.shapes and k not in shapes:
                shapes[k] = len(shapes) + 1
                ex("INSERT INTO shape VALUES(?,?)", (shapes[k], codec.shape(t.shapes[k])))
            ids = [s + 1 for s in p.stops]
            ex("INSERT INTO variant VALUES(?,?,?,?,?,?,?,?,?)", (vid, lines[ref], p.dir, p.headsign(), code, shapes.get(k, 0), codec.ints(ids), codec.ints(p.dists), len(p.trips)))
            many("INSERT INTO trip VALUES(?,?,?,?)", ((vid, *x) for x in p.trips))
            many("INSERT INTO stop_variant VALUES(?,?,?)", ((s, vid, i) for i, s in enumerate(ids)))

    # ---------------------------------------------------------------- the map, places and lines from OpenStreetMap
    def map(self):
        c, op = self.city, self.city.bus
        f = self.fetch(c.map_url, f"{c.region}.osm.pbf", 0.2, 0.42, tr("Map: downloading", "Harita: indiriliyor"))
        self.say(0.42, tr("Map: reading lines and lakes", "Harita: hatlar ve göller okunuyor"))

        def want(t):
            return osm.rail_route(t) or op in (cities.EGO, cities.OSM) and osm.bus_route(t) or t.get("type") == "multipolygon" and (osm.area_kind(t) or osm.category(t) is not None)

        try:
            ex = osm.Extract(f, c.search if op == cities.EGO else self.area, want)
            self.read(ex)
        except OSError:
            f.unlink(missing_ok=True)  # damaged or cut short: fetched again next time
            raise
        ex.close()

    def read(self, ex):
        c, pc, db = self.city, self.pieces, self.db
        is_ego = c.bus == cities.EGO
        self.say(0.45, tr("Map: reading streets and places", "Harita: sokaklar ve yerler okunuyor"))
        self.coast, places, streets, stops = [], [], {}, []
        roads = native.Roads() if is_ego else None
        fitted, n = not is_ego, 0

        def place(uid, t, la, lo):
            cat = osm.category(t)
            if cat is not None:
                name = t.get("name", "")
                places.append((uid, la, lo, cat, osm.place_rank(t) if cat == osm.SETTLEMENT else 9, name,
                               norm(f"{name} {t.get('name:en', '')} {t.get('brand', '')}"), osm.poi_label(t), osm.poi_info(t)))

        def middle(g):
            return (min(g[1::2]) + max(g[1::2])) / 2, (min(g[::2]) + max(g[::2])) / 2

        for typ, id, t, ptr, k in ex.elements():
            n += 1
            if n % 50_000 == 0:
                self.say(0.45 + 0.3 * min(1, n / 1_500_000), tr("Map: reading streets and places", "Harita: sokaklar ve yerler okunuyor") + f" ({n // 1000}k)")
            if typ == "n":
                lo, la = native.doubles(ptr, 1)
                if is_ego and osm.bus_stop(t):
                    stops.append((t.get("ref"), t.get("name", ""), la, lo))
                place(id * 4, t, la, lo)
                continue
            if not fitted:  # the nodes are through: how far do EGO's stops reach?
                fitted = True
                pos = ego.place(self.lines, stops)
                self.grow(ego.extent(self.lines, pos))
                ex.set_area(self.area)
            if "highway" in t:
                kind = osm.road_kind(t)
                if kind:
                    name = t.get("name")
                    pc.line(kind, ptr, osm.road_level(kind, t["highway"]), name, n=k)
                    if name and kind > osm.SERVICE:
                        lo, la = native.doubles(ptr + 16 * (k // 2), 1)
                        streets.setdefault((name, int(la * 100), int(lo * 100)), (la, lo))
                    if roads and osm.drivable(t):
                        roads.add(ptr, k)
                continue
            if t.get("natural") == "coastline":
                self.coast.append(native.doubles(ptr, k))
                continue
            if t.get("railway") in osm._RAIL:
                if t.get("tunnel", "no") == "no":  # underground: the line layer shows those
                    pc.line(osm.RAILWAY, ptr, 1, n=k)
                continue
            kind, cat = osm.area_kind(t), osm.category(t)
            if kind or cat is not None:
                g = native.doubles(ptr, k)
                if kind and k >= 4 and g[:2] == g[-2:]:
                    pc.polygon(kind, [g], 0 if kind == osm.WATER else 1)
                if cat is not None:
                    place(id * 4 + 1, t, *middle(g))
        self.say(0.76, tr("Map: lakes, forests and parks", "Harita: göller, ormanlar ve parklar"))
        routes, bus = [], []
        for r in ex.relations:
            if osm.rail_route(r.tags):
                routes.append(r)
            elif osm.bus_route(r.tags):
                bus.append(r)
            else:
                rings, _ = osm.join([w for _k, w in ((m, ex.way(m[1])) for m in r.members if m[0] == 1 and m[2] in ("outer", "inner", "")) if w], False)
                rings = [g for g in rings if len(g) >= 8]
                if not rings:
                    continue
                kind = osm.area_kind(r.tags)
                la, lo = middle(max(rings, key=len))
                if not self.touches(rings):
                    continue
                if kind:
                    pc.polygon(kind, rings, 0 if kind == osm.WATER else 1)
                if geo.inside(self.area, la, lo):
                    place(r.id * 4 + 2, r.tags, la, lo)
        if is_ego:  # places were read before the area was known
            places = [p for p in places if geo.inside(self.area, p[1], p[2])]
        db.executemany("INSERT OR REPLACE INTO poi VALUES(?,?,?,?,?,?,?,?,?)", places)
        db.executemany("INSERT INTO street VALUES(?,?,?,?)", ((name, norm(name), *p) for (name, *_), p in streets.items()))
        self.meta("places", sum(p[3] != osm.SETTLEMENT for p in places))
        self.say(0.78, tr("Metro, tram and ferry lines", "Metro, tramvay ve vapur hatları"))
        self.rail(ex, routes)
        if c.bus == cities.OSM:
            self.say(0.8, tr("Bus lines from OpenStreetMap", "OpenStreetMap'ten otobüs hatları"))
            self.osm_bus(ex, bus)
        elif is_ego:
            self.say(0.8, tr("EGO: following the lines along the streets", "EGO: hatlar sokaklar boyunca izleniyor"))
            shapes = {}
            for r in sorted(bus, key=lambda r: r.id):
                ways = ex.ways(r)
                if ways and self.touches(ways) and r.tags.get("ref"):
                    rings, chains = osm.join(ways, False)
                    parts = [native.simplify(p, TOL) for p in chains + rings]
                    for ref in r.tags["ref"].split(";"):  # a ref may hold several codes; the first route per code wins
                        shapes.setdefault(ref.strip(), parts)
            roads.build()
            pos = ego.place(self.lines, stops)
            by_osm = len(pos)
            ego.follow(self.lines, pos, shapes, roads)
            roads.close()
            t = ego.to_transit(self.lines, pos, shapes)
            self.write_bus(t)
            missing = len({s[0] for l in self.lines for s in l.stops} - set(pos))
            self.meta("ego", json.dumps({"lines": len(t.patterns), "of": len(self.lines), "placed": by_osm, "along": len(pos) - by_osm, "missing": missing}))
            self.meta("gtfs_date", time.strftime("%Y-%m-%d"))

    def touches(self, shapes):
        w, s, e, n = self.area
        return any(min(g[::2]) <= e and max(g[::2]) >= w and min(g[1::2]) <= n and max(g[1::2]) >= s for g in shapes)

    def osm_bus(self, ex, rels):
        """Cities without open timetables: each OpenStreetMap bus route becomes a variant with its stops and shape."""
        t, at, dirs = gtfs.Transit(), {}, {}
        for r in sorted(rels, key=lambda r: r.id):
            ways = ex.ways(r, ("platform",))
            if not ways or not self.touches(ways):
                continue
            nodes = [m for m in r.members if m[0] == 0]
            # platforms carry the names riders know; stop positions when a route has none
            calls = [m for m in nodes if m[2].startswith("platform")] or [m for m in nodes if m[2].startswith("stop")]
            seq = []
            for _, id, _ in calls:
                if not (p := ex.node(id)):
                    continue
                if id not in at:
                    at[id] = len(t.stops)
                    t.stops.append((p[2].get("ref", ""), title(p[2].get("name") or tr("Stop", "Durak")), p[0], p[1]))
                if not seq or seq[-1] != at[id]:
                    seq.append(at[id])
            if len(seq) < 2:
                continue
            ref = r.tags.get("ref", "").strip() or r.tags.get("name", "?")[:10]
            name = re.sub(rf"^\s*(Otobüs|Bus)?\s*{re.escape(ref)}\s*[:\-–]?\s*", "", r.tags.get("name", ref), flags=re.I)
            t.routes.append((ref, title(name), ""))
            p = gtfs.Pattern(len(t.routes) - 1, seq, dirs.get(ref, 0))
            dirs[ref] = p.dir + 1
            p.heads[t.stops[seq[-1]][1]] = 1
            rings, chains = osm.join(ways, False)
            t.shapes[f"osm:{r.id}"] = [native.simplify(g, TOL) for g in chains + rings]
            p.shapes[f"osm:{r.id}"] = 1
            t.patterns.append(p)
        t.measure()
        self.write_bus(t)
        self.meta("gtfs_date", time.strftime("%Y-%m-%d"))

    def rail(self, ex, rels):
        stations, lines, next_stop, ends = {}, {}, RAIL_STOP0, []

        def station(name, la, lo, mode):
            """Platforms of one station within 600 m are one stop."""
            nonlocal next_stop
            near = stations.setdefault(norm(re.sub(r"\b(iskelesi|istasyonu|durağı|peronu?)\b", "", name, flags=re.I)), [])
            for s in near:
                if geo.dist(la, lo, s[2], s[3]) < 600:
                    return s
            near.append((next_stop, title(name), la, lo, mode))
            next_stop += 1
            return near[-1]

        def tint(t):
            m = re.fullmatch(r"#?([0-9a-fA-F]{6})", t.get("colour", "").strip())
            return int(m[1], 16) if m else None

        marmaray, ex_ = set(), self.db.execute
        # a line's longest route first: it names the line and is the one shown (Marmaray: Halkalı - Gebze, not the short runs)
        for r in sorted(rels, key=lambda r: (r.tags.get("ref") or r.tags.get("name") or "", -sum(m[2].startswith("stop") for m in r.members))):
            t = r.tags
            ways = ex.ways(r, ("platform",))
            if not ways or not self.touches(ways):
                continue
            if t["route"] == "ferry" and sum(geo.inside(self.area, g[i + 1], g[i]) for g in ways for i in range(0, len(g), 2)) * 2 < sum(len(g) // 2 for g in ways):
                continue  # a long-distance ferry that only calls here
            mode = (Mode.TRAM if t["route"] == "train" and t.get("ref", "").startswith("T") else
                    {"subway": Mode.METRO, "light_rail": Mode.METRO, "monorail": Mode.METRO, "tram": Mode.TRAM, "funicular": Mode.CABLE,
                     "aerialway": Mode.CABLE, "ferry": Mode.FERRY}.get(t["route"], Mode.TRAIN))
            seq = []
            nodes = [m for m in r.members if m[2].startswith("stop")] or [m for m in r.members if m[2].startswith("platform")]
            for k, id, _ in nodes:
                p = ex.node(id) if k == 0 else None
                if p and p[2].get("name"):
                    s = station(p[2]["name"], p[0], p[1], mode)
                    if not seq or seq[-1] is not s:
                        seq.append(s)
            name = t.get("name", "")
            ref = t.get("ref", "").strip()
            cut = False
            if not ref:  # it often leads the name instead ("M5 (Kızılay – İlkbahar) Metro Hattı")
                m = re.match(r"[A-Z]{1,2}\d{1,2}[a-z]?\b", name)
                ref = m[0] if m else "Ferry" if mode == Mode.FERRY else (name or "?")[:12]
                cut = not m
            name = name or ref
            key = mode, ref, *(norm(name).split()[:2] if mode == Mode.FERRY and "ref" not in t else ())
            # the same number in another place is another line: Kocaeli's T1 is not İstanbul's
            x = [v for g in ways for v in g[::2]]
            y = [v for g in ways for v in g[1::2]]
            box = min(x), min(y), max(x), max(y)
            same = lines.setdefault(key, [])
            line = next((l for l in same if mode == Mode.FERRY or box[0] <= l[1][2] and box[2] >= l[1][0] and box[1] <= l[1][3] and box[3] >= l[1][1]), None)
            color = tint(t)
            if line and line[2] is None and color is not None:  # only some of a line's routes may name its colour
                line[2] = color
                ex_("UPDATE line SET color=? WHERE id=?", (color, line[0]))
            if not line:
                line = [RAIL_LINE0 + sum(map(len, lines.values())), box, color]
                same.append(line)
                color = mode_color(mode) if color is None else color
                long = name if cut or mode == Mode.FERRY else re.sub(rf"^\s*{re.escape(ref)}(?!\w)\s*[:\-–]?\s*", "", name)
                ex_("INSERT INTO line VALUES(?,?,?,?,?,?)", (line[0], ref, long, norm(f"{ref} {long}"), mode, color))
            vid = RAIL_VAR0 + len(ends)
            ex_("INSERT INTO shape VALUES(?,?)", (vid, codec.shape([native.simplify(w, TOL) for w in ways])))
            d = [0]
            for a, b in zip(seq, seq[1:]):
                d.append(d[-1] + int(geo.dist(a[2], a[3], b[2], b[3])))
            # the last stop, not the "to" tag: they disagree on some ferry routes
            ends.append(title(seq[-1][1] if seq else t.get("to") or name))
            ids = [s[0] for s in seq]
            if "Marmaray" in name:
                marmaray.update(ids)
            ex_("INSERT INTO variant VALUES(?,?,0,?,?,?,?,?,0)", (vid, line[0], ends[-1], f"osm:{r.id}", vid, codec.ints(ids), codec.ints(d if seq else [])))
            self.db.executemany("INSERT INTO stop_variant VALUES(?,?,?)", ((s, vid, i) for i, s in enumerate(ids)))
        self.db.executemany("INSERT INTO stop VALUES(?,?,?,?,?,?,?)", ((s[0], "", s[1], norm(s[1] + (" Marmaray" if s[0] in marmaray else "")), *s[2:]) for l in stations.values() for s in l))

    # ---------------------------------------------------------------- everything into map cells
    def overlay(self):
        db, pc = self.db, self.pieces
        self.say(0.82, tr("Building the coastline", "Kıyı şeridi oluşturuluyor"))
        w, s, e, n = self.area
        c, d = self.city.area, 0.0005
        land, box = osm.land_box(self.coast, (w + d, s + d, e - d, n - d), (c[0] + d, c[1] + d, c[2] - d, c[3] - d))
        self.area = box[0] - d, box[1] - d, box[2] + d, box[3] + d
        if land:
            pc.polygon(osm.LAND, land, 0)
        self.meta("land", int(land is not None))
        self.meta("land_area", ",".join(map(str, box)))
        self.say(0.84, tr("Drawing lines, stops and places into the map", "Hatlar, duraklar ve yerler haritaya çiziliyor"))
        for (b,) in db.execute("SELECT data FROM shape WHERE id IN (SELECT v.shape FROM variant v JOIN line l ON l.id=v.line WHERE l.mode=?)", (Mode.BUS,)):
            for p in codec.parts(b):
                pc.line(osm.BUS, p, 0)
        colors, drawn = {}, set()
        for mode, color, stops, id, b in db.execute("SELECT l.mode,l.color,v.stops,s.id,s.data FROM variant v JOIN line l ON l.id=v.line JOIN shape s ON s.id=v.shape WHERE l.mode!=?", (Mode.BUS,)):
            for i in codec.numbers(stops):
                colors.setdefault(i, color)
            if id in drawn:  # variants of a Metrobüs line can share one
                continue
            drawn.add(id)
            for p in codec.parts(b):
                pc.line(osm.FERRY if mode == Mode.FERRY else osm.RAIL, p, 0, color=color)
        for id, la, lo, mode, name in db.execute("SELECT id,lat,lon,mode,name FROM stop"):
            if mode == Mode.BUS:
                pc.point(osm.STOP, lo, la, 2, ref=id)
            else:
                pc.point(osm.STATION, lo, la, 1, name, colors.get(id, mode_color(mode)), id)
        for la, lo, cat, rank, name in db.execute("SELECT lat,lon,cat,rank,name FROM poi"):
            if cat == osm.SETTLEMENT:
                pc.point(osm.PLACE, lo, la, 0 if rank <= 2 else 1 if rank <= 4 else 2, name, ref=rank)
            else:
                pc.point(osm.POI, lo, la, 2, name or None, ref=cat)
        self.say(0.86, tr("Packing map cells", "Harita hücreleri paketleniyor"))
        db.executemany("INSERT INTO cell VALUES(?,?,?,?)", pc.cells())

    def more(self):
        """Overture's places. The city is complete without them, so nothing here may stop the sync."""
        try:
            overture.add(self.db, self.area, lambda f, t: self.say(0.88 + 0.09 * f, t))
        except (OSError, ValueError, KeyError) as e:
            self.meta("more_error", str(e) or type(e).__name__)

    def finish(self):
        self.say(0.97, tr("Finishing", "Bitiriliyor"))
        for s in INDEXES:
            self.db.execute(s)
        self.meta("area", ",".join(map(str, self.area)))
        self.meta("synced_at", int(time.time()))
        self.meta("version", VERSION)  # last: a file without it is not complete
        self.db.execute("COMMIT")
        self.db.close()
        os.replace(self.new, self.city.file)
        shared = sum(c.region == self.city.region for c in cities.ALL) > 1
        for f in DL.glob("*"):  # another city's download may be waiting to be continued
            mine = f.name.startswith("iett-" if self.city.bus == cities.IETT else self.city.id + "-")
            if mine or f.name.startswith(self.city.region) and not shared:
                f.unlink(missing_ok=True)


def main():
    def out(**d):
        print(json.dumps(d, ensure_ascii=False), flush=True)

    lang.init(sys.argv[2] if len(sys.argv) > 2 else Settings()["lang"])
    city = cities.BY_ID[sys.argv[1]]
    s = Sync(city, lambda f, t: out(f=round(f, 4), s=t))
    try:
        s.run()
        out(done=True)
    except (OSError, sqlite3.Error, ValueError, KeyError) as e:
        s.new.unlink(missing_ok=True)
        out(error=str(e) or type(e).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
