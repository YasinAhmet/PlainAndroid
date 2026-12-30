#!/usr/bin/env python3
"""Writes shared/maps/lakes.bin: how deep the guide's lakes are, for the map's fishing mode.

  build_lakes.py CACHE           CACHE keeps the terrain tiles; OSM answers (*.json, "out body geom") in it give finer outlines with islands

No open survey of these lakes' beds exists, so nearly all of this is an ESTIMATE, made the way GLOBathy does it (Khazaei et al. 2022, after
Hollister and Milstead 2010): the bed falls with the distance to the shore to the lake's known greatest depth, and as steeply as its mean depth
asks for. A reservoir is besides deepest at its dam. The dam is where the land just outside the shore lies lowest.
Two valleys were flooded only after the Shuttle measured them (February 2000), so their beds are measured: MEASURED. Estimated like the others
from their greatest and mean depth, they come out wrong by 21 % (Beydağ, 2 m) and 23 % (Dim, 12 m) of the mean depth on average.

Format (little endian): "PML1", u16 lakes, then per lake f32 west, f32 north, f32 degrees per cell across and down, u16 columns, u16 rows,
u8 measured, u32 offset, u32 length. The cells are packed like depth.bin's (build_depth.py): depth = v² / 20 metres, 0 is outside.
Terrain: Terrain Tiles on AWS (SRTM and others). Needs python3-numpy, python3-scipy and python3-pil."""
from concurrent.futures import ThreadPoolExecutor
from math import asinh, cos, floor, pi, radians, tan
from pathlib import Path
import io
import json
import struct
import sys
import urllib.request
import zlib

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt, gaussian_filter, maximum_filter
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

HERE = Path(__file__).resolve().parent.parent
# id | greatest depth | mean depth | n(atural) or d(am) | deeper towards the east, the south (-1 … 1)
# Lakes: published surveys and reference works. Reservoirs: the dam's height above the river less some metres, mean = volume / area,
# both checked against the terrain below the dam; the water stands lower in dry years.
# Demirköprü and Seyhan: the map shows them at low water, 17 of 48 and 37 of 68 km², so the full lake's mean depth does not fit them.
LAKES = """
sapanca|54|30|n|0,.2
iznik|80|38|n|0,.5
uluabat|3|1.8|n
manyas|4|2|n
bcekmece|8.5|4.5|n|0,.3
kcekmece|20|9|n
terkos|11|5|n
omerli|46|16.7|d
darlik|48|19|d
alibey|22|8|d
sazlidere|21|7.7|d
elmali|28|9|d
yuvacik|88|28|d
poyrazlar|8|3|n
taskisigi|5|2.5|n
abant|18|8|n
mogan|4|2.8|n
eymir|5.5|3.8|n
kurtbogazi|42|15|d
camlidere|98|38|d
asartepe|32|11|d
sariyar|78|23|d
gokcekaya|110|45|d
hirfanli|62|22.7|d
kesikkopru|42|14|d
kapulukaya|44|13.5|d
tuz|.8|.4|n
gumuldur|44|13|d
golcukode|8|4|n
beydag|0|0|d
guzelhisar|70|27|d
demirkopru|60|19|d
bafa|21|10|n
koycegiz|32|14|n
oymapinar|150|62|d
manavgatb|26|10|d
karacaoren1|75|26|d
karacaoren2|44|20.5|d
alakir|40|17|d
dim|0|0|d
egirdir|13|7|n
beysehir|9|5|n|.4,.3
kovada|6.5|4|n
burdur|60|28|n
salda|184|85|n
isikli|7|3|n
eber|3|1.5|n
porsuk|42|18|d
van|451|171|n|-.6,.4
hazar|205|93|n|.2,0
cildir|42|18|n
keban|155|45|d
ataturk|160|60|d
seyhan|45|11|d
"""
MEASURED = {"dim": 80, "beydag": 75}  # the water's level: this percentile of the terrain's heights along the shore


DAMS = {"karacaoren2": (37.3067, 30.8087)}  # where the lowest land is not at the dam


def outlines(cache, waters):
    """id → (outer rings, islands)."""
    lines = (Path(__file__).parent / "build_fishing.py").read_text(encoding="utf-8").splitlines()
    names = {l.split("|")[0]: l.split("|")[4][1:].split("@")[0] for l in lines if "|lake|" in l}
    osm = []
    for f in cache.glob("*.json"):
        osm += json.loads(f.read_text())["elements"]
    out = {}
    for w in waters:
        r = w["ring"]
        x0, x1, y0, y1 = min(r[::2]), max(r[::2]), min(r[1::2]), max(r[1::2])
        best = None
        for e in osm:
            b = e.get("bounds")
            if b and e.get("tags", {}).get("name") == names[w["id"]] and not e["tags"].get("waterway") and abs(b["minlat"] - y0) < .02 and abs(b["maxlon"] - x1) < .02 and abs(b["minlon"] - x0) < .02:
                n = len(e.get("geometry") or [p for m in e["members"] for p in m.get("geometry") or []])
                if best is None or n > best[0]:
                    best = n, e
        if best:
            e = best[1]
            ms = [e] if e["type"] == "way" else [m for m in e["members"] if m.get("geometry")]
            out[w["id"]] = [join([[(p["lon"], p["lat"]) for p in m["geometry"]] for m in ms if (m.get("role") == "inner") == inner]) for inner in (False, True)]
        else:
            out[w["id"]] = [[list(zip(r[::2], r[1::2]))], []]
            print("  no fine outline:", w["id"])
    return out


