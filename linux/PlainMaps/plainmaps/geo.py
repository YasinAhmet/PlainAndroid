"""Web-Mercator and distance helpers. "Normalised" coordinates run 0..1 across the world (x east, y south)."""
from math import asin, atan, atan2, ceil, cos, degrees, floor, hypot, log, pi, radians, sin, sinh, sqrt

R = 6371008.8
MAX_LAT = 85.05112878


def mx(lon):
    return (lon + 180.0) / 360.0


def my(lat):
    s = sin(radians(min(MAX_LAT, max(-MAX_LAT, lat))))
    return 0.5 - log((1 + s) / (1 - s)) / (4 * pi)


def lon(x):
    return x * 360.0 - 180.0


def lat(y):
    return degrees(atan(sinh(pi * (1 - 2 * y))))


def dist(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres."""
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * R * asin(sqrt(min(1.0, a)))


def meters_per_unit(la):
    """Metres covered by one unit of normalised x at this latitude."""
    return 2 * pi * R * cos(radians(la))


def tile(la, lo, z):
    n = 1 << z
    return min(n - 1, max(0, floor(mx(lo) * n))), min(n - 1, max(0, floor(my(la) * n)))


# boxes are (west, south, east, north)

def pad(b, meters):
    dla = meters / 111_320.0
    dlo = meters / (111_320.0 * max(0.01, cos(radians((b[1] + b[3]) / 2))))
    return b[0] - dlo, max(-MAX_LAT, b[1] - dla), b[2] + dlo, min(MAX_LAT, b[3] + dla)


def inside(b, la, lo):
    return b[1] <= la <= b[3] and b[0] <= lo <= b[2]


def bbox(points):
    """Of (lat, lon) pairs; None when there are none."""
    ps = list(points)
    if not ps:
        return None
    return min(p[1] for p in ps), min(p[0] for p in ps), max(p[1] for p in ps), max(p[0] for p in ps)


def tile_range(b, z):
    """x0, y0, x1, y1 of the tiles a box touches."""
    x0, y0 = tile(b[3], b[0], z)
    x1, y1 = tile(b[1], b[2], z)
    return x0, y0, x1, y1


def corridor(segs, meters, z):
    """The tiles within [meters] of a trail (lists of (lat, lon, …)): far fewer than those of its whole box."""
    n, out = 1 << z, set()

    def stamp(cx, cy, r):
        for ix in range(floor(cx - r), floor(cx + r) + 1):
            dx = ix - cx if cx < ix else cx - ix - 1 if cx > ix + 1 else 0.0
            if dx <= r and 0 <= ix < n:
                h = sqrt(r * r - dx * dx)
                out.update((ix, iy) for iy in range(max(0, floor(cy - h)), min(n - 1, floor(cy + h)) + 1))

    for s in segs:
        prev = None
        for p in s:
            x, y = mx(p[1]) * n, my(p[0]) * n
            r = meters / (meters_per_unit(p[0]) / n) + 0.3
            steps = 1 if prev is None or abs(x - prev[0]) > n / 2 else max(1, ceil(hypot(x - prev[0], y - prev[1]) / 0.5))
            for k in range(1, steps + 1):
                t = k / steps
                stamp(x if steps == 1 else prev[0] + (x - prev[0]) * t, y if steps == 1 else prev[1] + (y - prev[1]) * t, r)
            prev = x, y
    return out


ALPHABET = "23456789CFGHJMPQRVWX"


def plus_code(la, lo):
    """10-digit Open Location Code (about 14 × 14 m), e.g. "8GGFX2VF+2X"."""
    la = min(90.0 - 0.000125 / 2, max(-90.0, la))
    lo = (lo + 180.0) % 360.0
    a, b = floor(round((la + 90.0) * 8000.0 * 1e6) / 1e6), min(360 * 8000 - 1, floor(round(lo * 8000.0 * 1e6) / 1e6))
    d = []
    for _ in range(5):
        d += [ALPHABET[b % 20], ALPHABET[a % 20]]
        a, b = a // 20, b // 20
    s = "".join(reversed(d))
    return s[:8] + "+" + s[8:]


def bearing(la1, lo1, la2, lo2):
    p1, p2, dl = radians(la1), radians(la2), radians(lo2 - lo1)
    return (degrees(atan2(sin(dl) * cos(p2), cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl))) + 360) % 360


def fmt(m):
    """A distance for people."""
    return f"{round(m / 10) * 10 if m >= 100 else round(m)} m" if m < 995 else f"{m / 1000:.1f} km" if m < 99_950 else f"{round(m / 1000)} km"
