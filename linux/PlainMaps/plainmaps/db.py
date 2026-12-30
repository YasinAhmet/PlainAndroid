"""A downloaded city's database: transit, places and map cells (schema of Store.kt), and searching several cities at once."""
from array import array
import sqlite3
import threading
from functools import lru_cache
from math import cos, radians

from . import cities, codec, geo, osm
from .lang import tr
from .store import shared
from .text import lower, norm


class Mode:
    BUS, METRO, TRAM, CABLE, FERRY, TRAIN, METROBUS, DOLMUS = range(8)
    BUSES = BUS, METROBUS  # the lines of the bus operator, with a timetable


BUS_COLOR = 0x26C6DA
_COLORS = (BUS_COLOR, 0xE53935, 0xFB8C00, 0x8D6E63, 0x29B6F6, 0x5C6BC0, 0x8BC34A, 0x5B8DEF)


def mode_color(m):
    return _COLORS[m]


def mode_name(m):
    return (tr("Bus", "Otobüs"), "Metro", tr("Tram", "Tramvay"), tr("Funicular / cable car", "Füniküler / teleferik"), tr("Ferry", "Vapur"), tr("Train", "Tren"), "Metrobüs", "Dolmuş")[m]


# Id ranges keep the transit sources apart
RAIL_STOP0, RAIL_LINE0, RAIL_VAR0 = 10_000_000, 100_000, 1_000_000
DOLMUS_STOP0, DOLMUS_LINE0, DOLMUS_VAR0 = 20_000_000, 200_000, 2_000_000  # these come with the app (shared/maps), not with the city
HAIL = "Yol üstü"  # not a stop: a point of a dolmuş line where nothing is marked
MORE_ID = 1 << 50  # places from Overture Maps have ids from here on

SCHEMA = (
    "CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)",
    "CREATE TABLE stop(id INTEGER PRIMARY KEY, code TEXT, name TEXT, norm TEXT, lat REAL, lon REAL, mode INTEGER)",
    "CREATE TABLE line(id INTEGER PRIMARY KEY, ref TEXT, name TEXT, norm TEXT, mode INTEGER, color INTEGER)",
    "CREATE TABLE variant(id INTEGER PRIMARY KEY, line INTEGER, dir INTEGER, headsign TEXT, code TEXT, shape INTEGER, stops BLOB, dists BLOB, ntrips INTEGER)",
    "CREATE TABLE trip(variant INTEGER, days INTEGER, start INTEGER, dur INTEGER)",
    "CREATE TABLE stop_variant(stop INTEGER, variant INTEGER, idx INTEGER)",
    "CREATE TABLE shape(id INTEGER PRIMARY KEY, data BLOB)",
    "CREATE TABLE poi(id INTEGER PRIMARY KEY, lat REAL, lon REAL, cat INTEGER, rank INTEGER, name TEXT, norm TEXT, label TEXT, info TEXT)",
    "CREATE TABLE street(name TEXT, norm TEXT, lat REAL, lon REAL)",
    "CREATE TABLE cell(lvl INTEGER, x INTEGER, y INTEGER, data BLOB, PRIMARY KEY(lvl, x, y)) WITHOUT ROWID",
)
INDEXES = (
    "CREATE INDEX stop_lat ON stop(lat)", "CREATE INDEX variant_line ON variant(line)", "CREATE INDEX trip_variant ON trip(variant)",
    "CREATE INDEX sv_stop ON stop_variant(stop)", "CREATE INDEX poi_lat ON poi(lat)",
)


def decode_box(s):
    try:
        b = tuple(float(x) for x in s.split(","))
        return b if len(b) == 4 else None
    except (ValueError, AttributeError):
        return None


class Stop:
    __slots__ = "store", "id", "code", "name", "lat", "lon", "mode"

    def __init__(self, store, *row):
        self.store = store
        self.id, self.code, self.name, self.lat, self.lon, self.mode = row


class Variant:
    __slots__ = "store", "id", "line", "ref", "name", "mode", "color", "dir", "head", "shape", "stops", "dists", "ntrips"

    def __init__(self, store, *row):
        self.store = store
        self.id, self.line, self.ref, self.name, self.mode, self.color, self.dir, self.head, self.shape, stops, dists, self.ntrips = row
        self.stops, self.dists = codec.numbers(stops), codec.numbers(dists)

    @property
    def anywhere(self):
        """A dolmuş: it stops where one asks, and nobody publishes its times."""
        return self.mode == Mode.DOLMUS

    def index(self, stop):
        return self.stops.index(stop)


