"""Map tiles: where they come from (the phone app's sources), the disk cache, offline areas, and the threads that load them."""
from collections import OrderedDict
import io
import json
from math import ceil, floor
import sqlite3
import threading
import time

from PIL import Image

from . import depth, geo, native, net, style
from .lang import tr
from .store import CACHE, PACKS

EMPTY = b""  # a tile that is known not to exist
DEM_Z, PACK_MIN_Z, LAND_Z = 12, 8, (10, 16)
FRESH = 30 * 86_400  # an older cached tile is fetched again when there is a connection


class Layer:
    def __init__(self, id, num, en, tr_, url, subs, max_z, kb, threads, credit):
        self.id, self.num, self.en, self.tr, self.template, self.subs = id, num, en, tr_, url, subs
        self.max_z, self.kb, self.threads, self._credit = max_z, kb, threads, credit

    @property
    def label(self):
        return tr(self.en, self.tr)

    @property
    def credit(self):
        return tr(*self._credit) if isinstance(self._credit, tuple) else self._credit

    def url(self, z, x, y):
        return self.template.format(s=self.subs[(x + y) % len(self.subs)] if self.subs else "", z=z, x=x, y=y)


TOPO = Layer("TOPO", 0, "Topo", "Topo", "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", "abc", 17, 40, 2,
             "© OpenStreetMap contributors · © OpenTopoMap (CC-BY-SA)")
SAT = Layer("SAT", 1, "Satellite", "Uydu", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}?blankTile=false",
            "", 19, 22, 4, "Imagery © Esri, Maxar, Earthstar Geographics")
DEM = Layer("DEM", 2, "Elevation", "Yükseklik", "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png", "", 15, 90, 4,
            ("Elevation: Mapzen terrain tiles", "Yükseklik: Mapzen arazi karoları"))
LAND = Layer("LAND", 3, "Private land", "Özel arazi", "", "", LAND_Z[1], 0, 0,
             ("Land: © OpenStreetMap · ESA WorldCover 2021", "Arazi: © OpenStreetMap · ESA WorldCover 2021"))
# The map mode's ground where no city is downloaded: the topo tiles once more (same number: kept and saved once for both),
# turned dark in the dark theme. Not tile.openstreetmap.org: its rules shut out apps with offline maps, and it refuses this one.
STREETS = Layer("STREETS", TOPO.num, "Streets", "Sokaklar", TOPO.template, TOPO.subs, TOPO.max_z, TOPO.kb, 2, TOPO.credit)
MORE_Z = 18  # from here the additional places (overture.py) are drawn
# the same ground with the sea painted by its depth (fishing mode)
SEA = Layer("SEA", TOPO.num, "Depth", "Derinlik", TOPO.template, TOPO.subs, TOPO.max_z, TOPO.kb, 2, TOPO.credit)
LAYERS = {l.id: l for l in (TOPO, SAT, DEM, LAND, STREETS, SEA)}


class Db:
    """An SQLite file with a table of tiles, usable from every thread."""

    def __init__(self, path, schema):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.lock = path, threading.Lock()
        self.c = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=20)
        self.c.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;")
        for s in schema:
            self.c.execute(s)

    def q(self, sql, *args):
        with self.lock:
            return self.c.execute(sql, args).fetchall()

    def close(self):
        with self.lock:
            self.c.close()


class Cache:
    """What was looked at stays readable without a connection. Beyond its limit, the tiles unused for longest go."""

    def __init__(self, limit_mb):
        self.limit, self.writes = limit_mb << 20, 0
        schema = ("CREATE TABLE IF NOT EXISTS tiles(l INTEGER, z INTEGER, x INTEGER, y INTEGER, d BLOB, at INTEGER, used INTEGER, PRIMARY KEY(l,z,x,y)) WITHOUT ROWID",)
        path = CACHE / "tiles.db"
        try:
            self.db = Db(path, schema)
        except sqlite3.DatabaseError:  # damaged: it is only a cache
            for s in ("", "-wal", "-shm"):
                path.with_name(path.name + s).unlink(missing_ok=True)
            self.db = Db(path, schema)

    def read(self, l, z, x, y):
        """(bytes, when it was fetched) or None."""
        r = self.db.q("SELECT d,at,used FROM tiles WHERE l=? AND z=? AND x=? AND y=?", l.num, z, x, y)
        if not r:
            return None
        now = int(time.time())
        if now - r[0][2] > 86_400:
            self.db.q("UPDATE tiles SET used=? WHERE l=? AND z=? AND x=? AND y=?", now, l.num, z, x, y)
        return r[0][0], r[0][1]

    def write(self, l, z, x, y, d):
        now = int(time.time())
        self.db.q("INSERT OR REPLACE INTO tiles VALUES(?,?,?,?,?,?,?)", l.num, z, x, y, d, now, now)
        self.writes += 1
        if self.writes % 200 == 1:
            self.trim()

    def size(self):
        return self.db.q("SELECT coalesce(sum(length(d)+60),0) FROM tiles")[0][0]

    def trim(self):
        over = self.size() - self.limit
        if over > 0:
            gone = 0
            for l, z, x, y, n in self.db.q("SELECT l,z,x,y,length(d)+60 FROM tiles ORDER BY used LIMIT 5000"):
                self.db.q("DELETE FROM tiles WHERE l=? AND z=? AND x=? AND y=?", l, z, x, y)
                gone += n
                if gone > over + self.limit // 20:
                    break

    def clear(self):
        self.db.q("DELETE FROM tiles")
        self.db.q("VACUUM")


