"""OpenStreetMap: which elements the map keeps (the rules of MapBuild.kt), reading an extract, joining rings and coastlines."""
from array import array
from concurrent.futures import ThreadPoolExecutor
from collections import deque
import ctypes as C
import re
import struct
import zlib

from . import native
from .native import lib

LAND, WATER, PARK, FOREST, CEMETERY = 1, 2, 3, 4, 5
PATH, SERVICE, MINOR, TERTIARY, SECONDARY, PRIMARY, TRUNK, MOTORWAY, RAILWAY = 10, 11, 12, 13, 14, 15, 16, 17, 20
BUS, FERRY, RAIL, STOP, STATION, POI, PLACE = 30, 31, 32, 40, 41, 42, 43

ROADS = {"motorway": MOTORWAY, "trunk": TRUNK, "primary": PRIMARY, "secondary": SECONDARY, "tertiary": TERTIARY,
         "residential": MINOR, "unclassified": MINOR, "living_street": MINOR, "road": MINOR, "service": SERVICE,
         "pedestrian": PATH, "footway": PATH, "steps": PATH, "path": PATH, "cycleway": PATH}
ROADS |= {k + "_link": ROADS[k] for k in ("motorway", "trunk", "primary", "secondary", "tertiary")}
_YARDS = {"parking_aisle", "driveway", "drive-through"}
_RAIL = {"rail", "subway", "tram", "light_rail", "funicular", "narrow_gauge", "monorail"}
_ROUTES = {"subway", "tram", "light_rail", "funicular", "aerialway", "monorail", "ferry"}
_REGIONAL = re.compile("bölgesel|ekspres|yht|hızlı tren", re.I)


def road_kind(t):
    """The road class of a way, or None when the map leaves it out."""
    hw = t["highway"]
    k = ROADS.get(hw)
    if hw == "service" and t.get("service") in _YARDS or hw == "footway" and t.get("footway") in ("sidewalk", "crossing") or k == PATH and t.get("area") == "yes":
        return None
    return k


def road_level(kind, hw):
    """The first level of detail a road class appears in."""
    return (1 if hw.endswith("_link") else 0) if kind >= PRIMARY else 1 if kind >= TERTIARY else 2


def area_kind(t):
    nat, lu, le = t.get("natural"), t.get("landuse"), t.get("leisure")
    if nat == "water" or lu in ("reservoir", "basin"):
        return WATER
    if nat == "wood" or lu == "forest":
        return FOREST
    if lu == "cemetery":
        return CEMETERY
    if le in ("park", "garden") or lu in ("recreation_ground", "village_green"):
        return PARK
    return None


def drivable(t):
    """Streets a bus can use."""
    return ROADS.get(t.get("highway"), PATH) != PATH and t.get("area") != "yes" and t.get("access") != "no" and t.get("service") not in _YARDS


def bus_stop(t):
    return t.get("highway") == "bus_stop" or t.get("public_transport") == "platform" and t.get("bus") == "yes"


def bus_route(t):
    return t.get("type") == "route" and t.get("route") == "bus"


def rail_route(t):
    """Metro, tram, cable, ferry and suburban lines; intercity trains are not city transport."""
    name = t.get("name", "")
    if t.get("type") != "route" or _REGIONAL.search(name) or t.get("state") in ("proposed", "construction") or "Projesi" in name:
        return False
    return t.get("route") in _ROUTES or t.get("route") == "train" and bool(re.match("[BTM][0-9]", t.get("ref", "")) or "Marmaray" in name or "Başkentray" in name)


# ---------------------------------------------------------------- places
OTHER, FOOD, SHOP, GROCERY, HEALTH, MONEY, TRANSPORT, CULTURE, LODGING, WORSHIP, EDUCATION, PUBLIC, LEISURE, SETTLEMENT = *range(13), 20
CAT_COLORS = {OTHER: 0x9E9E9E, FOOD: 0xFF8A65, SHOP: 0x7986CB, GROCERY: 0x81C784, HEALTH: 0xEF5350, MONEY: 0xFFD54F, TRANSPORT: 0x4DD0E1,
              CULTURE: 0xBA68C8, LODGING: 0xF06292, WORSHIP: 0xA1887F, EDUCATION: 0x90A4AE, PUBLIC: 0x4FC3F7, LEISURE: 0x66BB6A, SETTLEMENT: 0x9E9E9E}
