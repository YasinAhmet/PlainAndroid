"""What the guide's pictures are painted with: solid shapes under a light, instead of flat shapes with an outline.

Every thing on a picture is a surface with a height, a colour and a material, all worked out here from numbers. The light falls on the
slope of that surface, so roundness, scales, folds and wet gleams come out by themselves. Colours are mixed as light (linear), and turned
into ordinary colours at the end. Needs only python3-numpy, python3-cairo and python3-pil.

Canvas  layers of paint            shade  a slope, a colour and a material under the light
sheet   a bent skin (fins)         tube   a round thing along a line (worms, wire, arms)
solid   a swollen outline (leads, meat, shells)"""
from math import ceil, pi
import os

import cairo
import numpy as np
from PIL import Image

W, H, SS = 1200, 560, int(os.environ.get("ART_SS", 2))  # ART_SS=1: quick drafts
F = np.float32


# ---- numbers
def rgb(h):
    """A colour written RRGGBB as light."""
    c = np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4).astype(F)


def step(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def bump(x, w):
    return np.exp(-(x / w) ** 2)


def mix(a, b, t):
    return a + (b - a) * t


def blend(c, col, t):
    """[c] turned towards the colour [col] by [t]."""
    return c + (col - c) * np.clip(t, 0, 1)[..., None]


def pchip(x, y):
    """A smooth curve through points that never swings beyond them."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) == 2:
        return lambda q: np.interp(q, x, y)
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    m = np.zeros_like(y)
    w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    ok = d[:-1] * d[1:] > 0
    m[1:-1][ok] = (w1 + w2)[ok] / (w1[ok] / d[:-1][ok] + w2[ok] / d[1:][ok])

    def end(h0, h1, d0, d1):
        q = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
        return 0 if q * d0 <= 0 else 3 * d0 if d0 * d1 <= 0 and abs(q) > 3 * abs(d0) else q
    m[0], m[-1] = end(h[0], h[1], d[0], d[1]), end(h[-1], h[-2], d[-1], d[-2])

    def f(q):
        q = np.asarray(q)
        i = np.clip(np.searchsorted(x, q, side="right") - 1, 0, len(x) - 2)
        t = np.clip((q - x[i]) / h[i], 0, 1)
        return ((1 + 2 * t) * (1 - t) ** 2 * y[i] + t * (1 - t) ** 2 * h[i] * m[i] + t * t * (3 - 2 * t) * y[i + 1] + t * t * (t - 1) * h[i] * m[i + 1])
    return f


def curve(pts, n=200):
    """A soft line through [pts] (Catmull–Rom), its points evenly apart."""
    p = np.array(pts, float)
    if len(p) == 2:
        return p[0] + (p[1] - p[0]) * np.linspace(0, 1, n)[:, None]
    q = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    t = np.linspace(0, 1, 40, endpoint=False)[:, None]
    out = [.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3) for a, b, c, d in zip(q, q[1:], q[2:], q[3:])]
    return even(np.vstack(out + [p[-1:]]), n)


def even(p, n):
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    return np.stack([np.interp(np.linspace(0, s[-1], n), s, p[:, i]) for i in range(2)], 1)


def path_points(d, n=300):
    """The points of an SVG path of M, L, C, Q, A-less commands (absolute, or relative in small letters)."""
    import re
    tok = re.findall(r"[MLCQSTZmlcqstz]|-?\d*\.?\d+", d)
    i, at, start, cmd, out, last = 0, np.zeros(2), np.zeros(2), "", [], None

    def take(k):
        nonlocal i
        v = np.array([float(q) for q in tok[i:i + 2 * k]]).reshape(k, 2)
        i += 2 * k
        return v
    while i < len(tok):
        if tok[i].isalpha():
            cmd = tok[i]; i += 1
        rel, c = cmd.islower(), cmd.upper()
        if c == "Z":
            out.append(start.copy()); at = start; continue
        v = take({"M": 1, "L": 1, "C": 3, "Q": 2, "S": 2, "T": 1}[c]) + (at if rel else 0)
        t = np.linspace(0, 1, 41)[1:, None]
        if c == "M":
            start = v[0]; out.append(v[0]); cmd = "l" if rel else "L"
        elif c == "L":
            out += list(at + (v[0] - at) * np.linspace(0, 1, 12)[1:, None])
        else:
            if c == "S":
                v = np.vstack([2 * at - last if last is not None else at, v])
            if c == "T":
                v = np.vstack([2 * at - last if last is not None else at, v])
            if c in "CS":
                a, b, e = v
                out += list(at * (1 - t) ** 3 + 3 * a * t * (1 - t) ** 2 + 3 * b * t * t * (1 - t) + e * t ** 3); last = b
            else:
                a, e = v
                out += list(at * (1 - t) ** 2 + 2 * a * t * (1 - t) + e * t * t); last = a
        at = v[-1]
    return even(np.array(out), n) if n else np.array(out)


def rnd(*k):
    """A steady random number 0..1 for whole numbers."""
    s = np.zeros_like(np.asarray(k[0], float)) + .137
    for q, m in zip(k, (127.1, 311.7, 74.7, 269.5)):
        s = s + np.asarray(q, float) * m
    s = np.sin(s) * 43758.5453
    return (s - np.floor(s)).astype(F)


def noise(shape, cell, seed=1, octaves=4, stretch=1., rough=.5):
    """Cloudy randomness about 0 (spread 1), its largest clouds [cell] pixels wide, [stretch] times longer along x."""
    r = np.random.default_rng(seed)
    h, w = shape
    out, amp, tot = np.zeros(shape, F), 1., 0.
    for _ in range(octaves):
        cy, cx = max(cell, 1.), max(cell * stretch, 1.)
        gh, gw = max(4, ceil(h / cy) + 3), max(4, ceil(w / cx) + 3)
        g = Image.fromarray(r.standard_normal((gh, gw)).astype(F))
        ox, oy = r.random() , r.random()
        out += amp * np.asarray(g.resize((w, h), Image.BICUBIC, (ox, oy, min(gw, ox + w / cx), min(gh, oy + h / cy))), F)
        tot += amp * amp
        cell, amp = cell / 2, amp * rough
        if cell < 1:
            break
    return out / max(float(out.std()), 1e-6)


def blur(a, s):
    """Three running means one after another: a soft blur of [s] pixels."""
    if s < .3:
        return a
    r = max(1, int(round(s * 1.0)))
    for ax in (0, 1):
        for _ in range(3):
            p = [(0, 0)] * a.ndim
            p[ax] = (r + 1, r)
            c = np.cumsum(np.pad(a, p, mode="edge"), axis=ax, dtype=np.float64)
            hi, lo = [slice(None)] * a.ndim, [slice(None)] * a.ndim
            hi[ax], lo[ax] = slice(2 * r + 1, None), slice(None, -2 * r - 1)
            a = ((c[tuple(hi)] - c[tuple(lo)]) / (2 * r + 1)).astype(F)
    return a


def grow(a, shape):
    return np.asarray(Image.fromarray(a.astype(F)).resize((shape[1], shape[0]), Image.BILINEAR), F)


def swell(m):
    """The height of a shape blown up like a cushion: on a strip it is exactly a round bar."""
    h, w = m.shape
    f, k = None, max(1, 2 ** int(np.log2(max(1, max(h, w) / 24))))
    while k >= 2 or f is None:
        k = max(k, 1)
        s = (max(4, h // k), max(4, w // k))
        q = np.asarray(Image.fromarray(m.astype(F)).resize((s[1], s[0]), Image.BOX), F)
        q = np.pad(np.where(q > .5, 1, 0).astype(F), 1)
        g = np.zeros_like(q) if f is None else np.pad(grow(f, s), 1)
        g *= q
        for _ in range(260 if f is None else 90):
            n = np.zeros_like(g)
            n[1:-1, 1:-1] = (g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]) * .25 + .5 * (k * k) * .5
            g = n * q
        f = g[1:-1, 1:-1]
        k //= 2
    f = blur(grow(f, m.shape), 1.2)
    return np.sqrt(np.maximum(f, 0) * 2)


def slope(z, k=1.):
    """The way a surface of heights faces: x right, y down, z to us. One pixel of [z] is as long as one pixel of the grid."""
    gy, gx = np.gradient(z)
    n = 1 / np.sqrt((gx * k) ** 2 + (gy * k) ** 2 + 1)
    return -gx * k * n, -gy * k * n, n


# ---- the light
def unit(*v):
    v = np.array(v, float)
    return v / np.linalg.norm(v)


KEY, FILL = unit(-.42, -.78, .62), unit(.75, .25, .55)
HALF = unit(*(KEY + np.array([0, 0, 1])))


def room(rx, ry, rz, side=0.):
    """What a mirror sees: a bright window above, a dimmer one to the left, a dark band at the level of the eye, a pale floor."""
    e = -ry
    s = .16 + .30 * step(e, -.15, .5) + 1.25 * step(e, .34, .52) * (1 - step(e, .80, .95)) * (.55 + .45 * step(-rx, -.5, .3))
    s = s + .55 * step(-rx, .45, .7) * step(e, -.35, -.1) * (1 - step(e, .1, .32))
    if side:  # a tall lamp to the left, for wire and metal
        s = s + side * step(-rx, .30, .55) * (1 - step(-rx, .80, .97)) * step(e, -.8, -.4) * (1 - step(e, .3, .5)) + side * .35 * step(rx, .6, .8) * (1 - step(rx, .9, 1.))
    s = s + .34 * step(-e, .25, .8) - .10 * bump(e + .12, .16)
    return s


class Mat:
    """[gloss]: how strong a gleam, [tight]: how small. [metal]: how much of a mirror. [soft]: light creeping round and through."""

    def __init__(self, gloss=.35, tight=50., metal=0., soft=.35, sheen=.12, tint=.6, deep=1., side=0.):
        self.gloss, self.tight, self.metal, self.soft, self.sheen, self.tint, self.deep, self.side = gloss, tight, metal, soft, sheen, tint, deep, side


def shade(n, c, m, ao=None, metal=None, gloss=None, glow=0., lift=0.):
    """Light on a surface that faces [n] and has the colour [c]."""
    nx, ny, nz = n
    metal = m.metal if metal is None else metal
    gloss = m.gloss if gloss is None else gloss
    d = nx * KEY[0] + ny * KEY[1] + nz * KEY[2]
    k = np.clip((d + m.soft) / (1 + m.soft), 0, 1) ** (1 + .25 * m.deep)
    fill = np.clip(nx * FILL[0] + ny * FILL[1] + nz * FILL[2], 0, 1)
    sky = .5 - .5 * ny
    lit = np.stack([k * 1.02 + fill * .13 + mix(.21, .20, sky), k * 1.0 + fill * .135 + mix(.195, .235, sky), k * .96 + fill * .15 + mix(.175, .275, sky)], -1)
    if ao is not None:
        lit = lit * ao[..., None]
    out = c * lit
    # light that has gone through a little skin comes out warmer
    if m.soft > .3:
        w = np.clip(.35 - np.abs(d), 0, 1) * (m.soft - .3) * 1.2
        out = out + c * np.array([.55, .22, .12], F) * w[..., None]
    fres = (1 - np.clip(nz, 0, 1)) ** 4
    rx, ry, rz = 2 * nz * nx, 2 * nz * ny, 2 * nz * nz - 1
    r = room(rx, ry - lift, rz, m.side)
    if ao is not None:
        r = r * ao
    if np.any(metal):
        top = c / np.maximum(c.max(-1, keepdims=True), .02)
        t = mix(np.ones(3, F), top, m.tint) * r[..., None] * (.45 + .75 * c.mean(-1, keepdims=True) ** .6)
        mm = metal[..., None] if np.ndim(metal) else metal
        out = out * (1 - .82 * mm) + t * mm
    h = np.clip(nx * HALF[0] + ny * HALF[1] + nz * HALF[2], 0, 1)
    s = gloss * (h ** m.tight) * 1.15 + gloss * .16 * h ** (m.tight * .22) * .5
    if ao is not None:
        s = s * ao ** 2
    out = out + s[..., None] * np.array([1, .99, .96], F)
    out = out + (m.sheen * fres * (.25 + r))[..., None]
    return out + glow


# ---- paint
class Canvas:
    def __init__(self, w=W, h=H, ss=SS):
        self.w, self.h, self.ss = w, h, ss
        self.c, self.a = np.zeros((h * ss, w * ss, 3), F), np.zeros((h * ss, w * ss), F)

    def cut(self, x0, y0, x1, y1):
        """The part of the canvas between two corners (plate units)."""
        s = self.ss
        return np.s_[max(0, int(y0 * s)):max(0, min(self.h * s, int(ceil(y1 * s)))), max(0, int(x0 * s)):max(0, min(self.w * s, int(ceil(x1 * s))))]

    def at(self, b):
        """Where the pixels of a part lie on the plate."""
        ys, xs = np.mgrid[b[0], b[1]]
        return (xs.astype(F) + .5) / self.ss, (ys.astype(F) + .5) / self.ss

    def over(self, b, c, a, multiply=False):
        """Paints colour [c] with cover [a] over the part [b]."""
        a = np.clip(a, 0, 1)
        self.c[b] = self.c[b] * (1 - a[..., None]) + c * a[..., None]
        self.a[b] = self.a[b] + a * (1 - self.a[b])

    def under(self, b, c, a):
        a = np.clip(a, 0, 1) * (1 - self.a[b])
        self.c[b] += c * a[..., None]
        self.a[b] += a

    def shadow(self, b, a, dx=2., dy=4., soft=4., dark=.45, ground=0.):
        """The shadow a layer throws on what is painted already; with [ground], a little on the empty plate too."""
        s, g = self.ss, int((soft * 3 + max(abs(dx), abs(dy))) * self.ss) + 2
        y0, y1, x0, x1 = b[0].start, b[0].stop, b[1].start, b[1].stop
        Y0, Y1, X0, X1 = max(0, y0 - g), min(self.h * s, y1 + g), max(0, x0 - g), min(self.w * s, x1 + g)
        if Y1 <= Y0 or X1 <= X0:  # wholly off the plate
            return
        m = np.zeros((Y1 - Y0, X1 - X0), F)
        oy, ox = y0 - Y0 + int(dy * s), x0 - X0 + int(dx * s)
        q = a[max(0, -oy):, max(0, -ox):]
        oy, ox = max(0, oy), max(0, ox)
        q = q[:m.shape[0] - oy, :m.shape[1] - ox]
        m[oy:oy + q.shape[0], ox:ox + q.shape[1]] = q
        m = blur(m, soft * s * .6)
        B = np.s_[Y0:Y1, X0:X1]
        self.c[B] *= (1 - dark * m)[..., None]
        if ground:
            self.under(B, np.zeros(3, F) + .012, m * ground)

    def image(self):
        a = np.maximum(self.a, 1e-4)[..., None]
        c = self.c / a
        c = np.where(c > .72, .72 + (1 - np.exp(-(c - .72) / .30)) * .28, c)  # bright spots roll off instead of clipping
        c = np.clip(c, 0, 1)
        c = np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)
        o = np.concatenate([c, np.clip(self.a, 0, 1)[..., None]], -1)
        im = Image.fromarray((np.concatenate([o[..., :3] * o[..., 3:], o[..., 3:]], -1) * 255 + .5).astype(np.uint8), "RGBa")
        return im.resize((self.w, self.h), Image.LANCZOS).convert("RGBA")

    def paste(self, im, x=0, y=0):
        """Another picture of the guide, on top."""
        s = self.ss
        im = im.convert("RGBA").resize((im.width * s, im.height * s), Image.LANCZOS)
        q = np.asarray(im, F) / 255
        b = np.s_[int(y * s):int(y * s) + q.shape[0], int(x * s):int(x * s) + q.shape[1]]
        k = q[..., :3]
        self.over(b, np.where(k <= .04045, k / 12.92, ((k + .055) / 1.055) ** 2.4).astype(F), q[..., 3])


def mask(cv, draw, pad=6):
    """What a cairo drawing covers: the part of the canvas and its cover there."""
    s = cv.ss
    sf = cairo.ImageSurface(cairo.FORMAT_A8, cv.w * s, cv.h * s)
    c = cairo.Context(sf)
    c.scale(s, s); c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    draw(c)
    sf.flush()
    m = np.ndarray((cv.h * s, sf.get_stride()), np.uint8, sf.get_data())[:, :cv.w * s]
    ys, xs = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0))
    if not len(ys):
        return np.s_[0:1, 0:1], np.zeros((1, 1), F)
    p = pad * s
    b = np.s_[max(0, ys[0] - p):min(cv.h * s, ys[-1] + p), max(0, xs[0] - p):min(cv.w * s, xs[-1] + p)]
    return b, m[b].astype(F) / 255


def outline(p):
    def f(c):
        c.new_path()
        for q in p:
            c.line_to(*q)
        c.close_path(); c.fill()
    return f


def away(X, Y, pts):
    """Distance from a line of points, how far along it (0..1), and on which side (left of its way is minus)."""
    p = np.asarray(pts, float)
    d2, t, side = np.full(X.shape, 1e12, F), np.zeros(X.shape, F), np.zeros(X.shape, F)
    L = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    for i in range(len(p) - 1):
        (x0, y0), (x1, y1) = p[i], p[i + 1]
        dx, dy = x1 - x0, y1 - y0
        l2 = dx * dx + dy * dy
        if l2 < 1e-9:
            continue
        k = np.clip(((X - x0) * dx + (Y - y0) * dy) / l2, 0, 1)
        ex, ey = X - x0 - k * dx, Y - y0 - k * dy
        q = ex * ex + ey * ey
        m = q < d2
        d2 = np.where(m, q, d2)
        t = np.where(m, (L[i] + k * (L[i + 1] - L[i])) / L[-1], t)
        side = np.where(m, np.sign(dx * (Y - y0) - dy * (X - x0)), side)
    return np.sqrt(d2), t, -side


def splat(cv, x, y, vals, a):
    """Brings a bent sheet onto the canvas: every place of the sheet drops its colour where it lies."""
    s = cv.ss
    xi, yi = np.floor(x * s).astype(np.int64), np.floor(y * s).astype(np.int64)
    x0, y0 = max(0, int(xi.min()) - 1), max(0, int(yi.min()) - 1)
    x1, y1 = min(cv.w * s, int(xi.max()) + 2), min(cv.h * s, int(yi.max()) + 2)
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    ok = (xi >= x0) & (xi < x1) & (yi >= y0) & (yi < y1)
    idx = ((yi - y0) * w + (xi - x0))[ok]
    n = np.bincount(idx, minlength=w * h).reshape(h, w).astype(F)
    al = a[ok]
    q = np.bincount(idx, al, w * h).reshape(h, w).astype(F)
    out = np.stack([np.bincount(idx, vals[..., i][ok] * al, w * h).reshape(h, w) for i in range(3)], -1).astype(F)
    # pixels no grain fell on take after their neighbours
    hole = n == 0
    if hole.any():
        def spread(z):
            p = np.pad(z, [(1, 1), (1, 1)] + [(0, 0)] * (z.ndim - 2))
            return p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
        k = spread(n > 0) if False else spread((n > 0).astype(F))
        fill = hole & (k >= 3)
        n2 = np.where(fill, spread(n), n)
        q = np.where(fill, spread(q), q)
        out = np.where(fill[..., None], spread(out), out)
        n = n2
    b = np.s_[y0:y1, x0:x1]
    return b, out / np.maximum(q, 1e-5)[..., None], q / np.maximum(n, 1)


def sheet_grid(ns, nt):
    s, t = np.meshgrid(np.linspace(0, 1, ns, dtype=F), np.linspace(0, 1, nt, dtype=F), indexing="ij")
    return s, t


def sheet_slope(x, y, z):
    """The way a bent sheet faces, from where its grid lies and its height (plate units)."""
    xs, xt = np.gradient(x); ys, yt = np.gradient(y); zs, zt = np.gradient(z)
    nx, ny, nz = ys * zt - zs * yt, zs * xt - xs * zt, xs * yt - ys * xt
    k = np.where(nz < 0, -1, 1) / np.maximum(np.sqrt(nx * nx + ny * ny + nz * nz), 1e-9)
    return (nx * k).astype(F), (ny * k).astype(F), np.abs(nz * k).astype(F)


def tube(cv, pts, r, skin, mat, shadow=.4, ground=0., flat=1., caps=True, soft=3., fade=None):
    """A round thing along the line [pts]; [r]: its half width (a number or by part of the way). [skin](s, a, length, r) gives the colour and
    the fine height on it, for the way along (0..1) and across (-1..1)."""
    p = np.asarray(pts, float)
    L = float(np.hypot(*np.diff(p, axis=0).T).sum())
    rr = r if callable(r) else (lambda q: np.zeros_like(q) + r)
    R = float(np.max(rr(np.linspace(0, 1, 60))))
    ns, na = int(max(60, min(6000, L * cv.ss * 2.0))), int(max(14, R * 2 * cv.ss * 2.2))
    p = even(p, ns)
    d = np.gradient(p, axis=0)
    d = np.stack([np.convolve(np.pad(d[:, i], 4, mode="edge"), np.ones(9) / 9, "valid") for i in (0, 1)], 1)
    d /= np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-6)[:, None]
    nrm = np.stack([-d[:, 1], d[:, 0]], 1)
    s = np.linspace(0, 1, ns)
    w = rr(s) * np.ones(ns)
    if caps:  # round ends
        e = np.minimum(s, 1 - s) * L
        w = w * np.sqrt(np.clip(1 - np.clip(1 - e / np.maximum(w, .1), 0, 1) ** 2, 0, 1))
    a = np.linspace(-1, 1, na)
    S, A = np.meshgrid(s.astype(F), a.astype(F), indexing="ij")
    wd = w[:, None].astype(F)
    x, y = p[:, 0:1] + nrm[:, 0:1] * w[:, None] * a, p[:, 1:2] + nrm[:, 1:2] * w[:, None] * a
    c, h = skin(S, A, L, wd)
    c = np.broadcast_to(c, S.shape + (3,)).astype(F)
    # the slope of the round, tilted by the fine height
    ds, da = L / (ns - 1), np.maximum(wd * 2 / (na - 1), 1e-3)
    if np.ndim(h):
        hs, ha = np.gradient(h.astype(F))
        hs, ha = np.clip(hs / ds, -2, 2), np.clip(ha / da, -2, 2)
    else:
        hs = ha = np.zeros_like(S)
    dw = np.gradient(w)[:, None] / ds
    up = np.sqrt(np.clip(1 - (A * .985) ** 2, 0, 1))
    side = A * flat
    u, v = side - ha * up, -hs - dw * up * .8
    nx, ny = nrm[:, 0:1] * u + d[:, 0:1] * v, nrm[:, 1:2] * u + d[:, 1:2] * v
    k = 1 / np.sqrt(nx * nx + ny * ny + up * up + 1e-6)
    n = (nx * k).astype(F), (ny * k).astype(F), (up * k).astype(F)
    ao = np.clip(.72 + .28 * up, 0, 1)
    col = shade(n, c, mat, ao)
    al = np.clip((1 - np.abs(A)) * wd * cv.ss * 1.1 + .15, 0, 1)
    if fade is not None:
        al = al * fade(S)
    b, col, al = splat(cv, x, y, col, al)
    if shadow:
        cv.shadow(b, al, 1.2 + R * .12, 2.5 + R * .22, soft, shadow, ground)
    cv.over(b, col, al)
    return b, al


def solid(cv, draw, skin, mat, fat=1., cap=None, shadow=.4, ground=0., soft=4., rim=1., clip=None, ss_h=1., pad=6):
    """A shape blown up from its outline. [draw]: a cairo drawing, or the outline's points. [cap]: how high it may rise (flat things).
    [skin](X, Y, z) gives colour, fine height and, if wanted, more for shade()."""
    b, m = mask(cv, draw if callable(draw) else outline(draw), pad)
    if clip is not None:
        m = m * clip[b]
    X, Y = cv.at(b)
    z = swell(m) * fat / cv.ss
    if cap:
        z = z / np.sqrt(1 + (z / cap) ** 2)
    r = skin(X, Y, z)
    c, h, more = r if len(r) == 3 else (*r, {})
    n = slope((z + h) * cv.ss * 1.0)
    ao = np.clip(.62 + .38 * n[2] ** .5, 0, 1) if rim else None
    if "ao" in more:
        ao = more.pop("ao") * (1 if ao is None else ao)
    col = shade(n, np.broadcast_to(c, X.shape + (3,)).astype(F), mat, ao, **more)
    if shadow:
        cv.shadow(b, m, 2, 4, soft, shadow, ground)
    cv.over(b, col, m)
    return b, m


def plain(col, spread=.06, cell=9., rough=0., seed=3):
    """A skin of one colour, a little uneven."""
    k = rgb(col) if isinstance(col, str) else col

    def f(X, Y, z):
        q = noise(X.shape, cell * 2, seed)
        return k * (1 + spread * q)[..., None], rough * q
    return f


def even_skin(col, spread=.05, seed=2, rough=0., cell=8.):
    k = rgb(col) if isinstance(col, str) else col

    def f(S, A, L, R):
        q = noise(S.shape, cell * 4, seed)
        return k * (1 + spread * q)[..., None], rough * q
    return f


STEEL = Mat(.9, 90, 1., .1, .3, .5, side=1.)
