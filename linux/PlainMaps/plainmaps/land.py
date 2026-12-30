""""Likely private" land for offline areas. There is no public ownership map of Turkey, so it is worked out from OpenStreetMap
(fields, houses, fences, military zones, private roads) and ESA WorldCover (10 m satellite land cover: cropland and built-up
areas), and drawn into tiles that are stored in the offline area. Port of Land.kt, WorldCover.kt and LandRender.kt."""
from array import array
import io
import json
from math import ceil, floor
import struct
import urllib.parse
import zlib

import cairo
from PIL import Image

from . import geo, net
from .osm import join

MIRRORS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter")
_FIELDS = "farmland orchard vineyard greenhouse_horticulture plant_nursery animal_keeping".split()
_HOMES = "residential farmyard allotments industrial commercial retail construction garages".split()
FIELD, HOME, MILITARY = range(3)
COLORS = {FIELD: (0xFF, 0xB3, 0x00, 0x55), HOME: (0xF4, 0x51, 0x1E, 0x77), MILITARY: (0xB7, 0x1C, 0x1C, 0x99)}
FENCE = (0xC6 / 255, 0x28 / 255, 0x28 / 255, 0xE6 / 255)
CROPLAND, BUILT_UP = 40, 50


def query(b):
    bb, lu = f"({b[1]},{b[0]},{b[3]},{b[2]})", "|".join(_FIELDS + _HOMES + ["military"])
    mp = '["type"="multipolygon"]'
    return (f'[out:json][timeout:180][maxsize:268435456];(way["landuse"~"^({lu})$"]{bb};relation["landuse"~"^({lu})$"]{mp}{bb};'
            f'way["military"]{bb};relation["military"]{mp}{bb};way["leisure"="garden"]{bb};way["building"]{bb};'
            f'way["access"~"^(private|no)$"]{bb};relation["access"~"^(private|no)$"]{mp}{bb};way["barrier"~"^(fence|wall|hedge)$"]{bb};);out geom qt;')


def area_kind(t):
    lu = t.get("landuse")
    if lu == "military" or "military" in t:
        return MILITARY
    if lu in _HOMES:
        return HOME
    if lu in _FIELDS:
        return FIELD
    if t.get("building", "no") != "no" or t.get("leisure") == "garden":
        return HOME
    if t.get("access") in ("private", "no") and "highway" not in t and "barrier" not in t:
        return HOME
    return None


class Shape:
    """[kind]: an area's, or None for a line ([dashed]: a private road, else a fence). [rings]: lists of (x, y), normalised."""

    def __init__(self, kind, rings, building=False, dashed=False):
        self.kind, self.rings, self.building, self.dashed = kind, rings, building, dashed
        xs, ys = [p[0] for r in rings for p in r], [p[1] for r in rings for p in r]
        self.box = min(xs), min(ys), max(xs), max(ys)


def parse(data):
    """The shapes of an Overpass answer: fields first, military on top, then lines."""
    d = json.loads(data)
    if "elements" not in d or "error" in str(d.get("remark", "")).lower() or "timed out" in str(d.get("remark", "")):
        raise OSError(str(d.get("remark", "no data"))[:200])

    def geom(g):
        return array("d", (c for p in g or () if p for c in (geo.mx(p["lon"]), geo.my(p["lat"]))))

    def pairs(a):
        return list(zip(a[::2], a[1::2]))

    areas, lines = [], []
    for e in d["elements"]:
        t = e.get("tags") or {}
        if e["type"] == "way":
            g = geom(e.get("geometry"))
            if len(g) < 4:
                continue
            way = "highway" in t and t.get("access") in ("private", "no")
            if t.get("barrier") in ("fence", "wall", "hedge") or way:
                lines.append(Shape(None, [pairs(g)], dashed=way))
            elif (k := area_kind(t)) is not None and len(g) >= 8 and g[:2] == g[-2:]:
                areas.append(Shape(k, [pairs(g)], building=k == HOME and "building" in t))
        elif e["type"] == "relation" and (k := area_kind(t)) is not None:
            rings, chains = join([geom(m.get("geometry")) for m in e.get("members", ()) if m.get("type") == "way"], False)
            if rings := [pairs(r) for r in rings + chains if len(r) >= 6]:
                areas.append(Shape(k, rings))
    areas.sort(key=lambda s: s.kind)
    return areas + lines