class Pack:
    """An offline area: one SQLite file with all of its tiles (the format of the Android app)."""

    def __init__(self, path):
        self.id, self.db = path.stem, Db(path, (
            "CREATE TABLE IF NOT EXISTS tiles(l INTEGER NOT NULL, z INTEGER NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL, d BLOB, PRIMARY KEY(l,z,x,y)) WITHOUT ROWID",
            "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)"))
        r = self.db.q("SELECT v FROM meta WHERE k='info'")
        self.info = json.loads(r[0][0]) if r else {}

    @classmethod
    def create(cls, name, bbox, layers, max_z, segs=None, corridor=0, land=False):
        id = f"map_{int(time.time() * 1000)}"
        p = cls(PACKS / f"{id}.db")
        p.info = {"name": name, "bbox": ",".join(map(str, bbox)), "layers": ",".join(l.id for l in layers), "minZ": min(PACK_MIN_Z, max_z), "maxZ": max_z,
                  "state": "queued", "created": int(time.time() * 1000), "corridorM": corridor if segs else 0, "land": int(land)}
        if segs:
            p.db.q("INSERT OR REPLACE INTO meta VALUES('corridor',?)", "|".join(";".join(f"{q[0]},{q[1]}" for q in s) for s in segs))
        p.save()
        return p

    def save(self):
        self.db.q("INSERT OR REPLACE INTO meta VALUES('info',?)", json.dumps(self.info, ensure_ascii=False))

    @property
    def bbox(self):
        return tuple(float(v) for v in self.info["bbox"].split(","))

    @property
    def layers(self):
        return [LAYERS[l] for l in self.info["layers"].split(",") if l in LAYERS]

    @property
    def segs(self):
        r = self.db.q("SELECT v FROM meta WHERE k='corridor'")
        return [[tuple(map(float, p.split(","))) for p in s.split(";")] for s in r[0][0].split("|")] if r else None

    def zooms(self, l):
        if l is DEM:
            return range(DEM_Z, DEM_Z + 1)
        if l is LAND:
            return range(LAND_Z[0], LAND_Z[1] + 1)
        return range(self.info["minZ"], min(self.info["maxZ"], l.max_z) + 1)

    def has(self, l):
        return l is DEM or l is LAND and self.info.get("land") or l in self.layers

    def covers(self, l, z, x, y):
        if not self.has(l) or z not in self.zooms(l):
            return False
        x0, y0, x1, y1 = geo.tile_range(self.bbox, z)
        return x0 <= x <= x1 and y0 <= y <= y1

    def read(self, l, z, x, y):
        r = self.db.q("SELECT d FROM tiles WHERE l=? AND z=? AND x=? AND y=?", l.num, z, x, y)
        return (r[0][0] or EMPTY) if r else None

    def write(self, l, z, x, y, d):
        self.db.q("INSERT OR REPLACE INTO tiles VALUES(?,?,?,?,?)", l.num, z, x, y, d)

    def tiles(self, z):
        """All tiles it wants at a zoom level."""
        if self.segs and self.info.get("corridorM"):
            return sorted(geo.corridor(self.segs, self.info["corridorM"], z))
        x0, y0, x1, y1 = geo.tile_range(self.bbox, z)
        return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]

    def size(self):
        return sum(p.stat().st_size for s in ("", "-wal") if (p := self.db.path.with_name(self.db.path.name + s)).exists())

    def delete(self):
        self.db.close()
        for s in ("", "-wal", "-shm"):
            self.db.path.with_name(self.db.path.name + s).unlink(missing_ok=True)


