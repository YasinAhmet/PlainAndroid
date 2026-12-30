"""How deep the sea is (shared/maps/depth.bin, from EMODnet Bathymetry) and the guide's lakes are (lakes.bin, nearly all estimates).
The numbers live in core.c, which also paints them."""
import struct
import threading
import zlib

from . import native
from .store import shared

_lock, _state = threading.Lock(), None
SOURCE = "EMODnet Bathymetry (CC BY 4.0)"


def load(path=None):
    """Whether the depths are there; reads them at the first call (a fraction of a second: not on the main thread)."""
    global _state
    if _state is not None:
        return _state
    with _lock:
        if _state is None:
            try:
                b = (path or shared("depth.bin")).read_bytes()
                magic, n = struct.unpack_from("<4sH", b)
                if magic != b"PMD1":
                    raise ValueError("not a depth file")
                for i in range(n):
                    lon, lat, cells, at, size = struct.unpack_from("<hhHII", b, 6 + 14 * i)
                    d = zlib.decompress(b[at:at + size], -15)
                    if len(d) != cells * cells:
                        raise ValueError("damaged depth file")
                    native.lib.pm_depth_add(lon, lat, cells, d)
                _lakes()
                _state = True
            except (OSError, ValueError, struct.error, zlib.error):
                _state = False
    return _state


def _lakes():
    """The lakes' depths; without the file only they are missing."""
    try:
        b = shared("lakes.bin").read_bytes()
        magic, n = struct.unpack_from("<4sH", b)
        if magic != b"PML1":
            return
        l = []
        for i in range(n):
            w, no, dx, dy, cols, rows, measured, at_, size = struct.unpack_from("<4f2HBII", b, 6 + 29 * i)
            d = zlib.decompress(b[at_:at_ + size], -15)
            if len(d) != cols * rows:
                return
            l.append((w, no, dx, dy, cols, rows, measured, d))
        for x in l:
            native.lib.pm_lake_add(*x)
    except (OSError, struct.error, zlib.error):
        pass


def lake(lat, lon):
    """Metres of water in one of the guide's lakes, or None. It reaches a few cells over the shore."""
    return native.lib.pm_lake(lat, lon) or None if load() else None


def measured(lat, lon):
    """Whether the lake's bed was measured, not estimated."""
    return bool(load() and native.lib.pm_lake_measured(lat, lon))


def at(lat, lon):
    """Metres, or None where no sea is known."""
    return native.lib.pm_depth(lat, lon) or None if load() else None


def open_sea(lat, lon, cells=3):
    """Water for certain, not the strip where the data reaches over the shore."""
    return bool(load() and native.lib.pm_depth_open(lat, lon, cells))


def fmt(m):
    return f"{m:.1f} m" if m < 10 else f"{round(m)} m" if m < 200 else f"{round(m / 10) * 10} m"
