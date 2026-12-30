"""Colours of the map, for the dark and the light theme (indices as in core.c)."""
from array import array

from .osm import CAT_COLORS

ACCENT = 0xE8A447

_DARK = {1: "#22262B", 2: "#14283A", 3: "#24352A", 4: "#1F3024", 5: "#2A322C", 10: "#5A6068", 11: "#3A4048", 12: "#474E57", 13: "#5B636E", 14: "#6E7681",
         15: "#8A8160", 16: "#A08D55", 17: "#B8964E", 20: "#6A7078", 30: "#26C6DA", 31: "#29B6F6", 40: "#26C6DA",
         50: "#15181C", 51: "#F0F0F0", 52: "#B8C0C8", 53: "#101214E0", 54: "#101214", 55: "#C8CED6"}
_LIGHT = {1: "#F4F2EE", 2: "#A9D0E4", 3: "#CDE5C2", 4: "#BBD9AE", 5: "#D3DFCB", 10: "#B3A892", 11: "#FFFFFF", 12: "#FFFFFF", 13: "#FFFFFF", 14: "#FBF0B8",
          15: "#F9DC92", 16: "#F6C56F", 17: "#EFA357", 20: "#8C9096", 30: "#0092A8", 31: "#1577C2", 40: "#00798C",
          50: "#C9C3B8", 51: "#1E2328", 52: "#4B535C", 53: "#FFFFFFE0", 54: "#FFFFFF", 55: "#3A4149"}


# the sea's depth bands: 0–5, 5–10, 10–20, 20–50, 50–100, 100–200, 200–500, 500–1000 m and deeper; then the lines between them
_DARK |= dict(enumerate(("#4793A0", "#3A8298", "#30728D", "#286180", "#215172", "#1B4364", "#163655", "#112A46", "#0D2038", "#FFFFFF30"), 84))
_LIGHT |= dict(enumerate(("#D9F2F3", "#C2E7EE", "#A9DAE8", "#8FCADF", "#76B7D5", "#5EA2C8", "#498BB8", "#3773A4", "#295D8E", "#0B3A5C48"), 84))
# the lakes' bands are finer: 0–2, 2–5, 5–10, 10–20, 20–30, 30–50, 50–100, 100–200, 200–500 m and deeper; the same colour is the same depth as in the sea
_DARK |= dict(enumerate(("#6BB2BA", "#4793A0", "#3A8298", "#30728D", "#286180", "#255A79", "#215172", "#1B4364", "#163655", "#112A46"), 96))
_LIGHT |= dict(enumerate(("#EAF9F8", "#D9F2F3", "#C2E7EE", "#A9DAE8", "#8FCADF", "#83C1DA", "#76B7D5", "#5EA2C8", "#498BB8", "#3773A4"), 96))


def _argb(c):
    v = int(c[1:7], 16)
    return (int(c[7:], 16) if len(c) > 7 else 255) << 24 | v


def _table(d):
    a = array("I", bytes(4 * 106))
    for k, c in d.items():
        a[k] = _argb(c)
    for k, c in CAT_COLORS.items():
        a[60 + k] = 0xFF000000 | c
    return a


_tables = {True: _table(_DARK), False: _table(_LIGHT)}


def colors(dark):
    return _tables[dark]


def sea(dark):
    """The colours of the depth bands."""
    return [_tables[dark][84 + i] & 0xFFFFFF for i in range(9)]


def back(dark):
    """Behind tiles that are not there yet."""
    return (_DARK if dark else _LIGHT)[1]


def hexa(c):
    return f"#{c & 0xFFFFFF:06X}"


def ink(c):
    """Black or white, whichever reads better on this colour."""
    return "#000000" if (c >> 16 & 255) * 299 + (c >> 8 & 255) * 587 + (c & 255) * 114 > 140_000 else "#FFFFFF"
