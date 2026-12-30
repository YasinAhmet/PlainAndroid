"""Reads GTFS feeds (İETT with its quirks, ESHOT, Kocaeli) into memory. Port of Gtfs.kt."""
from array import array
from collections import Counter
import io
import json
import re
import time
import zipfile

from . import geo, native
from .lang import tr
from .text import coord, delimiter, rows, seconds, title

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SHAPE_TOL = 1.2e-5


class Pattern:
    """One stop sequence of one route (a "variant" in the app)."""

    def __init__(self, route, stops, dir_=0):
        self.route, self.stops, self.dir = route, stops, dir_
        self.heads, self.shapes = Counter(), Counter()  # votes of its trips
        self.trips = []  # (days: bit 0 = Monday … bit 6 = Sunday, start second, duration)
        self.dists = []

    def headsign(self):
        return self.heads.most_common(1)[0][0] if self.heads else ""

    def shape(self):
        return self.shapes.most_common(1)[0][0] if self.shapes else ""


class Transit:
    def __init__(self):
        self.stops = []  # (code, name, lat, lon)
        self.routes = []  # (ref, long name, code)
        self.patterns = []
        self.shapes = {}  # route code or shape_id → list of flat lon, lat arrays

    def measure(self):
        """Distance along each pattern, for estimating times at the stops in between."""
        for p in self.patterns:
            d = 0.0
            p.dists = [0]
            for a, b in zip(p.stops, p.stops[1:]):
                a, b = self.stops[a], self.stops[b]
                d += geo.dist(a[2], a[3], b[2], b[3])
                p.dists.append(int(d))


def line_ref(short, long, rid):
    """The line number shown and grouped by; GTFS lets a route have only a long name."""
    return short.strip() or long.strip()[:12].strip() or rid.strip() or "?"


def stale_services(days, ends, by_route, today):
    """Services that have ended while the same route has a current one on all of their days: else departures show twice.
    A route whose timetable has simply run out keeps it."""
    def ended(s):
        e = ends.get(s, "")
        return bool(re.fullmatch(r"(19|20)\d{6}", e)) and e < today

    out, needed = set(), set()
    for sids in by_route.values():
        now = 0
        for s in sids:
            if not ended(s):
                now |= days.get(s, 0)
        for s in sids:
            (out if now and ended(s) and not days.get(s, 0) & ~now else needed).add(s)
    return out - needed


def read(stops, routes, trips, calendar, stop_times, box, bus_only=False, today=None):
    t = Transit()
    days, ends = {}, {}
    for r in rows(calendar):
        s = r.get("service_id", "")
        days[s] = sum(1 << i for i, d in enumerate(DAYS) if r.get(d) == "1")
        ends[s] = r.get("end_date", "")
    index, stations = {}, set()
    for r in rows(stops, "stop_desc"):
        la, lo = coord(r.get("stop_lat", ""), box[1], box[3]), coord(r.get("stop_lon", ""), box[0], box[2])
        if la is None or lo is None:
            continue
        if r.get("location_type") in ("1", "2", "3"):
            stations.add(len(t.stops))
        index[r["stop_id"]] = len(t.stops)
        t.stops.append((r.get("stop_code", ""), title(r.get("stop_name", "")), la, lo))
    route_at = {}
    for r in rows(routes, "route_desc"):
        kind = r.get("route_type", "")
        if bus_only and kind.isdigit() and int(kind) not in (3, 11) and not 700 <= int(kind) < 800:
            continue  # rail and ferry lines come from OpenStreetMap
        route_at[r["route_id"]] = len(t.routes)
        long = title(r.get("route_long_name", ""))
        t.routes.append((line_ref(r.get("route_short_name", ""), long, r["route_id"]), long, r.get("route_code", "")))
    info, by_route = {}, {}
    for r in rows(trips, "trip_headsign"):
        ri, s = route_at.get(r.get("route_id")), r.get("service_id")
        if ri is None or s not in days:
            continue
        by_route.setdefault(ri, set()).add(s)
        info[r["trip_id"]] = ri, s, title(r.get("trip_headsign", "")), 1 if r.get("direction_id") == "1" else 0, r.get("shape_id", "")
    stale = stale_services(days, ends, by_route, today or time.strftime("%Y%m%d"))

    found = {}

    def trip(tid, calls):
        """A finished trip: calls are (sequence, stop or -1, time or -1)."""
        i = info.get(tid)
        if not i or i[1] in stale:
            return
        calls.sort(key=lambda c: c[0])
        st = tuple(c[1] for c in calls if c[1] >= 0)
        # a stop without a position is left out, but its time still counts: often only the first and last stop have one
        at = [c[2] for c in calls if c[2] >= 0]
        if len(st) < 2 or not at:
            return
        ri, s, head, d, shp = i
        p = found.get((ri, st))
        if not p:
            p = found[ri, st] = Pattern(ri, list(st), d)
            t.patterns.append(p)
        # without a headsign (or with the line's name in both directions): the last stop's name
        p.heads[head if head and head.lower() != t.routes[ri][1].lower() else t.stops[st[-1]][1]] += 1
        if shp:
            p.shapes[shp] += 1
        p.trips.append((days[s], at[0], max(0, at[-1] - at[0])))

    def times(f):
        h = f.readline().lstrip("\ufeff")
        d = delimiter(h)
        cols = [c.strip().strip('"').lower() for c in h.split(d)]
        try:
            ct, cs = cols.index("trip_id"), cols.index("stop_id")
        except ValueError:
            raise OSError(tr("stop_times has no trip_id or stop_id column", "stop_times dosyasında trip_id ya da stop_id sütunu yok")) from None
        cq, ca, cd = (cols.index(c) if c in cols else -1 for c in ("stop_sequence", "arrival_time", "departure_time"))
        cur, calls, n = None, [], max(ct, cs)
        for ln in f:
            c = ln.rstrip("\r\n").replace('"', "").split(d)
            if len(c) <= n:
                continue
            tid = c[ct].strip()
            if tid != cur:
                if cur is not None:
                    trip(cur, calls)
                cur, calls = tid, []
            q = c[cq].strip() if 0 <= cq < len(c) else ""
            at = seconds(c[cd]) if 0 <= cd < len(c) and c[cd] else None
            if at is None and 0 <= ca < len(c) and c[ca]:
                at = seconds(c[ca])
            calls.append((int(q) if q.isdigit() else calls[-1][0] + 1 if calls else -1, index.get(c[cs].strip(), -1), -1 if at is None else at))
        if cur is not None:
            trip(cur, calls)

    if str(stop_times).endswith(".zip"):
        with zipfile.ZipFile(stop_times) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            with z.open(next((n for n in names if "stop_times" in n.lower()), names[0])) as f:
                times(io.TextIOWrapper(f, "utf-8", "replace"))
    else:
        with open(stop_times, encoding="utf-8", errors="replace") as f:
            times(f)
    # stations and entrances no trip calls at are no stops
    used = {s for p in t.patterns for s in p.stops}
    drop = stations - used
    if drop:
        new, kept = {}, []
        for i, s in enumerate(t.stops):
            if i not in drop:
                new[i] = len(kept)
                kept.append(s)
        t.stops = kept
        for p in t.patterns:
            p.stops = [new[s] for s in p.stops]
    t.measure()
    return t


