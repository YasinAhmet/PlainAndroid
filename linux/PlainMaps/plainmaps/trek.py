"""Trekking: elevation from terrain tiles, planned trails (GPX, KML, KMZ), hiking routes from BRouter, place search, daylight."""
from array import array
from collections import OrderedDict
from datetime import datetime, timezone
import io
import json
from math import acos, asin, cos, degrees, floor, isfinite, pi, radians, sin
import re
import threading
import time
import urllib.parse
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image

from . import geo, net
from .lang import tr
from .store import PLANS, read, write
from .tiles import DEM, DEM_Z


class Dem:
    """Metres above the sea, from Terrarium tiles (about 30 m a pixel)."""

    def __init__(self, tiles):
        self.tiles, self.mem, self.lock = tiles, OrderedDict(), threading.Lock()

    def _tile(self, x, y, online):
        k = x, y
        with self.lock:
            if k in self.mem:
                self.mem.move_to_end(k)
                return self.mem[k]
        d = self.tiles.read(DEM, DEM_Z, x, y, online)
        if not d:
            return None
        with Image.open(io.BytesIO(d)) as im:
            t = im.convert("RGB").tobytes() if im.size == (256, 256) else None
        with self.lock:
            self.mem[k] = t
            while len(self.mem) > 48:
                self.mem.popitem(last=False)
        return t

    def at(self, lat, lon, online=True):
        """The elevation of a place, or None without data. Not on the main thread unless [online] is off."""
        n = 1 << DEM_Z
        fx, fy = geo.mx(lon) * n, geo.my(lat) * n
        tx, ty = floor(fx), floor(fy)
        t = self._tile(tx, ty, online)
        if not t:
            return None
        px, py = min(255.0, max(0.0, (fx - tx) * 256 - 0.5)), min(255.0, max(0.0, (fy - ty) * 256 - 0.5))
        x0, y0 = min(254, floor(px)), min(254, floor(py))
        ax, ay = px - x0, py - y0

        def e(x, y):
            i = 3 * (y * 256 + x)
            return t[i] * 256 + t[i + 1] + t[i + 2] / 256 - 32768
        return (e(x0, y0) * (1 - ax) + e(x0 + 1, y0) * ax) * (1 - ay) + (e(x0, y0 + 1) * (1 - ax) + e(x0 + 1, y0 + 1) * ax) * ay


# ---------------------------------------------------------------- trails: lists of segments of (lat, lon, elevation or None)
class Trail:
    """A planned trail. [points]: the places clicked while drawing (empty for imported files); [legs]: the way between them."""

    def __init__(self, id, name, segs, points=None, legs=None, color=0xE8A447, shown=True):
        self.id, self.name, self.segs, self.points, self.legs, self.color, self.shown = id, name, segs, points or [], legs or [], color, shown

    @classmethod
    def new(cls, name, segs=()):
        return cls(f"plan_{int(time.time() * 1000)}", name, list(segs))

    def relink(self):
        """The drawn legs as one segment."""
        out = []
        for l in self.legs:
            out += l[1:] if out else l
        self.segs = [out] if len(out) > 1 else []

    def save(self):
        write(PLANS / f"{self.id}.json", {"name": self.name, "color": self.color, "shown": self.shown, "points": self.points,
                                          "legs": self.legs, "segs": [] if self.legs else self.segs})

    def delete(self):
        (PLANS / f"{self.id}.json").unlink(missing_ok=True)

    def parts(self):
        return [array("d", (c for p in s for c in (p[1], p[0]))) for s in self.segs]

    def box(self):
        return geo.bbox(p for s in self.segs for p in s) or geo.bbox(self.points)


def load_trails():
    out = []
    for f in sorted(PLANS.glob("*.json")) if PLANS.exists() else ():
        d = read(f, {})
        try:
            t = Trail(f.stem, str(d["name"]), [[tuple(p) for p in s] for s in d["segs"]], [tuple(p) for p in d["points"]], [[tuple(p) for p in l] for l in d["legs"]], int(d["color"]), bool(d["shown"]))
            if t.legs:
                t.relink()
            out.append(t)
        except (KeyError, TypeError, ValueError):
            pass
    return out