def join(ways):
    rings = []
    while ways:
        r = ways.pop(0)
        grew = True
        while r[0] != r[-1] and grew:
            grew = False
            for i, w in enumerate(ways):
                if w[0] == r[-1] or w[-1] == r[-1]:
                    r = r + (w if w[0] == r[-1] else w[::-1])[1:]
                    ways.pop(i)
                    grew = True
                    break
        rings.append(r)
    return rings


class Terrain:
    Z = 12

    def __init__(self, cache):
        self.cache, self.tiles = cache, {}

    def _get(self, t):
        f = self.cache / f"t{self.Z}_{t[0]}_{t[1]}.png"
        if not f.exists():
            u = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{self.Z}/{t[0]}/{t[1]}.png"
            f.write_bytes(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read())
        a = np.asarray(Image.open(io.BytesIO(f.read_bytes())).convert("RGB")).astype(np.float32)
        return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

    def at(self, lon, lat):
        n = 256 << self.Z
        x = np.floor((lon + 180) / 360 * n).astype(int)
        y = np.floor((1 - np.arcsinh(np.tan(np.radians(lat))) / pi) / 2 * n).astype(int)
        need = [t for t in {(int(a), int(b)) for a, b in np.unique(np.stack([(x // 256).ravel(), (y // 256).ravel()], 1), axis=0)} if t not in self.tiles]
        with ThreadPoolExecutor(8) as p:
            self.tiles.update(zip(need, p.map(self._get, need)))
        out = np.zeros(x.shape, np.float32)
        for t in {(int(a), int(b)) for a, b in np.unique(np.stack([(x // 256).ravel(), (y // 256).ravel()], 1), axis=0)}:
            m = (x // 256 == t[0]) & (y // 256 == t[1])
            out[m] = self.tiles[t][y[m] % 256, x[m] % 256]
        return out


def along(wet, start, cell):
    """Metres through the water from [start]."""
    ix = -np.ones(wet.shape, int)
    ix[wet] = np.arange(wet.sum())
    a, b, d = [], [], []
    for dy, dx, l in ((0, 1, 1), (1, 0, 1), (1, 1, 2 ** .5), (1, -1, 2 ** .5)):
        s = ix[:wet.shape[0] - dy, max(0, -dx):wet.shape[1] - max(0, dx)]
        t = ix[dy:, max(0, dx):wet.shape[1] - max(0, -dx)]
        ok = (s >= 0) & (t >= 0)
        a.append(s[ok]); b.append(t[ok]); d.append(np.full(ok.sum(), l * cell))
    n = int(wet.sum())
    g = coo_matrix((np.concatenate(d), (np.concatenate(a), np.concatenate(b))), (n, n)).tocsr()
    r = dijkstra(g, directed=False, indices=ix[start])
    r[~np.isfinite(r)] = r[np.isfinite(r)].max()
    out = np.zeros(wet.shape)
    out[wet] = r
    return out


def fit(shape, wet, top, mean):
    """[shape] (0 … 1) raised so that its mean is right and its greatest is [top]."""
    s = shape / shape[wet].max()
    lo, hi = .15, 4.
    for _ in range(40):
        q = (lo + hi) / 2
        if (s[wet] ** q).mean() * top > mean:
            lo = q
        else:
            hi = q
    return np.where(wet, s ** q * top, 0), q


def bed(i, top, mean, kind, tilt, rings, land):
    outer, inner = rings
    xs, ys = [p[0] for r in outer for p in r], [p[1] for r in outer for p in r]
    k = cos(radians(sum(ys) / len(ys)))
    width, height = (max(xs) - min(xs)) * k * 111320, (max(ys) - min(ys)) * 111320
    cell = max(25., max(width, height) / 420)
    dy, dx = cell / 111320, cell / 111320 / k
    pad = 12
    w, n = min(xs) - pad * dx, max(ys) + pad * dy
    cols, rows = int(width / cell) + 2 * pad + 1, int(height / cell) + 2 * pad + 1
    im = Image.new("L", (cols * 4, rows * 4))
    d = ImageDraw.Draw(im)
    for group, v in ((outer, 255), (inner, 0)):
        for r in group:
            if len(r) > 2:
                d.polygon([((x - w) / dx * 4, (n - y) / dy * 4) for x, y in r], fill=v)
    wet = np.asarray(im.resize((cols, rows), Image.BOX)) >= 128
    lon, lat = w + (np.arange(cols) + .5) * dx, n - (np.arange(rows) + .5) * dy
    lon, lat = np.meshgrid(lon, lat)
    shore = distance_transform_edt(wet) * cell
    info = ""
    if kind == "d":
        t = land.at(lon, lat)
        near = ~wet & (distance_transform_edt(~wet) * cell < 450)
        if i in MEASURED:
            level = np.percentile(t[wet & (shore <= cell * 1.5)], MEASURED[i])
            h = gaussian_filter(np.where(wet, np.clip(level - t, .5, None), 0), .6) * wet
            return h, wet, w, n, dx, dy, f"level {level:.0f} m"
        low = np.unravel_index(np.argmin(np.where(near, gaussian_filter(t, 1), 1e9)), wet.shape)
        if i in DAMS:
            low = np.unravel_index(np.argmin(np.hypot(lat - DAMS[i][0], (lon - DAMS[i][1]) * k)), wet.shape)
        gap = np.where(wet, np.hypot(*(np.indices(wet.shape) - np.array(low)[:, None, None])), 1e9)
        dam = np.unravel_index(np.argmin(gap), wet.shape)
        info = f"dam {lat[dam]:.4f},{lon[dam]:.4f}, land below {t[low]:.0f}, level {np.median(t[wet]):.0f}"
        far = along(wet, dam, cell)
        g = 1 - .95 * far / far[wet].max()
        size = max(3, int(np.percentile(shore[wet], 97) / cell * 2.2) | 1)
        half = gaussian_filter(np.maximum(maximum_filter(shore, size), cell), size / 4)  # half the width of the valley hereabouts
        cross = np.clip(shore / half, 0, 1) ** .8
        # by the dam wall the water is deep at once
        wall = np.exp(-(far / (6 * cell)) ** 2) * .5
        shape = g * np.maximum(cross, wall * np.clip(shore / cell, 0, 1) ** .5)
    else:
        shape = shore.copy()
    if tilt != (0, 0):
        x = (lon - lon[wet].mean()) / np.ptp(lon[wet]) * 2
        y = -(lat - lat[wet].mean()) / np.ptp(lat[wet]) * 2
        shape = shape * np.clip(1 + tilt[0] * x + tilt[1] * y, .15, None)
    blur = 1.2 if kind == "n" else .8
    s = gaussian_filter(shape, blur) / np.maximum(gaussian_filter(wet.astype(float), blur), .3) * wet
    h, q = fit(np.maximum(s, 1e-6), wet, top, mean)
    return h, wet, w, n, dx, dy, f"{info} steepness {q:.2f}"


def main():
    cache = Path(sys.argv[1])
    cache.mkdir(parents=True, exist_ok=True)
    waters = {w["id"]: w for w in json.loads((HERE / "fishing.json").read_text(encoding="utf-8"))["waters"] if w["kind"] == "lake"}
    rings, land, out = outlines(cache, waters.values()), Terrain(cache), []
    for l in LAKES.strip().splitlines():
        i, top, mean, kind, *t = l.split("|")
        h, wet, w, n, dx, dy, info = bed(i, float(top), float(mean), kind, tuple(map(float, t[0].split(","))) if t else (0, 0), rings[i], land)
        v = np.where(wet, np.clip(np.round(np.sqrt(h * 20)), 1, 255), 0).astype(np.uint8)
        for _ in range(3):  # a few cells over the shore: the map's own outline cuts it
            g = maximum_filter(v, 3)
            v = np.where(v > 0, v, np.where(g > 0, np.maximum(1, g.astype(int) * 3 // 4), 0)).astype(np.uint8)
        d = v.copy()
        d[:, 1:] = v[:, 1:] - v[:, :-1]
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        b = c.compress(d.tobytes()) + c.flush()
        out.append((w, n, dx, dy, v.shape[1], v.shape[0], i in MEASURED, b))
        print(f"{i}: {h.max():.1f} m, mean {h[wet].mean():.1f}, {wet.sum() * (dy * 111.32) ** 2:.1f} km², {v.shape[1]}×{v.shape[0]}, {len(b) // 1024} KB; {info}")
        if len(sys.argv) > 2:
            Image.fromarray(v).save(Path(sys.argv[2]) / f"lake_{i}.png")
    at = 6 + 29 * len(out)
    head, body = struct.pack("<4sH", b"PML1", len(out)), b""
    for *a, b in out:
        head += struct.pack("<ffffHHBII", *a, at + len(body), len(b))
        body += b
    (HERE / "lakes.bin").write_bytes(head + body)
    print("lakes.bin", (len(head) + len(body)) // 1024, "KB")


if __name__ == "__main__":
    main()