def fetch(box):
    err = None
    for m in MIRRORS:
        try:
            return parse(net.request(m + "?data=" + urllib.parse.quote(query(box)), timeout=200))
        except (OSError, ValueError, KeyError) as e:
            err = e
    raise OSError(f"OpenStreetMap: {err}")


# ---------------------------------------------------------------- satellite land cover
class Cover:
    """Land-cover classes, a byte per cell on a longitude/latitude grid."""

    def __init__(self, x0, y0, w, h, step):
        self.x0, self.y0, self.w, self.h, self.step, self.cls = x0, y0, w, h, step, bytearray(w * h)


def _range(url, frm, n):
    b = net.request(url, headers={"Range": f"bytes={frm}-{frm + n - 1}"})
    return b[frm:frm + n] if len(b) > n else b  # a server that ignores Range sends the whole file


def _images(url, head):
    """The images (full size, then the overviews) of a tiled TIFF: width, tile size, offsets, lengths, predictor."""
    e = "<" if head[:2] == b"II" else ">"
    if head[:2] not in (b"II", b"MM") or struct.unpack_from(e + "H", head, 2)[0] != 42:
        raise OSError("not a TIFF")

    def data(off, n):
        return head[off:off + n] if off + n <= len(head) else _range(url, off, n)

    off, out = struct.unpack_from(e + "I", head, 4)[0], []
    while off and len(out) < 12:
        n = struct.unpack(e + "H", data(off, 2))[0]
        ifd, tags = data(off + 2, n * 12 + 4), {}
        for k in range(n):
            tag, typ, cnt = struct.unpack_from(e + "HHI", ifd, 12 * k)
            if typ not in (3, 4) or tag not in (256, 257, 259, 317, 322, 323, 324, 325):
                continue
            f, size = ("H", 2) if typ == 3 else ("I", 4)
            raw, at = (ifd, 12 * k + 8) if size * cnt <= 4 else (data(struct.unpack_from(e + "I", ifd, 12 * k + 8)[0], size * cnt), 0)
            tags[tag] = struct.unpack_from(f"{e}{cnt}{f}", raw, at)
        if 322 in tags:
            if tags[259][0] not in (8, 32946):
                raise OSError("unknown compression")
            out.append((tags[256][0], tags[322][0], tags[323][0], tags[324], tags[325], tags.get(317, (1,))[0]))
        off = struct.unpack_from(e + "I", ifd, n * 12)[0]
    return out