def open_packs():
    out = []
    for f in PACKS.glob("*.db") if PACKS.exists() else ():
        try:
            p = Pack(f)
            p.bbox, p.layers, p.info["minZ"], p.info["maxZ"]
            out.append(p)
        except (sqlite3.Error, ValueError, KeyError):
            pass
    return sorted(out, key=lambda p: -p.info.get("created", 0))


class Tiles:
    """Loads tiles for the map view, nearest first. A key is (layer id, z, x, y, size); the layer "CITY" is drawn from the
    downloaded cities. [texture](width, height, bytes, format) makes what the view draws; [ready]() is called when tiles arrived."""
    LIMIT = 220 << 20
    # the topo map's light drawing turned dark: inverted with the hues kept, then softened
    DARK = tuple(c for r, k in (((-.574, 1.430, .144), 0), ((.426, .430, .144), 1), ((.426, 1.430, -.856), 5))
                 for c in (*(-.72 * v for v in r), .72 * 255 + 24 + k))

    def __init__(self, texture, ready, cache_mb, local_threads=6):
        self.texture, self.ready = texture, ready
        self.cache, self.packs, self.stores = Cache(cache_mb), open_packs(), []
        self.mem, self.bytes = OrderedDict(), 0
        self.want, self.busy, self.remote, self.failed = [], set(), set(), {}
        self.cv, self.gen = threading.Condition(), 0
        self.dark, self.offline, self.no_net = True, False, False
        self.city_params = (1.0, 1.0, 1.0, 0)  # widths and strength, what is hidden (details.mask)
        self.fishing = False  # the sea shows its depths
        self.old = {}  # shown until the changed ones are drawn
        for i in range(local_threads):
            threading.Thread(target=self._work, args=(None,), daemon=True).start()
        for l in (TOPO, SAT, STREETS, SEA):
            for i in range(l.threads):
                threading.Thread(target=self._work, args=(l.id,), daemon=True).start()

    # ---- for the view (main thread)
    def get(self, key):
        """A loaded tile's texture (None: it is empty), or KeyError."""
        t = self.mem[key]
        self.mem.move_to_end(key)
        return t[0]

    def request(self, keys):
        """The tiles missing on screen, most wanted first; replaces the last list."""
        now = time.time()
        if not keys:
            self.old = {}
        with self.cv:
            self.want = [k for k in keys if k not in self.mem and k not in self.busy and self.failed.get(k, 0) < now]
            if self.want:
                self.cv.notify_all()

    def forget(self, *layers):
        """Drops loaded tiles (all, or of some layers) because they look different now."""
        self.old = {}
        self._drop(layers)

    def redraw_city(self):
        """The cities' tiles look a little different now: the loaded ones stay on screen until the new ones are there."""
        self.old |= {k: t[0] for k, t in list(self.mem.items()) if k[0] == "CITY"}
        self._drop(("CITY",))

    def _drop(self, layers):
        with self.cv:
            self.gen += 1
            for k in [k for k in self.mem if not layers or k[0] in layers]:
                self.bytes -= self.mem.pop(k)[1]
            self.remote.clear()
            self.failed.clear()
        self.ready()

    # ---- loading
    def _take(self, layer):
        for i, k in enumerate(self.want):
            if (k[0] == layer and k in self.remote) if layer else k not in self.remote:
                self.busy.add(self.want.pop(i))
                return k
        return None

    def _work(self, layer):
        while True:
            with self.cv:
                while not (k := self._take(layer)):
                    self.cv.wait()
                gen = self.gen
            tile = fail = None
            try:
                tile = self._remote(k) if layer else self._local(k)
            except Exception:  # damaged, or no connection: a coarser tile stays in its place
                fail = True
            with self.cv:
                self.busy.discard(k)
                if not tile and not fail and not self.offline:  # not on this computer: back in line for the network
                    self.remote.add(k)
                    if k not in self.want:
                        self.want.append(k)
                    self.cv.notify_all()
                elif gen == self.gen:
                    if tile:
                        self.mem[k] = tile
                        self.bytes += tile[1]
                        while self.bytes > self.LIMIT:
                            self.bytes -= self.mem.popitem(last=False)[1][1]
                        self.remote.discard(k)
                    else:
                        self.failed[k] = time.time() + (20 if fail else 1e9)
                        self.remote.discard(k)
            if tile or fail:
                self.ready()

    def _local(self, k):
        id, z, x, y, size = k
        if id == "CITY":
            return self._city(z, x, y, size)
        l = LAYERS[id]
        for p in list(self.packs):
            if p.covers(l, z, x, y) and (d := p.read(l, z, x, y)) is not None:
                return self._decode(l, d, k)
        if l is LAND:
            return None, 0
        c = self.cache.read(l, z, x, y)
        if c and (self.offline or time.time() - c[1] < FRESH):
            return self._decode(l, c[0], k)
        if l is SEA and self.offline and size == 0:  # no ground to paint on, but the depths are always there
            b = bytearray(bytes.fromhex(style.back(self.dark)[1:]) * 65536)
            self._paint(b, None, 256, k)
            return self.texture(256, 256, bytes(b), "RGB"), 262_144
        return None

    def _paint(self, rgb, was, size, k):
        depth.load()
        n = 1 << k[1]
        native.sea(rgb, was, size, k[2] / n, k[3] / n, 1 / n, style.colors(self.dark))

    def _remote(self, k):
        id, z, x, y, _ = k
        l = LAYERS[id]
        return self._decode(l, self.fetch(l, z, x, y), k)

    def fetch(self, l, z, x, y):
        """From the server into the cache; an outdated cached tile when there is no connection."""
        try:
            d = net.get(l.url(z, x, y))
            self.no_net = False
        except net.HttpError as e:
            self.no_net = False
            if e.code not in (404, 410, 204):
                raise
            d = EMPTY
        except OSError:
            self.no_net = True
            if c := self.cache.read(l, z, x, y):
                return c[0]
            raise
        self.cache.write(l, z, x, y, d)
        return d

    def read(self, l, z, x, y, online=True):
        """A tile's bytes from an offline area, the cache or the server; None when it can't be had."""
        for p in list(self.packs):
            if p.covers(l, z, x, y) and (d := p.read(l, z, x, y)) is not None:
                return d
        if c := self.cache.read(l, z, x, y):
            return c[0]
        try:
            return self.fetch(l, z, x, y) if online and not self.offline else None
        except OSError:
            return None

    def _decode(self, l, d, k):
        if not d:
            return None, 0
        with Image.open(io.BytesIO(d)) as im:
            if l is LAND:
                im = im.convert("RGBA")
            else:
                im = im.convert("RGB")
                was = im.tobytes() if l is SEA else None
                if l in (STREETS, SEA) and self.dark:
                    im = im.convert("RGB", self.DARK)
                if was and im.width == im.height:
                    b = bytearray(im.tobytes())
                    self._paint(b, was, im.width, k)
                    im = Image.frombytes("RGB", im.size, bytes(b))
            w, h = im.size
            return self.texture(w, h, im.tobytes(), im.mode), w * h * 4

    def _city(self, z, x, y, size):
        """Draws the downloaded cities for one tile of 512 units; transparent beyond them."""
        n, tz = 1 << z, z + 1
        lvl = 0 if tz <= 10 else 1 if tz <= 13 else 2
        lz = (9, 12, 14)[lvl]
        f = 2.0 ** (lz - z)
        regions = []
        for s in self.stores:
            def rect(b):
                return (geo.mx(b[0]) * n - x) * size, (geo.my(b[3]) * n - y) * size, (geo.mx(b[2]) * n - x) * size, (geo.my(b[1]) * n - y) * size
            a = rect(s.area)
            if a[2] <= 0 or a[3] <= 0 or a[0] >= size or a[1] >= size:
                continue
            cells = [(d, (cx / f - x) * size, (cy / f - y) * size, size / f)
                     for cx in range(floor(x * f), ceil((x + 1) * f)) for cy in range(floor(y * f), ceil((y + 1) * f)) for d in s.cells(lvl, cx, cy)]
            if tz >= MORE_Z:
                cells += [(d, (cx / f - x) * size, (cy / f - y) * size, size / f)
                          for cx in range(floor(x * f), ceil((x + 1) * f)) for cy in range(floor(y * f), ceil((y + 1) * f)) for d in s.cells(3, cx, cy)]
            regions.append((cells, a, rect(s.land) if s.land else None, s.piers))
        if not regions:
            return None, 0
        fishing = self.fishing and depth.load()
        b = native.draw(size, tz, self.scale, regions, style.colors(self.dark), (*self.city_params, 1, x / n, y / n, 1 / n) if fishing else self.city_params)
        return self.texture(size, size, bytes(b), "BGRA"), size * size * 4

    scale = 1  # the screen's pixels per unit

    def covered(self, z, x, y):
        """A downloaded city draws all of this tile."""
        n = 1 << z
        w, e, no, so = geo.lon(x / n), geo.lon((x + 1) / n), geo.lat(y / n), geo.lat((y + 1) / n)
        return any(s.area[0] <= w and s.area[2] >= e and s.area[1] <= so and s.area[3] >= no for s in self.stores)