_AMENITY = {**dict.fromkeys("restaurant cafe fast_food bar pub ice_cream food_court nightclub".split(), FOOD),
            **dict.fromkeys("pharmacy hospital clinic doctors dentist veterinary".split(), HEALTH),
            **dict.fromkeys("bank atm bureau_de_change".split(), MONEY),
            **dict.fromkeys("bus_station ferry_terminal fuel taxi".split(), TRANSPORT),
            **dict.fromkeys("cinema theatre arts_centre".split(), CULTURE), "place_of_worship": WORSHIP,
            **dict.fromkeys("school university college kindergarten library".split(), EDUCATION),
            **dict.fromkeys("post_office police fire_station townhall courthouse community_centre toilets marketplace".split(), PUBLIC)}
_TOURISM = {**dict.fromkeys("hotel hostel guest_house motel apartment".split(), LODGING),
            **dict.fromkeys("museum attraction viewpoint gallery information zoo theme_park aquarium".split(), CULTURE)}
_LEISURE = set("park garden sports_centre stadium fitness_centre swimming_pool playground water_park marina".split())
_GROCERY = set("supermarket convenience greengrocer butcher bakery pastry deli dairy seafood beverages".split())
_RANKS = {"city": 1, "town": 2, "suburb": 3, "borough": 3, "quarter": 4, "island": 4, "village": 4, "neighbourhood": 5, "hamlet": 6}


def category(t):
    """A place's category, or None if it isn't one the app keeps."""
    named = "name" in t
    if t.get("place") in _RANKS and named:
        return SETTLEMENT
    a = _AMENITY.get(t.get("amenity"))
    if a is not None:
        return a
    if "shop" in t:
        return GROCERY if t["shop"] in _GROCERY else SHOP
    u = _TOURISM.get(t.get("tourism"))
    if u is not None:
        return u
    if named:
        if "healthcare" in t:
            return HEALTH
        if t.get("railway") == "station":
            return TRANSPORT
        if t.get("leisure") in _LEISURE:
            return LEISURE
    return None


def place_rank(t):
    """1 city … 6 hamlet; smaller is bigger."""
    return _RANKS.get(t.get("place"), 6)


def _pretty(v):
    v = v.replace("_", " ")
    return v[:1].upper() + v[1:]


def poi_label(t):
    if t.get("amenity") == "restaurant" and "cuisine" in t:
        return "Restaurant · " + ", ".join(_pretty(c.strip()) for c in t["cuisine"].split(";"))
    for k in ("amenity", "shop", "tourism", "healthcare", "leisure", "place", "railway", "public_transport", "office"):
        if v := t.get(k):
            if v == "yes":
                return _pretty(k)
            return _pretty(v) + (" shop" if k == "shop" and "market" not in v and v not in ("bakery", "kiosk") else "")
    return "Place"


_SKIP = re.compile(r"(source|note|fixme|FIXME|check_date|survey:date|created_by|wikidata)$|source:|ref:|old_name|alt_name:|name:(?!en$)|brand:|operator:|network:wikidata|not:")


def poi_info(t):
    """The tags worth keeping for the info panel, as "key=value" lines."""
    return "".join(f"{k}={v}\n" for k, v in sorted((k, v.replace("\n", " ")) for k, v in t.items()) if not _SKIP.match(k))


# ---------------------------------------------------------------- extracts
_HEAD = struct.Struct("<B3xIqII")


class Relation:
    def __init__(self, id, tags, members):
        self.id, self.tags, self.members = id, tags, members  # members: (type 0 node 1 way 2 relation, id, role)


def _blobs(path):
    """The data blocks of an extract, still packed."""
    def fields(b):
        i = 0
        while i < len(b):
            k, i = _varint(b, i)
            if k & 7 == 0:
                v, i = _varint(b, i)
            elif k & 7 == 2:
                n, i = _varint(b, i)
                v, i = b[i:i + n], i + n
            else:
                raise OSError("damaged extract")
            yield k >> 3, v

    with open(path, "rb") as f:
        while h := f.read(4):
            d = dict(fields(f.read(int.from_bytes(h, "big"))))
            b = f.read(d.get(3, 0))
            if len(b) != d.get(3, 0):
                raise OSError("extract cut short")
            if d.get(1) == b"OSMData":
                yield dict(fields(b))