class Place:
    __slots__ = "store", "id", "lat", "lon", "cat", "rank", "name", "label", "info"

    def __init__(self, store, *row):
        self.store = store
        self.id, self.lat, self.lon, self.cat, self.rank, self.name, self.label, self.info = row

    @property
    def title(self):
        return self.name or self.label


_STOP = "SELECT id,code,name,lat,lon,mode FROM stop"
_VARIANT = "SELECT v.id,v.line,l.ref,l.name,l.mode,l.color,v.dir,v.headsign,v.shape,v.stops,v.dists,v.ntrips FROM {0}.variant v JOIN {0}.line l ON l.id=v.line"
_PLACE = "SELECT id,lat,lon,cat,rank,name,label,info FROM poi"


class Store:
    """Read-only; every thread has its own connection. The city's dolmuş lines come from a file of their own ([dolmus]) and look
    like the rest: the tables are joined by views."""

    def __init__(self, city, path=None, dolmus=None):
        self.city, self.path, self.local, self.net, self.lock = city, path or city.file, threading.local(), None, threading.Lock()
        self.dolmus = dolmus or shared(f"dolmus_{city.id}.db")
        self.dolmus = self.dolmus if self._readable(self.dolmus) else None
        self.conns = []
        m = dict(self.q("SELECT k,v FROM meta"))
        self.area = decode_box(m.get("area"))
        if "version" not in m or not self.area:
            raise ValueError("not a finished city")
        self.meta = m
        self.dolmus_source = self.q("SELECT v FROM dol.meta WHERE k='source'")[0][0] if self.dolmus else ""
        self.land = decode_box(m.get("land_area")) if m.get("land") == "1" else None
        self.piers = array("q", (r[0] for r in self.q("SELECT id FROM stop WHERE mode=? ORDER BY id", Mode.FERRY)))
        self.trips = lru_cache(400)(self._trips)
        self.variant = lru_cache(1000)(self._variant)

    @staticmethod
    def _readable(path):
        try:
            c = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro&immutable=1", uri=True)
            try:
                return c.execute("SELECT count(*) FROM meta WHERE k='version'").fetchone()[0] == 1
            finally:
                c.close()
        except sqlite3.Error:
            return False

    def q(self, sql, *args):
        c = getattr(self.local, "c", None)
        if c is None:
            c = self.local.c = sqlite3.connect(f"{self.path.absolute().as_uri()}?mode=ro", uri=True, check_same_thread=False)
            if self.dolmus:
                c.execute("ATTACH ? AS dol", (f"{self.dolmus.absolute().as_uri()}?mode=ro&immutable=1",))
                for t in ("stop", "line", "variant", "shape", "stop_variant"):
                    c.execute(f"CREATE TEMP VIEW {t} AS SELECT * FROM main.{t} UNION ALL SELECT * FROM dol.{t}")
            self.conns.append(c)
        return c.execute(sql, args).fetchall()

    def close(self):
        for c in self.conns:
            c.close()

    def cells(self, lvl, x, y):
        """What is drawn in a map cell: the city's part and the dolmuş lines'."""
        return [r[0] for t in (("main", "dol") if self.dolmus else ("main",)) for r in self.q(f"SELECT data FROM {t}.cell WHERE lvl=? AND x=? AND y=?", lvl, x, y)]

    def _variants(self, dolmus):
        return _VARIANT.format("dol" if dolmus and self.dolmus else "main")

    # ---- transit
    def stop(self, id):
        r = self.q(_STOP + " WHERE id=?", id)
        return Stop(self, *r[0]) if r else None

    def stops(self, ids):
        ids, out = list(set(ids)), {}
        for i in range(0, len(ids), 500):
            for r in self.q(f"{_STOP} WHERE id IN ({','.join(map(str, ids[i:i + 500]))})"):
                out[r[0]] = Stop(self, *r)
        return out

    def _near(self, sql, lat, lon, r):
        dla, dlo = r / 111_320.0, r / (111_320.0 * cos(radians(lat)))
        return self.q(sql + " WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?", lat - dla, lat + dla, lon - dlo, lon + dlo)

    def stops_near(self, lat, lon, r, limit=80, hail=False):
        """(metres, stop), nearest first. [hail]: also the points where a dolmuş passes without a stop."""
        out = [(d, Stop(self, *s)) for s in self._near(_STOP, lat, lon, r) if (hail or s[2] != HAIL) and (d := geo.dist(lat, lon, s[3], s[4])) <= r]
        return sorted(out, key=lambda x: x[0])[:limit]

    def where(self, x):
        """A stop's name; for a dolmuş stop without one, what it is near to."""
        if x.mode != Mode.DOLMUS or x.name not in (HAIL, "Minibüs Durağı"):
            return x.name
        near = next((y.name for _, y in self.stops_near(x.lat, x.lon, 400) if y.name != "Minibüs Durağı"), None)
        return tr(f"near {near}", f"{near} yakını") if near else tr("on the way", "yol üstü")

    def places_near(self, lat, lon, r, limit=40, more=True):
        """[more]: also the places that are drawn only when zoomed in closely."""
        out = [(d, Place(self, *p)) for p in self._near(_PLACE, lat, lon, r) if p[3] != osm.SETTLEMENT and (more or p[0] < MORE_ID) and (d := geo.dist(lat, lon, p[1], p[2])) <= r]
        return sorted(out, key=lambda x: x[0])[:limit]

    def _variant(self, id):
        r = self.q(self._variants(id >= DOLMUS_VAR0) + " WHERE v.id=?", id)
        return Variant(self, *r[0]) if r else None

    def variants(self, line):
        """Of a line, the busiest first."""
        return [Variant(self, *r) for r in self.q(self._variants(line >= DOLMUS_LINE0) + " WHERE v.line=? ORDER BY v.ntrips DESC, v.id", line)]

    def serving(self, stops):
        """(stop, variant, index of the stop in the variant)."""
        return self.q(f"SELECT stop,variant,idx FROM stop_variant WHERE stop IN ({','.join(map(str, stops))})")

    def _trips(self, variant):
        """(days, start second, duration), by start."""
        return self.q("SELECT days,start,dur FROM trip WHERE variant=? ORDER BY start", variant)

    def geometry(self, v):
        """The line drawn for a variant: its shape, or its stops joined when there is none."""
        r = self.q("SELECT data FROM shape WHERE id=?", v.shape) if v.shape else None
        if r and (p := codec.parts(r[0][0])):
            return p
        at = self.stops(v.stops)
        return [array("d", (c for s in v.stops if s in at for c in (at[s].lon, at[s].lat)))]

    def place(self, id):
        r = self.q(_PLACE + " WHERE id=?", id)
        return Place(self, *r[0]) if r else None

    def line(self, id):
        """(ref, name, mode, colour)"""
        r = self.q("SELECT ref,name,mode,color FROM line WHERE id=?", id)
        return r[0] if r else None

    def line_by_ref(self, ref):
        r = self.q(f"SELECT id FROM line WHERE ref=? AND id<{RAIL_LINE0}", ref)
        return r[0][0] if r else None

    def counts(self):
        def n(sql):
            return self.q("SELECT count(*) FROM " + sql)[0][0]
        b, r, d, s, p = n(f"line WHERE id<{RAIL_LINE0}"), n(f"line WHERE id>={RAIL_LINE0} AND id<{DOLMUS_LINE0}"), n(f"line WHERE id>={DOLMUS_LINE0}"), n(f"stop WHERE name!='{HAIL}'"), self.meta.get("places", "?")
        p = int(p) + self.more if p.isdigit() else p
        return tr(f"{b} bus lines · {r} rail/ferry lines · ", f"{b} otobüs hattı · {r} raylı/vapur hattı · ") + (tr(f"{d} dolmuş lines · ", f"{d} dolmuş hattı · ") if d else "") + tr(f"{s} stops · {p} places", f"{s} durak · {p} yer")

    @property
    def more(self):
        """How many of the places came from Overture Maps (overture.py)."""
        return int(self.meta.get("more") or 0)