def read_shapes(path, wanted, into, box):
    """A GTFS shapes.txt; its rows may come in any order."""
    pts = {}
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        h = f.readline()
        d = delimiter(h)
        cols = [c.strip().strip('"').lower() for c in h.split(d)]
        if not {"shape_id", "shape_pt_lat", "shape_pt_lon"} <= set(cols):
            return
        ci, ca, co = (cols.index(c) for c in ("shape_id", "shape_pt_lat", "shape_pt_lon"))
        cq = cols.index("shape_pt_sequence") if "shape_pt_sequence" in cols else -1
        for n, ln in enumerate(f):
            c = ln.rstrip("\r\n").replace('"', "").split(d)
            try:
                sid, la, lo = c[ci].strip(), float(c[ca]), float(c[co])
                q = float(c[cq]) if cq >= 0 else n
            except (ValueError, IndexError):
                continue
            if sid in wanted and geo.inside(box, la, lo):  # a stray 0,0 would draw a line across the world
                pts.setdefault(sid, []).append((q, lo, la))
    for sid, l in pts.items():
        if len(l) > 1:
            l.sort(key=lambda p: p[0])
            into[sid] = [native.simplify(array("d", (v for p in l for v in p[1:])), SHAPE_TOL)]


def read_iett_shapes(path, wanted, into):
    """İETT's route shapes, a GeoJSON file of 257 MB: one feature at a time."""
    dec, start = json.JSONDecoder(), re.compile(r'\{\s*"type"\s*:\s*"Feature"\s*,')
    with open(path, encoding="utf-8", errors="replace") as f:
        buf, end = "", False
        while not end:
            more = f.read(4 << 20)
            end = not more
            buf += more
            at = 0
            while m := start.search(buf, at):
                try:
                    o, at = dec.raw_decode(buf, m.start())
                except ValueError:  # goes on in the next piece (or, at the end, is cut off)
                    at = m.start()
                    break
                p, g = o.get("properties") or {}, o.get("geometry") or {}
                code = str(p.get("GUZERGAH_KODU") or p.get("guzergah_kodu") or p.get("route_code") or "").strip()
                if code in wanted:
                    parts = g.get("coordinates") or []
                    line = array("d", (v for q in (parts if g.get("type") == "MultiLineString" else [parts]) for c in q for v in c[:2]))
                    if len(line) >= 4:
                        into[code] = [native.simplify(line, SHAPE_TOL)]
            buf = buf[at:] if at else buf[-64:] if not start.search(buf) else buf