def _varint(b, i):
    v = s = 0
    while True:
        if i >= len(b):
            raise OSError("damaged extract")
        x = b[i]
        i += 1
        v |= (x & 127) << s
        if x < 128:
            return v, i
        s += 7


def _unpack(d):
    try:
        return zlib.decompress(d[3]) if 3 in d else d[1]
    except (KeyError, zlib.error):
        raise OSError("damaged extract") from None


class Extract:
    """Reads an .osm.pbf twice: first the relations, then the nodes and ways inside the area."""

    def __init__(self, path, area, want):
        self.path, self.h, self.relations = path, lib.pm_osm(), []
        self.nodes = {}  # tagged member nodes: id → (lat, lon, tags)
        self.set_area(area)
        ways, nodes = array("q"), array("q")
        for typ, id, tags, ptr, n, extra in self._pass(True):
            if want(tags):
                roles, members = extra
                m = [(v & 3, v >> 2, r) for v, r in zip(members, roles)]
                self.relations.append(Relation(id, tags, m))
                ways.extend(r for k, r, _ in m if k == 1)
                nodes.extend(r for k, r, _ in m if k == 0)
        self.members = set(nodes)
        lib.pm_osm_want(self.h, ways.buffer_info()[0], len(ways), nodes.buffer_info()[0], len(nodes))

    def set_area(self, a):
        lib.pm_osm_area(self.h, *a)

    def _pass(self, rels):
        p = C.c_void_p()
        with ThreadPoolExecutor(4) as pool:
            queue, blobs = deque(), _blobs(self.path)
            while True:
                while len(queue) < 12 and (b := next(blobs, None)):
                    queue.append(pool.submit(_unpack, b))
                if not queue:
                    return
                d = queue.popleft().result()
                k = lib.pm_osm_kind(d, len(d))
                if k < 0 or k & (4 if rels else 3) and lib.pm_osm_block(self.h, d, len(d), rels):
                    raise OSError("damaged extract")
                if not k & (4 if rels else 3):
                    continue
                n = lib.pm_osm_out(self.h, C.byref(p))
                b, base, i = C.string_at(p, n), p.value or 0, 0
                while i < n:
                    typ, tl, id, cnt, rl = _HEAD.unpack_from(b, i)
                    i += _HEAD.size
                    t = b[i:i + tl].decode("utf-8", "replace").split("\0")
                    i += tl
                    roles = b[i:i + rl].decode("utf-8", "replace").split("\0") if rl else ()
                    i = i + rl + 7 & ~7
                    if rels:
                        members = array("q", b[i:i + 8 * cnt])
                        yield "r", id, dict(zip(t[::2], t[1::2])), 0, cnt, (roles, members)
                        i += 8 * cnt
                    else:
                        yield chr(typ), id, dict(zip(t[::2], t[1::2])), base + i, cnt, None
                        i += 16 * cnt

    def elements(self):
        """(type, id, tags, address of the lon, lat points, their number): tagged nodes, then ways."""
        for typ, id, tags, ptr, n, _ in self._pass(False):
            if typ == "n" and id in self.members:
                lon, lat = (C.c_double * 2).from_address(ptr)
                self.nodes[id] = lat, lon, tags
            yield typ, id, tags, ptr, n
        if not lib.pm_osm_sorted(self.h):
            raise OSError("extract is not sorted")

    def way(self, id):
        """The points of a relation's way, or None."""
        p = C.c_void_p()
        n = lib.pm_osm_way(self.h, id, C.byref(p))
        return native.doubles(p.value, n) if n else None

    def node(self, id):
        """(lat, lon, tags) of a relation's node, or None."""
        if id in self.nodes:
            return self.nodes[id]
        a = (C.c_double * 2)()
        return (a[1], a[0], {}) if lib.pm_osm_node(self.h, id, a) else None

    def ways(self, r, skip=()):
        """The geometries of a relation's ways, except those whose role begins with one of [skip]."""
        return [w for k, id, role in r.members if k == 1 and not role.startswith(tuple(skip) or "\0") and (w := self.way(id))]

    def close(self):
        lib.pm_osm_free(self.h)