class Hit:
    """A search result. kind: line, stop, place or street."""
    __slots__ = "kind", "store", "id", "title", "sub", "lat", "lon", "color", "badge", "dist", "rank"

    def __init__(self, kind, store, id, title, sub, lat, lon, color, badge=None):
        self.kind, self.store, self.id, self.title, self.sub, self.lat, self.lon, self.color, self.badge = kind, store, id, title, sub, lat, lon, color, badge
        self.dist = 0
        self.rank = {"place": 1, "street": 2, "stop": 3}.get(kind, 9)  # what is meant by a name first; 0: a town, 4: a place of Overture's


def search(stores, text, near, kinds=("line", "stop", "place", "street"), cats=None, limit=200):
    """Lines, stops, places and streets of all cities. Every word typed must begin a word of the name; names holding exactly
    these words come first ("şok" is a shop before it is half a "sokak"), then the nearest to [near] (lat, lon)."""
    n = norm(text)
    if not n:
        return []
    words = n.split()
    where = " AND ".join(["' '||norm LIKE ?"] * len(words))
    like = [f"% {w}%" for w in words]
    exact, whole = "(' '||norm||' ' LIKE ?)", f"% {n} %"
    la, lo = near
    k = cos(radians(la)) ** 2
    order = " ORDER BY " + exact + " DESC, {}(lat-?)*(lat-?)+(lon-?)*(lon-?)*? LIMIT ?"
    at = whole, la, la, lo, lo, k, 2 * limit
    lines, stops, places, streets = [], [], [], []

    typed = lower(text.strip())
    special = typed != n  # typed with Turkish letters: then "Sok." is no match for "şok"

    def far(name, a, o):
        d = geo.dist(la, lo, a, o)
        # an exact name counts only within reach: a stop called the same in another city is not what is meant
        return f" {n} " not in f" {norm(name)} " or special and typed not in lower(name) or d > 60_000, d

    for s in stores:
        if "line" in kinds:
            lines += [Hit("line", s, i, name, mode_name(m) + (f" · {s.city.label}" if len(stores) > 1 else ""), 0, 0, c, ref) for i, ref, name, m, c in s.q(
                f"SELECT id,ref,name,mode,color FROM line WHERE {where} ORDER BY (norm=? OR norm LIKE ?) DESC, (norm LIKE ?) DESC, length(ref), ref LIMIT ?",
                *like, n, n + " %", n + "%", limit)]
        if "stop" in kinds:
            seen = set()
            for i, code, name, a, o, m in s.q(f"{_STOP} WHERE name!='{HAIL}' AND {where}{order.format('')}", *like, *at):
                if (key := (name, int(a * 200), int(o * 200))) not in seen:  # the stop across the street
                    seen.add(key)
                    sub = tr(f"{mode_name(m)} stop", "İskele" if m == Mode.FERRY else f"{mode_name(m)} durağı") + (f" · {code}" if code and m == Mode.BUS else "")
                    stops.append((*far(name, a, o), Hit("stop", s, i, name, sub, a, o, mode_color(m))))
        if "place" in kinds:
            only = f" AND cat IN ({','.join(map(str, cats))})" if cats is not None else ""
            for r in s.q(f"{_PLACE} WHERE {where}{only}{order.format(f'(cat={osm.SETTLEMENT} AND rank<=3) DESC, ')}", *like, *at):
                p = Place(s, *r)
                # a town goes first however far it is, a hamlet only when it is what was typed
                town = p.rank - 10 if p.cat == osm.SETTLEMENT and (p.rank <= 3 or f" {n} " in f" {norm(p.name)} ") else 0
                h = Hit("place", s, p.id, p.title, p.label, p.lat, p.lon, osm.CAT_COLORS[p.cat])
                h.rank = 0 if p.cat == osm.SETTLEMENT else 4 if p.id >= MORE_ID else 1
                places.append((town, *far(p.name, p.lat, p.lon), h))
        if "street" in kinds:
            seen = set()
            for name, a, o in s.q(f"SELECT name,lat,lon FROM street WHERE {where}{order.format('')}", *like, *at):
                if name not in seen:
                    seen.add(name)
                    streets.append((*far(name, a, o), Hit("street", s, 0, name, tr("Street", "Sokak"), a, o, 0x9E9E9E)))
    lines.sort(key=lambda h: (not geo.inside(h.store.area, la, lo), norm(h.badge) != n, not norm(h.badge).startswith(n), not norm(h.sub).startswith(n), far(h.title, la, lo)[0]))  # "metrobüs": its own lines before the buses to it
    groups = [(bool(lines) and norm(lines[0].badge) != n and far(lines[0].title, la, lo)[0], lines[:limit])]
    for l in (stops, places, streets):
        l.sort(key=lambda x: x[:-1])
        seen, got = set(), []
        for *_, d, h in l:
            h.dist = d
            # overlapping cities share their edges: the same place once
            if (key := (h.title, round(h.lat, 4), round(h.lon, 4))) not in seen:
                seen.add(key)
                got.append(h)
        inexact, d = min((x[-3:-1] for x in l), default=(False, 0))
        groups.append((inexact + (d > 2_000) + (d > 10_000) + (d > 60_000), got[:limit]))
    groups.sort(key=lambda g: g[0])  # kinds with an exact match close by first
    return [h for _, g in groups for h in g]