def cover(b, most=3000):
    """The land cover of a box; only the blocks it needs are fetched from the 3° × 3° files."""
    step, level = 1 / 12000, 0
    while level < 5 and max(b[2] - b[0], b[3] - b[1]) / (step * (1 << level)) > most:
        level += 1
    step *= 1 << level
    x0, y0 = floor((b[0] + 180) / step), floor((90 - b[3]) / step)
    g = Cover(x0, y0, max(1, ceil((b[2] + 180) / step) - x0), max(1, ceil((90 - b[1]) / step) - y0), step)
    per = 36000 >> level
    for la in range(floor(b[1] / 3) * 3, floor(b[3] / 3) * 3 + 1, 3):
        for lo in range(floor(b[0] / 3) * 3, floor(b[2] / 3) * 3 + 1, 3):
            fx, fy = round((lo + 180) / step), round((90 - la - 3) / step)  # the file's corner in cells
            ax, bx, ay, by = max(x0, fx) - fx, min(x0 + g.w, fx + per) - fx, max(y0, fy) - fy, min(y0 + g.h, fy + per) - fy
            if ax >= bx or ay >= by:
                continue
            name = f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"
            url = f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{name}_Map.tif"
            try:
                head = _range(url, 0, 65536)
            except net.HttpError as e:
                if e.code in (403, 404):  # no file: open sea
                    continue
                raise
            width, tw, th, offs, lens, pred = _images(url, head)[level]
            across = (width + tw - 1) // tw
            for ty in range(ay // th, (by - 1) // th + 1):
                for tx in range(ax // tw, (bx - 1) // tw + 1):
                    i = ty * across + tx
                    if i >= len(offs) or not lens[i]:
                        continue
                    d = zlib.decompress(_range(url, offs[i], lens[i])).ljust(tw * th, b"\0")
                    if pred == 2:
                        d = bytearray(d)
                        for r in range(th):
                            s = 0
                            for c in range(r * tw, (r + 1) * tw):
                                s = d[c] = (d[c] + s) & 255
                    cx0, cx1 = max(tx * tw, ax), min((tx + 1) * tw, bx)
                    for y in range(max(ty * th, ay), min((ty + 1) * th, by)):
                        at = (y + fy - y0) * g.w + cx0 + fx - x0
                        src = (y - ty * th) * tw + cx0 - tx * tw
                        g.cls[at:at + cx1 - cx0] = d[src:src + cx1 - cx0]
    return g


# ---------------------------------------------------------------- tiles


def render(z, x, y, shapes, cov, size=256):
    """Tile z/x/y as PNG bytes, empty when nothing private is in it."""
    n = 1 << z
    k, ox, oy = size * n, x * size, y * size
    any_, base = False, None
    if cov:
        gx = [floor((geo.lon((ox + i + 0.5) / k) + 180) / cov.step) - cov.x0 for i in range(size)]
        out = bytearray()
        for r in range(size):
            gy = floor((90 - geo.lat((oy + r + 0.5) / k)) / cov.step) - cov.y0
            if 0 <= gy < cov.h:
                row = cov.cls[gy * cov.w:(gy + 1) * cov.w]
                out += bytes(row[c] if 0 <= c < cov.w else 0 for c in gx)
            else:
                out += bytes(size)
        any_ = CROPLAND in out or BUILT_UP in out
        if any_:
            base = out
    # drawn premultiplied as cairo wants it
    sf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    if base:
        px = {c: struct.pack("=I", a << 24 | r * a // 255 << 16 | g * a // 255 << 8 | b * a // 255) for c, (r, g, b, a) in ((CROPLAND, COLORS[FIELD]), (BUILT_UP, COLORS[HOME]))}
        none = bytes(4)
        sf.get_data()[:] = b"".join(px.get(c, none) for c in base)
        sf.mark_dirty()
    cr = cairo.Context(sf)
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    mpp, m = geo.meters_per_unit(geo.lat((oy + size / 2) / k)) / k, 8 / k
    box = x / n - m, y / n - m, (x + 1) / n + m, (y + 1) / n + m
    lw = min(4.0, max(1.5, 1.6 / mpp))
    for s in shapes:
        b = s.box
        if b[2] < box[0] or b[0] > box[2] or b[3] < box[1] or b[1] > box[3]:
            continue
        any_ = True
        cr.new_path()
        for r in s.rings:
            cr.move_to(r[0][0] * k - ox, r[0][1] * k - oy)
            for p in r[1:]:
                cr.line_to(p[0] * k - ox, p[1] * k - oy)
            if s.kind is not None:
                cr.close_path()
        if s.kind is None:
            cr.set_operator(cairo.OPERATOR_OVER)
            cr.set_source_rgba(*FENCE)
            cr.set_line_width(lw)
            cr.set_dash([3 * lw, 2.5 * lw] if s.dashed else [])
            cr.stroke()
            continue
        cr.set_operator(cairo.OPERATOR_SOURCE)  # stronger classes replace weaker ones, they never add up
        cr.set_source_rgba(*(v / 255 for v in COLORS[s.kind]))
        cr.fill_preserve()
        if s.building and 24 / mpp >= 0.5:  # 12 m of yard around every building
            cr.set_line_width(24 / mpp)
            cr.stroke_preserve()
        if s.kind == MILITARY:
            cr.save()
            cr.clip()
            cr.set_operator(cairo.OPERATOR_OVER)
            cr.set_source_rgba(0.5, 0, 0, 0.8)
            cr.set_line_width(1.6)
            for d in range(-size, size, 9):
                cr.move_to(d, size)
                cr.line_to(d + size, 0)
            cr.stroke()
            cr.restore()
    if not any_:
        return b""
    sf.flush()
    out = io.BytesIO()
    # cairo's own PNG writer undoes the premultiplication
    sf.write_to_png(out)
    with Image.open(io.BytesIO(out.getvalue())) as im:
        small = io.BytesIO()
        im.quantize(64, Image.Quantize.FASTOCTREE).save(small, "PNG", optimize=True)
        return min(small.getvalue(), out.getvalue(), key=len)
