"""Colours of the map, for the dark and the light theme (indices as in core.c)."""
from array import array

from .osm import CAT_COLORS

ACCENT = 0xE8A447

# a dusk rather than a night: nothing near black, so that lines and names need not glare; the topo tiles around the cities are drawn in the same (tiles.py)
_DARK = {1: "#4F5A50", 2: "#3A586D", 3: "#51684F", 4: "#48604A", 5: "#546052", 10: "#7D8780", 11: "#657067", 12: "#737D75", 13: "#838C83", 14: "#939A8E",
         15: "#A59F85", 16: "#B1A581", 17: "#BDAC82", 20: "#8E9791", 30: "#B9C4B6", 31: "#8FB2C6", 40: "#A3BFC0",
         50: "#434D45", 51: "#F6F7F4", 52: "#DADFD9", 53: "#354038D8", 54: "#303A33", 55: "#E2E6E0"}
_LIGHT = {1: "#F4F2EE", 2: "#A9D0E4", 3: "#CDE5C2", 4: "#BBD9AE", 5: "#D3DFCB", 10: "#B3A892", 11: "#FFFFFF", 12: "#FFFFFF", 13: "#FFFFFF", 14: "#FBF0B8",
          15: "#F9DC92", 16: "#F6C56F", 17: "#EFA357", 20: "#8C9096", 30: "#0092A8", 31: "#1577C2", 40: "#00798C",
          50: "#C9C3B8", 51: "#1E2328", 52: "#4B535C", 53: "#FFFFFFE0", 54: "#FFFFFF", 55: "#3A4149"}


# the sea's depth bands: 0–5, 5–10, 10–20, 20–50, 50–100, 100–200, 200–500, 500–1000 m and deeper; then the lines between them
_DARK |= dict(enumerate(("#7BABB1", "#6B9DA8", "#5D8F9E", "#528292", "#497486", "#41667A", "#3A586D", "#344F64", "#2F465B", "#FFFFFF20"), 84))
_LIGHT |= dict(enumerate(("#D9F2F3", "#C2E7EE", "#A9DAE8", "#8FCADF", "#76B7D5", "#5EA2C8", "#498BB8", "#3773A4", "#295D8E", "#0B3A5C48"), 84))
# the lakes' bands are finer: 0–2, 2–5, 5–10, 10–20, 20–30, 30–50, 50–100, 100–200, 200–500 m and deeper; the same colour is the same depth as in the sea
_DARK |= dict(enumerate(("#8DBABD", "#7BABB1", "#6B9DA8", "#5D8F9E", "#528292", "#4E7B8C", "#497486", "#41667A", "#3A586D", "#344F64"), 96))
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