def best(hits, text):
    """The hit that is most likely meant: a line called exactly this ("500T"), else what has exactly this name (the town Kadıköy before
    the lines that go there and the shops called so), else what begins with it, else the first with a place on the map."""
    n = norm(text)
    if h := next((h for h in hits if h.kind == "line" and norm(h.badge or "") == n), None):
        return h
    there = [h for h in hits if h.kind != "line"]
    for fits in (lambda t: t == n, lambda t: t.startswith(n + " "), lambda t: t.startswith(n)):
        if l := [h for h in there if fits(norm(h.title))]:
            return min(l, key=lambda h: (h.dist > 100_000, h.rank))  # the same name in another city only when there is none here
    return there[0] if there else hits[0] if hits else None


def pack(stores, terms, near, cats=None, limit=1500):
    """Places whose name or brand has any of these words as a whole ("şok" must not match "sokak"), the nearest first."""
    terms, (la, lo), out = [n for t in terms if (n := norm(t))], near, []
    if not terms:
        return out
    k = cos(radians(la)) ** 2
    only = f" AND cat IN ({','.join(map(str, cats))})" if cats is not None else ""
    for s in stores:
        for r in s.q(f"{_PLACE} WHERE ({' OR '.join(["' '||norm||' ' LIKE ?"] * len(terms))}){only} ORDER BY (lat-?)*(lat-?)+(lon-?)*(lon-?)*? LIMIT ?", *(f"% {t} %" for t in terms), la, la, lo, lo, k, limit):
            p = Place(s, *r)
            h = Hit("place", s, p.id, p.title, p.label, p.lat, p.lon, osm.CAT_COLORS[p.cat])
            h.dist = geo.dist(la, lo, p.lat, p.lon)
            out.append(h)
    return sorted(out, key=lambda h: h.dist)[:limit]


