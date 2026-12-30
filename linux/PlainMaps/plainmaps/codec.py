"""Small blobs in the database: varint-packed shapes and number lists, the same as in the Android app (Bin.kt)."""
from array import array


def _put(out, v):
    v = v << 1 if v >= 0 else (-v << 1) - 1
    while v > 127:
        out.append(v & 127 | 128)
        v >>= 7
    out.append(v)


def _uput(out, v):
    while v > 127:
        out.append(v & 127 | 128)
        v >>= 7
    out.append(v)


def _values(b):
    """All varints of a blob."""
    v = s = 0
    for x in b:
        v |= (x & 127) << s
        if x > 127:
            s += 7
        else:
            yield v
            v = s = 0


def shape(parts):
    """Lines (flat lon, lat arrays), stored as 1e-6° steps."""
    out = bytearray()
    _uput(out, len(parts))
    for p in parts:
        _uput(out, len(p) // 2)
        px = py = 0
        for i in range(0, len(p) - 1, 2):
            x, y = round(p[i] * 1e6), round(p[i + 1] * 1e6)
            _put(out, x - px)
            _put(out, y - py)
            px, py = x, y
    return bytes(out)


def parts(b):
    it = _values(b)
    out = []
    for _ in range(next(it, 0)):
        a, x, y = array("d"), 0, 0
        for _ in range(next(it)):
            v, w = next(it), next(it)
            x += v >> 1 ^ -(v & 1)
            y += w >> 1 ^ -(w & 1)
            a.append(x / 1e6)
            a.append(y / 1e6)
        out.append(a)
    return out


def ints(v):
    out, p = bytearray(), 0
    _uput(out, len(v))
    for x in v:
        _put(out, x - p)
        p = x
    return bytes(out)


def numbers(b):
    it, out, p = _values(b), [], 0
    for _ in range(next(it, 0)):
        v = next(it)
        p += v >> 1 ^ -(v & 1)
        out.append(p)
    return out
