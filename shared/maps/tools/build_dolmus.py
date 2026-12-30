#!/usr/bin/env python3
"""Builds shared/maps/dolmus_<city>.db: dolmuş and minibus lines with the schema of a city's database (Store.kt, db.py). The apps attach
it to the downloaded city, so the lines are there without a sync. Ids: stops from 20 000 000, lines from 200 000, variants and shapes
from 2 000 000. Mode 7. Map cells hold the lines as kind 33 and the stops as coloured kind 40.

  build_dolmus.py FOLDER [--fetch]

FOLDER holds İBB's open data (mh.json, md.json minibus routes and stops, th.json, td.json shared taxis; data.ibb.gov.tr) and osm.json
(OpenStreetMap's share_taxi and minibus routes for the cities without open data). Nobody publishes dolmuş timetables.
The stops come without their lines: a stop belongs to a route when it lies on it, on the side it drives on."""
from array import array
from collections import defaultdict
from math import cos, hypot, radians
from pathlib import Path
import json
import re
import sqlite3
import sys
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "linux/PlainMaps"))
from plainmaps import cities, codec, db, native, osm, text  # noqa: E402

DOLMUS, KIND = 7, 33
BLUE, YELLOW = 0x5B8DEF, 0xF2C230  # İstanbul's minibuses are light blue, its shared taxis yellow
IBB = "https://data.ibb.gov.tr/dataset/"
URLS = {"mh": "8dad4995-0071-44de-9b14-57288ec1de97/resource/9083216b-7afd-4eae-a242-cf5b09f748f4/download/istanbul_minibus_guzergahlari.geojson",
        "md": "8b4391c0-e647-4635-aaf7-5baee24c6e81/resource/0d4fbb9f-cd5f-4005-aa57-6bb76db3fc58/download/istanbul_minibus_duraklari.geojson",
        "th": "fc5f925a-0ee8-4e1f-a4e7-17ab272eac83/resource/1a1fdf1e-60c9-46a4-b169-ca51adcd9d6c/download/istanbul_taksidolmus_guzergahlari.geojson",
        "td": "07603812-6e3e-489f-96a0-2da9c3da3193/resource/ac77adc1-11ed-4f3e-a05d-136c9185e510/download/istanbul_taksidolmus_duraklari.geojson"}
QUERY = ('[out:json][timeout:200];(rel["route"~"^(share_taxi|minibus)$"](37.8,26.2,39.4,28.5);'
         'rel["route"~"^(share_taxi|minibus)$"](36.0,29.2,37.6,32.7););out body geom;')
KY = 111_320.0


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for k, u in URLS.items():
        (folder / f"{k}.json").write_bytes(urllib.request.urlopen(urllib.request.Request(IBB + u, headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read())
    r = urllib.request.Request("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": QUERY}).encode(), {"User-Agent": "map-data-tool/1.0"})
    (folder / "osm.json").write_bytes(urllib.request.urlopen(r, timeout=240).read())