def open_all():
    """Every downloaded city that can be read."""
    out = []
    for c in cities.ALL:
        if c.file.exists():
            try:
                out.append(Store(c))
            except (sqlite3.Error, ValueError):
                pass
    return out


class Times:
    """Timetable arithmetic. Seconds count from midnight of the service day and may pass 86 400."""

    @staticmethod
    def next(trips, dists, idx, now, day, count=3):
        """The next departures at stop [idx], from [now] (seconds today; [day] 0 = Monday). Yesterday's trips past midnight count too."""
        f = dists[idx] / (dists[-1] or 1) if dists else 0
        today, yesterday, out = 1 << day, 1 << (day - 1) % 7, set()
        for days, start, dur in trips:
            at = start + int(dur * f)
            if days & today and at >= now - 30:
                out.add(at)
            if days & yesterday and at - 86_400 >= now - 30:
                out.add(at - 86_400)
        return sorted(out)[:count]

    @staticmethod
    def around(trips, dists, idx, t, day, count=3, before=False):
        """[(departure, ride from the first to the last stop)] at stop [idx] from [t] on, or the last ones up to it, the nearest first.
        [t] counts from midnight of [day] and may lie on the days next to it; so may the departures."""
        f = dists[idx] / (dists[-1] or 1) if dists else 0
        out = {}
        for d in (-1, 0, 1):
            bit, plus = 1 << (day + d) % 7, d * 86_400
            for days, start, dur in trips:
                at = start + int(dur * f) + plus
                if days & bit and (at <= t if before else at >= t):
                    out[at] = dur
        return sorted(out.items(), reverse=before)[:count]

    @staticmethod
    def all(trips, dists, idx, mask):
        f = dists[idx] / (dists[-1] or 1) if dists else 0
        return sorted({start + int(dur * f) for days, start, dur in trips if days & mask})

    @staticmethod
    def clock(sec):
        s = sec % 86_400
        return f"{s // 3600:02d}:{s // 60 % 60:02d}"

    @staticmethod
    def mins(sec, now):
        m = int(sec - now) // 60
        return tr("now", "şimdi") if m <= 0 else tr(f"{m} min", f"{m} dk") if m < 60 else Times.clock(sec)