def stats(segs):
    """Length, climb, descent, lowest, highest, and Naismith's walking time in seconds (5 km/h plus an hour per 600 m of climb)."""
    length = up = down = 0.0
    lo, hi = None, None
    for s in segs:
        ref = None
        for i, p in enumerate(s):
            if i:
                length += geo.dist(s[i - 1][0], s[i - 1][1], p[0], p[1])
            e = p[2]
            if e is None:
                continue
            lo, hi = e if lo is None else min(lo, e), e if hi is None else max(hi, e)
            if ref is None:
                ref = e
            elif abs(e - ref) >= 5:  # smaller steps are noise
                up += max(0, e - ref)
                down += max(0, ref - e)
                ref = e
    return length, up, down, lo, hi, length / 5000 * 3600 + up / 600 * 3600


def profile(segs):
    """(metres along, elevation, lat, lon) for the diagram."""
    out, d = [], 0.0
    for s in segs:
        for i, p in enumerate(s):
            if i:
                d += geo.dist(s[i - 1][0], s[i - 1][1], p[0], p[1])
            if p[2] is not None:
                out.append((d, p[2], p[0], p[1]))
    return out


def _dense(a, b, step=60.0):
    """A straight leg with a point every [step] metres, so that its profile shows what lies between."""
    n = min(2000, max(1, round(geo.dist(a[0], a[1], b[0], b[1]) / step)))
    return [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]


def with_elevation(dem, points, force=False):
    """Fills in missing elevations from the terrain tiles."""
    return [(p[0], p[1], p[2] if len(p) > 2 and p[2] is not None and not force else (lambda e: None if e is None else round(e, 1))(dem.at(p[0], p[1]))) for p in points]


_route = threading.Lock()


def leg(dem, a, b, snap):
    """(the way from a to b, whether it follows paths): BRouter's hiking route, or a straight line."""
    if snap:
        q = f"https://brouter.de/brouter?lonlats={a[1]:.6f},{a[0]:.6f}%7C{b[1]:.6f},{b[0]:.6f}&profile=hiking-mountain&alternativeidx=0&format=geojson"
        for k in range(3):
            try:
                with _route:  # one question at a time; a busy server gives up on some, and answers them when asked again
                    c = json.loads(net.get(q, 25))["features"][0]["geometry"]["coordinates"]
                if len(c) > 1:
                    return with_elevation(dem, [(p[1], p[0], p[2] if len(p) > 2 else None) for p in c]), True
                break
            except net.HttpError:
                time.sleep(1 + k)
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                break
    return with_elevation(dem, _dense(a, b)), False


# ---------------------------------------------------------------- files
def _num(s):
    """A number, also with a decimal comma as some tools write it."""
    try:
        v = float((s or "").strip().replace(",", "."))
        return v if isfinite(v) else None
    except ValueError:
        return None


def parse(data):
    """(name, segments) of a GPX, KML or KMZ file."""
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                n = next((i for i in z.infolist() if i.filename.lower().endswith(".kml")), None)
                if not n or n.file_size > 200 << 20:
                    raise OSError(tr("No KML file inside this KMZ", "Bu KMZ içinde KML dosyası yok"))
                data = z.read(n)
        except zipfile.BadZipFile:
            raise OSError(tr("This file is damaged", "Bu dosya bozuk")) from None
    if re.search(rb"<!(DOCTYPE|ENTITY)", data[:4096]):  # no trail needs one, and entities can blow up a parser
        raise OSError(tr("This file can't be read", "Bu dosya okunamıyor"))
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise OSError(tr("This file is not a GPX or KML file", "Bu dosya GPX ya da KML değil")) from None

    def tag(e):
        return e.tag.rpartition("}")[2].rpartition(":")[2] if isinstance(e.tag, str) else ""

    def points(e, kind):
        out = []
        for p in e:
            if tag(p) == kind:
                la, lo = _num(p.get("lat")), _num(p.get("lon"))
                if la is not None and lo is not None and abs(la) <= 85 and abs(lo) <= 180:
                    out.append((la, lo, next((_num(c.text) for c in p if tag(c) == "ele"), None)))
        return out

    def tuples(text, sep):
        out = []
        for t in text:
            v = [_num(x) for x in t.split(sep)]
            if len(v) > 1 and None not in v[:2] and abs(v[1]) <= 85 and abs(v[0]) <= 180:
                out.append((v[1], v[0], v[2] if len(v) > 2 else None))
        return out

    tracks, routes, name = [], [], None
    for e in root.iter():
        k = tag(e)
        if k == "trkseg":
            tracks.append(points(e, "trkpt"))
        elif k == "rte":
            routes.append(points(e, "rtept"))
        elif k == "LineString":
            tracks += [tuples((c.text or "").split(), ",") for c in e if tag(c) == "coordinates"]
        elif k == "Track":
            tracks.append(tuples([c.text or "" for c in e if tag(c) == "coord"], None))
        if name is None and k in ("metadata", "trk", "rte", "Document", "Folder", "Placemark"):
            name = next((c.text.strip() for c in e if tag(c) == "name" and c.text and c.text.strip()), None)
    segs = [s for s in tracks if len(s) > 1] or [s for s in routes if len(s) > 1]
    if not segs:
        raise OSError(tr("No track or route found in this file", "Bu dosyada iz ya da rota bulunamadı"))
    # a KML height of 0 throughout means "on the ground", not the sea
    return name, [[(p[0], p[1], None) for p in s] if all(p[2] in (None, 0) for p in s) else s for s in segs]