class Route:
    """A way in metres around its start, to find what lies along it."""

    def __init__(self, pts):
        self.pts = [p for i, p in enumerate(pts) if not i or p != pts[i - 1]]
        self.kx = KY * cos(radians(self.pts[0][1]))
        self.xy = [(x * self.kx, y * KY) for x, y in self.pts]
        self.at = [0.0]
        for a, b in zip(self.xy, self.xy[1:]):
            self.at.append(self.at[-1] + hypot(b[0] - a[0], b[1] - a[1]))

    def places(self, lon, lat):
        """(distance, metres along, right side?) of each pass by a point: a route may come by twice."""
        px, py, out = lon * self.kx, lat * KY, []
        for i, (a, b) in enumerate(zip(self.xy, self.xy[1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            l2 = dx * dx + dy * dy
            t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / l2)) if l2 else 0.0
            d = hypot(px - a[0] - dx * t, py - a[1] - dy * t)
            if d < 60:
                out.append((d, self.at[i] + t * l2 ** 0.5, dx * (py - a[1]) - dy * (px - a[0]) <= 0))
        return out


def along(route, near):
    """The stops of a route in order: [(metres along, stop)]. [near](x0, y0, x1, y1) gives the candidates (id, lon, lat)."""
    xs, ys = [p[0] for p in route.pts], [p[1] for p in route.pts]
    out = []
    for id, lon, lat in near(min(xs) - .001, min(ys) - .001, max(xs) + .001, max(ys) + .001):
        ps = [(d + (0 if right else 14), at) for d, at, right in route.places(lon, lat) if d <= (32 if right else 9)]
        if ps:
            out.append((min(ps)[1], id))
    out.sort()
    # two signs at one stop: one is enough
    return [s for i, s in enumerate(out) if not i or s[0] - out[i - 1][0] > 45]


def name(s):
    s = re.sub(r"\s+", " ", s.replace("?", "-")).strip(" -.;:")
    s = re.sub(r"^\d+\s*[.]?\s*g[uü]zerg[aâ]h\s*(ad[ıi])?\s*[:;(]?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*\(?\d+ ara[çc]\)?|\s*\(Ortak\)", "", s, flags=re.I).strip(" -()")
    s = re.sub(r"\s*[-–]\s*", " – ", s)
    return text.title(s) if s else ""


def ends(s):
    p = [x for x in s.split(" – ") if x]
    return (p[0], p[-1]) if len(p) > 1 else (s, s)


class Builder:
    def __init__(self, city):
        self.path = ROOT / f"shared/maps/dolmus_{city}.db"
        self.path.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.path)
        for s in db.SCHEMA:
            self.db.execute(s)
        self.pieces, self.lines, self.vars, self.stops, self.grid, self.used = native.Pieces(), {}, 0, {}, defaultdict(list), {}

    def stop(self, name, lon, lat):
        id = 20_000_000 + len(self.stops)
        self.stops[id] = name, lon, lat
        self.grid[int(lon * 200), int(lat * 200)].append((id, lon, lat))
        return id

    def near(self, x0, y0, x1, y1):
        for x in range(int(x0 * 200), int(x1 * 200) + 1):
            for y in range(int(y0 * 200), int(y1 * 200) + 1):
                yield from self.grid.get((x, y), ())

    def line(self, ref, title, color):
        if ref not in self.lines:
            id = 200_000 + len(self.lines)
            self.lines[ref] = id
            self.db.execute("INSERT INTO line VALUES(?,?,?,?,?,?)", (id, ref, title, text.norm(f"{ref} {title} dolmus minibus"), DOLMUS, color))
        return self.lines[ref]

    def route(self, line, dir, title, pts, color):
        r = Route(pts)
        got = along(r, self.near)
        total = r.at[-1]
        a, b = ends(title)
        # the ends are where the vehicles wait: a stop there even when İBB has none
        for at, p, n in ((0.0, r.pts[0], a), (total, r.pts[-1], b)):
            if not got or min(abs(at - g[0]) for g in got) > 120:
                got.append((at, self.stop(n, *p)))
        got.sort()
        # they stop when waved at: on long stretches without a stop there are places to get on and off
        more = []
        for (a0, _), (b0, _) in zip(got, got[1:]):
            n = int((b0 - a0) // 700)
            for k in range(1, n + 1):
                at = a0 + (b0 - a0) * k / (n + 1)
                i = max(1, next((i for i, d in enumerate(r.at) if d >= at), len(r.at) - 1))
                f = (at - r.at[i - 1]) / ((r.at[i] - r.at[i - 1]) or 1)
                p = [r.pts[i - 1][c] + (r.pts[i][c] - r.pts[i - 1][c]) * f for c in (0, 1)]
                more.append((at, self.stop("Yol üstü", *p)))
        got = sorted(got + more)
        ids, dists = [g[1] for g in got], [round(g[0]) for g in got]
        id = 2_000_000 + self.vars
        self.vars += 1
        flat = native.simplify(array("d", (c for p in r.pts for c in p)), 0.00003)
        self.db.execute("INSERT INTO variant VALUES(?,?,?,?,?,?,?,?,0)", (id, line, dir, title, "", id, codec.ints(ids), codec.ints(dists)))
        self.db.execute("INSERT INTO shape VALUES(?,?)", (id, codec.shape([flat])))
        self.db.executemany("INSERT INTO stop_variant VALUES(?,?,?)", [(s, id, i) for i, s in enumerate(ids)])
        for s in ids:
            self.used.setdefault(s, color)
        self.pieces.line(KIND, flat, 0, color=color)

    def close(self, meta):
        for id, color in self.used.items():
            n, lon, lat = self.stops[id]
            self.db.execute("INSERT INTO stop VALUES(?,?,?,?,?,?,?)", (id, "", n, text.norm(n + " dolmus"), lat, lon, DOLMUS))
            if n != "Yol üstü":
                self.pieces.point(osm.STOP, lon, lat, 2, name=n, color=color, ref=id)
        self.db.executemany("INSERT INTO cell VALUES(?,?,?,?)", self.pieces.cells())
        self.db.executemany("INSERT INTO meta VALUES(?,?)", {"version": "1", **meta}.items())
        for s in db.INDEXES:
            self.db.execute(s)
        self.db.commit()
        self.db.execute("VACUUM")
        print(self.path.name, len(self.lines), "lines", self.vars, "routes", len(self.used), "stops", self.path.stat().st_size // 1024, "KB")


def joined(parts):
    """A MultiLineString as one line: the pieces follow each other."""
    out = []
    for p in parts:
        out += [tuple(c[:2]) for c in p]
    return out


def istanbul(folder):
    b = Builder("istanbul")
    read = lambda n: json.loads((folder / f"{n}.json").read_text())["features"]  # noqa: E731
    for f in read("md") + read("td"):
        n = re.sub(r"\(\s*\d+\s*ara[çc]\s*\)", "", f["properties"].get("DURAK_ADI") or "", flags=re.I)
        n = text.title(re.sub(r"\s+", " ", n).strip())
        b.stop("Dolmuş durağı" if n in ("", "Depolama") else n, *f["geometry"]["coordinates"][:2])
    for src, no, color in (("th", "HAT_NO", YELLOW), ("mh", "HATNO", BLUE)):
        groups = defaultdict(list)
        for f in read(src):
            p, g = f["properties"], f["geometry"]
            if "Depolama" in (p["GUZERGAH"] or "") or not g:
                continue
            pts = [tuple(c[:2]) for c in g["coordinates"]] if g["type"] == "LineString" else joined(g["coordinates"])
            if len(pts) > 1:
                groups[p[no].strip()].append((p["HAT_ADI"], p["GUZERGAH"] or "", pts))
        for ref, l in sorted(groups.items()):
            titles = [name(t) for t, _, _ in l]
            line = b.line(ref, max(titles, key=lambda t: (titles.count(t), -len(t))), color)
            seen = {}
            for (_, way, pts), title in zip(l, titles):
                t = "" if re.fullmatch(r"\s*(Mevcut|Alternatif)\s*(Güzergâh|Güzergah)?\s*\d*\s*|\d+\.\s*güzergah", way, re.I) else name(way)
                t = t if " – " in t else title
                head, other = heading(t, pts, b), seen.get(way)
                # the way back, when both would get the same name
                back = bool(other) and gap(pts[0], other[1][-1]) + gap(pts[-1], other[1][0]) < gap(pts[0], other[1][0]) + gap(pts[-1], other[1][-1])
                if back and head == other[0]:
                    head = " – ".join(reversed(head.split(" – ")))
                if not other:
                    seen[way] = head, pts
                b.route(line, int(back), head, pts, color)
    b.close({"source": "İBB Açık Veri Portalı (data.ibb.gov.tr)"})


def gap(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


def heading(title, pts, b):
    """The route's name turned the way it drives: the end whose name is found at the last stops comes last."""
    a, z = ends(title)
    if a == z:
        return title

    def score(n, p):
        want = {w for w in text.norm(n).split() if len(w) > 3}
        return max((len(want & set(text.norm(b.stops[i][0]).split())) for i, *_ in b.near(p[0] - .006, p[1] - .005, p[0] + .006, p[1] + .005)), default=0)
    keep = score(a, pts[0]) + score(z, pts[-1])
    turn = score(z, pts[0]) + score(a, pts[-1])
    return " – ".join(reversed(title.split(" – "))) if turn > keep else title


def others(folder):
    els = json.loads((folder / "osm.json").read_text())["elements"]
    for id in ("izmir", "antalya"):
        w, s, e, n = cities.BY_ID[id].search
        b = Builder(id)
        for r in els:
            bb = r["bounds"]
            if not (w <= (bb["minlon"] + bb["maxlon"]) / 2 <= e and s <= (bb["minlat"] + bb["maxlat"]) / 2 <= n):
                continue
            t = r["tags"]
            title = " – ".join(x.strip() for x in re.sub(r"^Dolmuş\s*(№\s*\d+\s*:)?\s*", "", t.get("name", "Dolmuş")).split("-"))
            ways = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in r["members"] if m["type"] == "way" and m.get("geometry") and "platform" not in m["role"]]
            pts = chain(ways)
            if len(pts) < 2:
                continue
            for m in r["members"]:
                if m["type"] == "node":
                    b.stop("Dolmuş durağı", m["lon"], m["lat"])
            ref = t.get("ref") or "Dolmuş"
            color = BLUE
            pair = " – ".join(sorted(title.split(" – ")))
            line = b.line(f"D{ref}" if ref.isdigit() else pair.split(" – ")[0][:8], pair, color)
            b.route(line, 0, title, pts, color)
        b.close({"source": "© OpenStreetMap contributors"})


def chain(ways):
    """The longest run of ways that meet end to end, in the relation's order."""
    best, cur = [], []
    for i, w in enumerate(ways):
        if not cur:
            nxt = ways[i + 1] if i + 1 < len(ways) else None
            cur = w[::-1] if nxt and w[0] in (nxt[0], nxt[-1]) and w[-1] not in (nxt[0], nxt[-1]) else list(w)
        elif w[0] == cur[-1]:
            cur += w[1:]
        elif w[-1] == cur[-1]:
            cur += w[::-1][1:]
        else:
            best, cur = max(best, cur, key=len), list(w)
    return max(best, cur, key=len)


folder = Path([a for a in sys.argv[1:] if a[0] != "-"][0])
if "--fetch" in sys.argv:
    fetch(folder)
istanbul(folder)
others(folder)