# ---------------------------------------------------------------- rings and coastlines (lon, lat; the land is on a coastline's left)
def join(ways, directed):
    """Joins ways that share end points into (closed rings, open chains). [directed]: only head to tail."""
    rings, chains, starts, ends = [], [], {}, {}
    ws = [w for w in ways if len(w) >= 4]
    used = [False] * len(ws)
    for i, w in enumerate(ws):
        if len(w) >= 8 and w[:2] == w[-2:]:
            rings.append(w)
            used[i] = True
        else:
            starts.setdefault((w[0], w[1]), []).append(i)
            ends.setdefault((w[-2], w[-1]), []).append(i)

    def take(at, p):
        for j in at.get(p, ()):
            if not used[j]:
                used[j] = True
                return ws[j]
        return None

    def flipped(w):
        return array("d", (v for k in range(len(w) - 2, -1, -2) for v in (w[k], w[k + 1])))

    for i, w in enumerate(ws):
        if used[i]:
            continue
        used[i] = True
        after, before = [w], []
        first, last = (w[0], w[1]), (w[-2], w[-1])
        while first != last:
            n = take(starts, last)
            if n is None and not directed and (n := take(ends, last)) is not None:
                n = flipped(n)
            if n is None:
                break
            after.append(n[2:])
            last = n[-2], n[-1]
        while first != last:
            n = take(ends, first)
            if n is None and not directed and (n := take(starts, first)) is not None:
                n = flipped(n)
            if n is None:
                break
            before.append(n[:-2])
            first = n[0], n[1]
        a = array("d")
        for p in reversed(before):
            a += p
        for p in after:
            a += p
        (rings if first == last and len(a) >= 8 else chains).append(a)
    return rings, chains


def land(coast, box):
    """(land polygons inside a box from coastline ways, None when there is no coast in it; the points inside the box where the
    coastline breaks off, because the extract ends there)."""
    w, s, e, n = box
    rings, chains = join(coast, True)
    out = [p for r in rings for p in native.clip(r, box, True)]
    pieces = [p for c in chains for p in native.clip(c, box)]
    if not pieces:
        return out or None, []
    W, H = e - w, n - s
    P, eps = 2 * (W + H), 1e-9 * (W + H)

    def param(x, y):
        """The place along the box's edge, counter-clockwise from its south-west corner; None inside the box."""
        d, k = min((abs(y - s), 0), (abs(x - e), 1), (abs(y - n), 2), (abs(x - w), 3))
        if d >= eps:
            return None
        return (x - w, W + y - s, W + H + e - x, (2 * W + H + n - y) % P)[k]

    enter = [param(p[0], p[1]) for p in pieces]
    leave = [param(p[-2], p[-1]) for p in pieces]
    loose = [(p[0], p[1]) for p, t in zip(pieces, enter) if t is None] + [(p[-2], p[-1]) for p, t in zip(pieces, leave) if t is None]
    if loose:
        return None, loose
    corners = ((W, (e, s)), (W + H, (e, n)), (2 * W + H, (w, n)), (0.0, (w, s)))
    visited = set()
    for first in range(len(pieces)):
        if first in visited:
            continue
        ring, cur = array("d"), first
        while True:
            visited.add(cur)
            ring += pieces[cur]
            # the next piece of coast going counter-clockwise along the edge, and the corners passed on the way
            d, nxt = min(((enter[q] - leave[cur]) % P, q) for q in range(len(pieces)) if q not in visited or q == first)
            for c, xy in sorted(((t - leave[cur]) % P, xy) for t, xy in corners):
                if 1e-15 < c < d:
                    ring.extend(xy)
            if nxt == first:
                break
            cur = nxt
        ring.extend(ring[:2])
        if len(ring) >= 8:
            out.append(ring)
    return out, []


def land_box(coast, box, core):
    """The land of a box, which is first cut back to where the coastline is complete, but never into [core]: (land, box)."""
    for _ in range(12):
        polygons, loose = land(coast, box)
        if not loose:
            return polygons, box
        x, y = loose[0]
        w, s, e, n = box
        d = 0.002
        cuts = [c for c in ((x + d, s, e, n), (w, y + d, e, n), (w, s, x - d, n), (w, s, e, y - d))
                if c[0] <= core[0] and c[1] <= core[1] and c[2] >= core[2] and c[3] >= core[3]]
        if not cuts:
            break
        box = max(cuts, key=lambda c: (c[2] - c[0]) * (c[3] - c[1]))
    return None, box