def gpx(t):
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="Plain Maps" xmlns="http://www.topografix.com/GPX/1/1">\n',
           f"<metadata><name>{escape(t.name)}</name></metadata>\n<trk><name>{escape(t.name)}</name>\n"]
    for s in t.segs:
        out.append("<trkseg>\n")
        out += [f'<trkpt lat="{p[0]:.7f}" lon="{p[1]:.7f}">' + (f"<ele>{p[2]:.1f}</ele>" if p[2] is not None else "") + "</trkpt>\n" for p in s]
        out.append("</trkseg>\n")
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f]", "", "".join(out)) + "</trk>\n</gpx>\n"


# ---------------------------------------------------------------- places on the net
_asked = [0.0]
_ask = threading.Lock()


def nominatim(text, box, language):
    """OpenStreetMap's place search: (name, details, lat, lon, box). At most one question a second, as its rules ask."""
    with _ask:
        time.sleep(max(0.0, _asked[0] + 1.1 - time.monotonic()))
        _asked[0] = time.monotonic()
        q = urllib.parse.urlencode({"format": "jsonv2", "limit": 10, "q": text, "accept-language": language, "viewbox": ",".join(f"{v:.3f}" for v in box)})
        r = json.loads(net.get("https://nominatim.openstreetmap.org/search?" + q))
    out = []
    for p in r if isinstance(r, list) else ():
        try:
            s, n, w, e = map(float, p["boundingbox"])
            first, _, rest = p["display_name"].partition(", ")
            out.append((p.get("name") or first, rest, float(p["lat"]), float(p["lon"]), (w, s, e, n)))
        except (KeyError, ValueError, TypeError):
            pass
    return out


def coordinates(text):
    """(lat, lon) when the text is a pair like "41.0123, 28.976", else None."""
    m = re.fullmatch(r"\s*(-?\d{1,2}(?:\.\d+)?)°?\s*[,; ]\s*(-?\d{1,3}(?:\.\d+)?)°?\s*", text)
    if m and "." in text and abs(float(m[1])) <= 85 and abs(float(m[2])) <= 180:
        return float(m[1]), float(m[2])
    return None


def sun(lat, lon, now=None):
    """(sunrise, sunset) as datetimes in local time, about a minute accurate; None when the sun doesn't rise or set that day."""
    jd = (now or time.time()) / 86_400 + 2440587.5
    j = round(jd - 2451545.0 + lon / 360) - lon / 360
    m = radians((357.5291 + 0.98560028 * j) % 360)
    c = 1.9148 * sin(m) + 0.02 * sin(2 * m) + 0.0003 * sin(3 * m)
    lam = radians((degrees(m) + c + 180 + 102.9372) % 360)
    noon = 2451545.0 + j + 0.0053 * sin(m) - 0.0069 * sin(2 * lam)
    dec = asin(sin(lam) * sin(radians(23.44)))
    w = (sin(radians(-0.833)) - sin(radians(lat)) * sin(dec)) / (cos(radians(lat)) * cos(dec))
    if not -1 <= w <= 1:
        return None
    half = acos(w) / (2 * pi)
    return tuple(datetime.fromtimestamp((x - 2440587.5) * 86_400, timezone.utc).astimezone() for x in (noon - half, noon + half))
