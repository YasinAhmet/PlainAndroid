"""ctypes bindings of core.c and transit.c (built by build.sh)."""
from array import array
import ctypes as C
from pathlib import Path

_path = Path(__file__).with_name("libplainmaps.so")
if not _path.exists():
    raise SystemExit("Plain Maps: the map core is not built. Run build.sh (install.sh does it for you).")
lib = C.CDLL(str(_path))
_P, _I, _D, _L, _Z, _S = C.c_void_p, C.c_int, C.c_double, C.c_int64, C.c_size_t, C.c_char_p


class Region(C.Structure):
    _fields_ = [("data", C.POINTER(_S)), ("size", C.POINTER(_Z)), ("place", C.POINTER(_D)), ("cells", _I), ("has_land", _I),
                ("area", _D * 4), ("land", _D * 4), ("pier", _P), ("piers", _Z)]


for _name, _res, _args in (
        ("pm_simplify", _I, (_P, _I, _D, _P)), ("pm_clip", _P, (_P, _I, _P, _I)), ("pm_clip_count", _I, (_P,)),
        ("pm_clip_part", _I, (_P, _I, C.POINTER(_P))), ("pm_clip_free", None, (_P,)),
        ("pm_pieces", _P, ()), ("pm_pieces_free", None, (_P,)), ("pm_line", None, (_P, _I, _P, _I, _I, _S, _L)),
        ("pm_polygon", None, (_P, _I, _P, _P, _I, _I)), ("pm_point", None, (_P, _I, _D, _D, _I, _S, _L, _L)),
        ("pm_next_cell", _Z, (_P, _P, C.POINTER(_P))),
        ("pm_osm", _P, ()), ("pm_osm_free", None, (_P,)), ("pm_osm_want", None, (_P, _P, _Z, _P, _Z)),
        ("pm_osm_area", None, (_P, _D, _D, _D, _D)), ("pm_osm_way", _I, (_P, _L, C.POINTER(_P))), ("pm_osm_node", _I, (_P, _L, _P)),
        ("pm_osm_out", _Z, (_P, C.POINTER(_P))), ("pm_osm_kind", _I, (_S, _Z)), ("pm_osm_block", _I, (_P, _S, _Z, _I)), ("pm_osm_sorted", _I, (_P,)),
        ("pm_roads", _P, ()), ("pm_roads_add", None, (_P, _P, _I)), ("pm_roads_build", _I, (_P,)), ("pm_roads_free", None, (_P,)),
        ("pm_roads_near", _I, (_P, _D, _D)), ("pm_roads_path", _I, (_P, _I, _I, _D, _P, _I)),
        ("pm_depth_add", _I, (_I, _I, _I, _S)), ("pm_depth", _D, (_D, _D)), ("pm_depth_open", _I, (_D, _D, _I)), ("pm_lake_add", _I, (_D, _D, _D, _D, _I, _I, _I, _S)),
        ("pm_lake", _D, (_D, _D)), ("pm_lake_measured", _I, (_D, _D)), ("pm_sea", None, (_P, _S, _I, _D, _D, _D, _P)), ("pm_tone", None, (_P, _I, _P)),
        ("pt_net", _P, (_I, _P, _P, _S, _I, _P, _P, _P, _P, _P, _I, _P, _I, _P)), ("pt_free", None, (_P,)), ("pt_nearest", _I, (_P, _D, _D, _I)),
        ("pt_plan", _P, (_P, _I, _D, _D, _D, _D, _D, _D, _I, _I, _I, _I, _I, _I)), ("pt_plan_free", None, (_P,)), ("pt_text_free", None, (_P,)),
        ("pt_journeys", _P, (_P, _I)), ("pt_board", _P, (_P, _I, _I, _I, _I, _I)),
        ("pm_draw", _I, (_P, _I, _I, _I, _D, C.POINTER(Region), _I, _P, _P))):
    _f = getattr(lib, _name)
    _f.restype, _f.argtypes = _res, _args


def at(a):
    """The address of an array('d')'s numbers."""
    return a.buffer_info()[0]


def doubles(ptr, n):
    """[n] points at an address as a flat array."""
    a = array("d")
    a.frombytes(C.string_at(ptr, n * 16))
    return a


