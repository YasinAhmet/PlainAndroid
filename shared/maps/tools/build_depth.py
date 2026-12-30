#!/usr/bin/env python3
"""Packs EMODnet bathymetry (one GeoTIFF per degree, elevation in metres, 1/960°) into shared/maps/depth.bin for both map apps.

  build_depth.py FOLDER          FOLDER holds <lon>_<lat>.tif from EMODnet's WCS (coverage emodnet__mean); --fetch gets them first

Format (little endian): "PMD1", u16 tiles, then per tile i16 lon, i16 lat (south-west corner), u16 cells per degree, u32 offset, u32 length.
A tile is raw-deflated bytes, north row first, each byte the difference to its left neighbour. 0 is land, otherwise depth = v² / 20 metres.
Needs python3-pil."""
from concurrent.futures import ThreadPoolExecutor
from math import sqrt
from pathlib import Path
import struct
import sys
import time
import urllib.request
import zlib

from PIL import Image, ImageFilter

LON, LAT, N = range(25, 42), range(35, 43), 960
FINE = {(x, y) for x in range(27, 31) for y in (40, 41)} | {(x, y) for x in (26, 27) for y in (37, 38)} | {(30, 36), (31, 36)}  # cities: every cell
URL = ("https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=GetCoverage&CoverageId=emodnet__mean&format=image/tiff"
       "&subset=Lat({1},{3})&subset=Long({0},{2})")


def fetch(folder):
    def get(t):
        x, y = t
        f = folder / f"{x}_{y}.tif"
        for _ in range(4):
            if f.exists():
                return
            try:
                r = urllib.request.Request(URL.format(x, y, x + 1, y + 1), headers={"User-Agent": "Mozilla/5.0"})
                b = urllib.request.urlopen(r, timeout=90).read()
                if b[:2] in (b"II", b"MM"):
                    f.write_bytes(b)
            except OSError as e:
                print(t, e)
                time.sleep(3)
    with ThreadPoolExecutor(3) as p:
        list(p.map(get, [(x, y) for x in LON for y in LAT]))


def pack(path, res):
    im = Image.open(path)
    if im.size != (N, N):
        im = im.resize((N, N))
    if res != N:
        # averaging only the sea would need a mask; the median of the cell is close enough and keeps the shore
        im = im.resize((res, res), Image.BOX)
    v = bytearray(0 if e >= 0 or e < -11000 else max(1, min(255, round(sqrt(-e * 20)))) for e in im.getdata())
    if not any(v):
        return None
    # the grid is coarser than the map's coast: the sea grows a few cells over the shore, the map's own coast cuts it
    m = Image.frombytes("L", (res, res), bytes(v))
    for _ in range(3):
        g = m.filter(ImageFilter.MaxFilter(3))
        m = Image.composite(m, g.point(lambda a: a and max(1, a * 3 // 4)), m.point(lambda a: 255 if a else 0))
    b = m.tobytes()
    out = bytearray()
    for y in range(res):
        row = b[y * res:(y + 1) * res]
        out += bytes([row[0]]) + bytes((row[i] - row[i - 1]) & 255 for i in range(1, res))
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(bytes(out)) + c.flush()


def main():
    folder = Path([a for a in sys.argv[1:] if a[0] != "-"][0])
    if "--fetch" in sys.argv:
        folder.mkdir(parents=True, exist_ok=True)
        fetch(folder)
    tiles = []
    for x in LON:
        for y in LAT:
            res = N if (x, y) in FINE else N // 4
            if b := pack(folder / f"{x}_{y}.tif", res):
                tiles.append((x, y, res, b))
    at = 6 + 14 * len(tiles)
    head, body = struct.pack("<4sH", b"PMD1", len(tiles)), b""
    for x, y, res, b in tiles:
        head += struct.pack("<hhHII", x, y, res, at + len(body), len(b))
        body += b
    out = Path(__file__).resolve().parent.parent / "depth.bin"
    out.write_bytes(head + body)
    print(out, len(tiles), "tiles", (len(head) + len(body)) // 1024, "KB", {t[:3]: len(t[3]) // 1024 for t in tiles if t[2] == N})


main()