def simplify(a, tol):
    out = array("d", bytes(len(a) * 8))
    n = lib.pm_simplify(at(a), len(a) // 2, tol, at(out)) if a else 0
    return out[:2 * n]


def clip(a, box, ring=False):
    """The pieces of a line (or the one of a ring) inside box = x0, y0, x1, y1."""
    if len(a) < 4:
        return []
    r = array("d", box)
    h = lib.pm_clip(at(a), len(a) // 2, at(r), ring)
    p, out = _P(), []
    for i in range(lib.pm_clip_count(h)):
        n = lib.pm_clip_part(h, i, C.byref(p))
        out.append(doubles(p.value, n))
    lib.pm_clip_free(h)
    return out


class Pieces:
    """Cuts features into map cells. Coordinates are flat lon, lat arrays (or an address with the number of points)."""

    def __init__(self):
        self.h = lib.pm_pieces()

    def line(self, kind, a, lvl, name=None, color=-1, n=None):
        lib.pm_line(self.h, kind, a if n else at(a), n or len(a) // 2, lvl, name.encode() if name else None, color)

    def polygon(self, kind, rings, lvl):
        flat, cnt = array("d"), array("i")
        for r in rings:
            flat += r
            cnt.append(len(r) // 2)
        if cnt:
            lib.pm_polygon(self.h, kind, at(flat), at(cnt), len(cnt), lvl)

    def point(self, kind, lon, lat, lvl, name=None, color=-1, ref=-1):
        lib.pm_point(self.h, kind, lon, lat, lvl, name.encode() if name else None, color, ref)

    def cells(self):
        """(level, x, y, bytes) of every cell; the pieces are used up."""
        lxy, p = (_I * 3)(), _P()
        while n := lib.pm_next_cell(self.h, lxy, C.byref(p)):
            yield (*lxy, C.string_at(p, n))
        lib.pm_pieces_free(self.h)
        self.h = None


class Roads:
    """The drivable streets as a graph."""

    def __init__(self):
        self.h = lib.pm_roads()

    def add(self, ptr, n):
        lib.pm_roads_add(self.h, ptr, n)

    def build(self):
        self.buf = array("d", bytes(16 * 100_000))
        return lib.pm_roads_build(self.h)

    def path(self, a, b, limit):
        """The way along the streets between two (lat, lon) places, or None."""
        n = lib.pm_roads_path(self.h, lib.pm_roads_near(self.h, *a), lib.pm_roads_near(self.h, *b), limit, at(self.buf), 100_000)
        return self.buf[:2 * n] if n else None

    def close(self):
        lib.pm_roads_free(self.h)


def tone(rgb, colors):
    """Turns a topo tile (a bytearray of RGB) into the colours of the city map."""
    lib.pm_tone((C.c_char * len(rgb)).from_buffer(rgb), len(rgb) // 3, at(colors))


def sea(rgb, was, size, x, y, span, colors):
    """Paints the depths onto a topo tile (a bytearray of RGB); [was]: the tile as it came, or None."""
    lib.pm_sea((C.c_char * len(rgb)).from_buffer(rgb), was, size, x, y, span, at(colors))


def draw(size, tz, scale, regions, colors, params):
    """One map tile as premultiplied BGRA bytes. [regions]: (cells as (bytes, x, y, scale), area, land box or None,
    sorted ids of the ferry piers as array('q'))."""
    buf = bytearray(size * size * 4)
    regs = (Region * len(regions))()
    keep = []
    for r, (cells, area, land, piers) in zip(regs, regions):
        n = len(cells)
        data, sizes, place = (_S * n)(*(c[0] for c in cells)), (_Z * n)(*(len(c[0]) for c in cells)), (_D * (3 * n))(*(v for c in cells for v in c[1:]))
        keep.append((data, sizes, place))
        r.data, r.size, r.place, r.cells, r.has_land = data, sizes, place, n, land is not None
        r.area[:] = area
        r.land[:] = land or (0, 0, 0, 0)
        r.pier, r.piers = at(piers), len(piers)
    p = array("d", (*params, 0, 0, 0, 0)[:8])
    err = lib.pm_draw((C.c_char * len(buf)).from_buffer(buf), size, size * 4, tz, scale, regs, len(regs), at(colors), at(p))
    if err:
        raise RuntimeError(f"cairo {err}")
    return buf
