#!/usr/bin/env python3
"""Draws how each bait goes on the hook, the lures and the rigs into shared/maps/fish/b_<id>.webp, and the marks on them (fish/baits.json).

  build_bait_art.py [ID…]

Everything is built of solid things under one light (artkit.py): wire bent into hooks, worms with rings, wet meat, painted metal. No photo
or other picture is used. Live and dead fish and the squid are the guide's own (build_fish_art.py, run it first). On a clear ground of
1200 × 560, like the fish. Needs python3-cairo, python3-numpy and python3-pil. ART_SS=1 draws quick drafts, ART_JOBS sets how many at once."""
from math import cos, pi, radians, sin
from multiprocessing import Pool
from pathlib import Path
import json
import os
import sys

import cairo
import numpy as np
from PIL import Image

import artkit as kit
from artkit import SS, STEEL, Canvas, Mat, blend, bump, noise, rgb, rnd, shade, step
from fish_species import cup, freckles
from fishdraw import ball

OUT = Path(__file__).resolve().parent.parent / "fish"
W, H = 1200, 560
WET, MATT, SKIN = Mat(.6, 55, 0, .6, .2), Mat(.12, 20, 0, .4, .06), Mat(.42, 40, 0, .5, .16)
PAINT, FOIL, GLASS = Mat(.85, 110, .10, .35, .35), Mat(.8, 90, .72, .25, .35, .7), Mat(.95, 140, 0, .9, .5)
LEADM, BRASS, DARK = Mat(.35, 30, .55, .3, .15, .3), Mat(.9, 90, .95, .2, .3, .95), Mat(.7, 70, .75, .2, .3, .4)


# ---- placing things
class At:
    """A place on the plate with its own size and turn: [at](points) puts a thing's own points there, [of](X, Y) goes back."""

    def __init__(self, x=0, y=0, k=1., rot=0., flip=False):
        self.x, self.y, self.k, self.c, self.s, self.f = x, y, k, cos(radians(rot)), sin(radians(rot)), -1 if flip else 1

    def __call__(self, p):
        p = np.asarray(p, float)
        a, b = p[..., 0] * self.k * self.f, p[..., 1] * self.k
        return np.stack([self.x + a * self.c - b * self.s, self.y + a * self.s + b * self.c], -1)

    def of(self, X, Y):
        a, b = X - self.x, Y - self.y
        return (a * self.c + b * self.s) / self.k * self.f, (b * self.c - a * self.s) / self.k

    def path(self, d, n=300):
        return self(kit.path_points(d, n))

    def at(self, x, y):
        q = self((x, y))
        return float(q[0]), float(q[1])


HERE = At()


def arc(cx, cy, r, a0, a1, n=40):
    a = np.radians(np.linspace(a0, a1, n))
    return np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], 1)


def join(*p):
    return kit.even(np.vstack([np.asarray(q, float) for q in p]), 500)


def torn(d, amp=3., seed=1, long=9):
    """An outline with the uneven edge of something torn or cut by hand."""
    p = kit.even(kit.path_points(d, 700) if isinstance(d, str) else d, 700)
    t = np.gradient(p, axis=0)
    t /= np.maximum(np.hypot(t[:, 0], t[:, 1]), 1e-6)[:, None]
    r, a = np.random.default_rng(seed), np.arange(700) / 700 * 2 * pi
    q = sum(r.normal(0, 1) / (1 + (i / long) ** 2) * np.sin(i * a + r.uniform(0, 6.3)) for i in range(3, long * 4)) / long ** .5
    return p + np.stack([-t[:, 1], t[:, 0]], 1) * (q * amp)[:, None]


# ---- skins
def hide(a, b, y0, y1, cell=30, wob=.18, fine=.25, rough=.3, spots=None, seed=1, axis=None, tone=.05):
    """From colour [a] at y0 to [b] at y1, uneven; [spots]: (colour, how many, smallest, largest, cover)."""
    def f(X, Y, z):
        n, g = noise(X.shape, cell * SS, seed, 5), noise(X.shape, 5 * SS, seed + 7, 3)
        v = Y if axis is None else axis(X, Y)
        c = blend(np.broadcast_to(rgb(a), X.shape + (3,)), rgb(b), step((v - y0) / (y1 - y0) + wob * n, 0, 1))
        for s in ([spots] if spots and isinstance(spots[0], str) else spots or []):
            c = blend(c, rgb(s[0]), freckles(X, Y, s[1], s[2], s[3], seed + 3) * s[4])
        return c * (1 + tone * n + .03 * g)[..., None], rough * n + fine * g
    return f


def metal(col="C9D2D8", rough=.06, seed=2, long=6.):
    def f(X, Y, z):
        n = noise(X.shape, 3 * SS, seed, 3, long)
        m = noise(X.shape, 34 * SS, seed + 1, 4)
        return rgb(col) * (1 + .05 * n + .06 * m)[..., None], rough * n
    return f


def wire_skin(col="AEB8BF", seed=3):
    k = rgb(col)

    def f(S, A, L, R):
        n = noise(S.shape, 5 * SS, seed, 3, .3)
        return k * (1 + .03 * n)[..., None], .008 * n
    return f


def strokes(cv, lines, w, col, mat=SKIN, cap=None, shadow=.25, taper=True, soft=2., tone=.10):
    """Many thin things at once (bristles, legs, threads, feathers): each a list of points."""
    def draw(c):
        for q in lines:
            q = np.asarray(q, float)
            m = len(q)
            for i in range(m - 1):
                c.set_line_width(max(.5, w * (1 - .75 * i / (m - 1)) if taper else w))
                c.move_to(*q[i]); c.line_to(*q[i + 1]); c.stroke()
    k = rgb(col)
    return kit.solid(cv, draw, lambda X, Y, z: (k * (1 + tone * noise(X.shape, 9 * SS, 4, 3))[..., None], 0.), mat, 1., cap, shadow, soft=soft, pad=4)


# ---- tackle
def line(cv, pts, w=2.1, col="6FA0C2", soft=3.):
    """Fishing line: clear, with a glint along it."""
    kit.tube(cv, kit.curve(pts, 400) if len(pts) > 2 else pts, w, kit.even_skin(col, .03), Mat(.9, 70, .15, .9, .5), .22, soft=soft, caps=False)


def knot(cv, x, y, r=4.4, turns=5, col="5E90B4"):
    """A few tight turns of line above an eye."""
    for i in range(turns):
        yy = y - i * r * .82
        kit.tube(cv, kit.curve([(x - r, yy + 1.2), (x, yy + 1.8), (x + r, yy - .8)], 40), r * .46, kit.even_skin(col), Mat(.8, 60, .1, .8, .4), .3, soft=1)


def ring(cv, x, y, r=9, w=2.6, col="8D979E", gap=0):
    kit.tube(cv, arc(x, y, r, gap, 360, 90), w, wire_skin(col), STEEL, .3, soft=2, caps=False)


def hook(cv, x, y, k=1., parts="lsbp", rot=0., thick=6.4, col="AEB8BF"):
    """A hook with its eye at x, y, the point up on the right. parts: l(ine), s(hank with the eye), b(end), p(oint)."""
    L, r, at = 250, 68, At(x, y, k, rot)
    w = max(1.7, thick * k)
    if "l" in parts:
        line(cv, at([(0, -14), (0, -14 - 700 / k)]), 2.1)
    wire = join([(0, 4), (0, L)], arc(r, L, r, 180, 0), [(2 * r, L), (2 * r, L - 104)])
    n = np.hypot(*np.diff(wire, axis=0).T).sum()
    a, b = (L - 4) / n, (L - 4 + pi * r) / n
    span = {"s": (0, a), "b": (a, b), "p": (b, 1)}
    use = [q for q in "sbp" if q in parts]
    if use:
        lo, hi = span[use[0]][0], span[use[-1]][1]
        P = at(wire[int(lo * 499):int(hi * 499) + 1])
        tip = hi == 1

        def wide(q):
            g = lo + (hi - lo) * q
            t = np.clip((1 - g) * n / 62, 0, 1) if tip else 1
            return w * (.04 + .96 * t ** .75) * (1 + .10 * np.exp(-((g - (a + b) / 2) / (b - a) / .5) ** 2))
        kit.tube(cv, P, wide, wire_skin(col), STEEL, .42, soft=4, caps=False)
        if tip:  # the barb, cut up out of the wire
            q = at([(2 * r - 3, L - 74), (2 * r - 11, L - 66), (2 * r - 23, L - 52), (2 * r - 13, L - 55), (2 * r - 2, L - 52)])
            kit.solid(cv, q, metal(col), STEEL, .8, shadow=.2, soft=1.5, pad=3)
    if "s" in parts:
        q = at((0, -13))
        ring(cv, q[0], q[1], 12 * k, max(1.5, 4.6 * k), col)
        if "l" in parts:
            kn = at((0, -27)); knot(cv, kn[0], kn[1], max(2.6, 4.6 * k ** .5))


def hole(cv, x, y, r=9., col="3A1A14", a=.55):
    """The dimple where a hook goes in or comes out."""
    b = cv.cut(x - r * 2.4, y - r * 2.4, x + r * 2.4, y + r * 2.4)
    X, Y = cv.at(b)
    d = np.hypot(X - x, (Y - y) * 1.25)
    t = np.clip(a * bump(d, r) , 0, 1)[..., None] * (cv.a[b] > .5)[..., None]
    cv.c[b] = cv.c[b] * (1 - t) + rgb(col) * t


def treble(cv, x, y, k=1., rot=0.):
    at = At(x, y, k, rot)
    for q in (-1, 1, 0):
        p = np.vstack([[(0, 40), (0, 52)], arc(q * 23, 58, 23, 180 if q > 0 else 0, 0 if q > 0 else 180, 24)[:, :], [(q * 46, 40)]]) if q else np.array([(0, 40), (0, 70), (1, 88), (5, 92), (8, 82), (8, 72)], float)
        if q:
            p[2:-1, 1] = 58 + np.abs(p[2:-1, 1] - 58) * 1.15
        P = at(kit.even(p, 120))
        kit.tube(cv, P, lambda g: 3.5 * k * (.05 + .95 * np.clip((1 - g) * 6, 0, 1) ** .8), wire_skin("8E989F"), STEEL, .3, soft=2.5, caps=False)
        if q:
            kit.solid(cv, at([(q * 45, 56), (q * 40, 60), (q * 33, 68), (q * 39, 66), (q * 45, 65)]), metal("8E989F"), STEEL, .8, shadow=0, pad=3)
    kit.tube(cv, at([(0, 6), (0, 60)]), 4.4 * k, wire_skin("8E989F"), STEEL, .35, soft=2.5)
    q = at((0, 0)); ring(cv, q[0], q[1], 8 * k, 2.7 * k, "8E989F")


def swivel(cv, x, y, rot=0., k=1.):
    at = At(x, y, k, rot)
    for s in (-1, 1):
        q = at((0, s * 18)); ring(cv, q[0], q[1], 8 * k, 2.5 * k)

    def skin(X, Y, z):
        a, b = at.of(X, Y)
        return rgb("D8AC4C") * (1 + .05 * noise(X.shape, 6 * SS, 3))[..., None], -1.2 * bump(np.abs(b) - 6, 1.2)
    kit.solid(cv, at.path("M-6,-12 C-10,-8 -10,8 -6,12 L6,12 C10,8 10,-8 6,-12 Z"), skin, BRASS, 1., soft=2.5)


def bead(cv, x, y, r, col="D42A22"):
    def draw(c):
        c.arc(x, y, r, 0, 7); c.fill()
    kit.solid(cv, draw, kit.plain(col, .03), Mat(1., 90, .05, .6, .4), 1., soft=2.5)
    hole(cv, x - r * .92, y, r * .3, "200604", .8); hole(cv, x + r * .92, y, r * .3, "200604", .8)


def lead(cv, x, y, k=1., rot=0.):
    at = At(x, y, k, rot)
    q = at((0, -48)); ring(cv, q[0], q[1], 8 * k, 2.6 * k)

    def skin(X, Y, z):
        n, d = noise(X.shape, 12 * SS, 5, 5), freckles(X, Y, int(40 * k), 1., 3.2, 6)
        return rgb("7C868D") * (1 + .10 * n - .30 * d)[..., None], .30 * n - .9 * d
    kit.solid(cv, at.path("M-8,-38 C-26,0 -26,38 0,46 C26,38 26,0 8,-38 Z"), skin, LEADM, 1., soft=5)


def water(cv, y, x0=0, x1=W, deep=250, level=.34):
    """The surface of the water, and the light in it fading downwards."""
    b = cv.cut(x0, y - 18, x1, min(H, y + deep))
    X, Y = cv.at(b)
    n = noise(X.shape, 40 * SS, 4, 4, 4)
    top = y + 6 * np.sin(X / 38) + 2.6 * np.sin(X / 13 + 1) + 1.2 * n
    d = Y - top
    side = step(X, x0, x0 + 60 * (x0 > 0) + 1) * (1 - step(X, x1 - 60 * (x1 < W) - 1, x1))
    rays = noise(X.shape, 70 * SS, 9, 3, 5)
    a = np.clip(d / 1.5 + .5, 0, 1) * (1 - step(d, deep * .25, deep * .98)) * (level + .022 * rays)
    c = blend(np.broadcast_to(rgb("3E9CC8"), X.shape + (3,)), rgb("1F6E9E"), step(d, 0, deep))
    cv.over(b, c, a * side)
    sl = np.cos(X / 38) * .16 + np.cos(X / 13 + 1) * .2
    cv.over(b, blend(np.broadcast_to(rgb("CDEBF7"), X.shape + (3,)), rgb("FFFFFF"), step(sl, .0, .3)), bump(d - .8, 1.9) * (.80 + .2 * step(sl, -.1, .25)) * side)
    cv.over(b, np.zeros(3, np.float32) + rgb("185E8C"), bump(d - 5.5, 3.2) * .42 * step(-sl, -.05, .3) * side)
    cv.over(b, np.zeros(3, np.float32) + rgb("E8F7FC"), step(np.sin(d / 5.5 + 3 * n + X / 60), .86, 1.) * bump(d - 14, 14) * .40 * side)


def seabed(cv, y=518):
    b = cv.cut(0, y - 26, W, H)
    X, Y = cv.at(b)
    n, g = noise(X.shape, 90 * SS, 3, 5, 3), noise(X.shape, 2.2 * SS, 4, 2)
    top = y + 7 * np.sin(X / 150) + 3 * n
    d = Y - top
    rip = np.sin((X + 16 * n) / 15 + Y / 6)
    z = 2.0 * rip * step(d, 0, 14) + 1.1 * g + 3 * n
    m = freckles(X, Y, 1500, .7, 2.4, 5)
    c = blend(np.broadcast_to(rgb("D9C39A"), X.shape + (3,)), rgb("A98C5E"), step(d + 5 * n, 0, 42)) * (1 + .10 * g)[..., None]
    c = blend(c, rgb("6E5636"), m * .6); c = blend(c, rgb("FBF3DC"), freckles(X, Y, 900, .6, 2.0, 6) * .7)
    nx, ny, nz = kit.slope(z * SS * .6)
    k = -.42 * (1 - step(d, 0, 16))
    ny = ny + k; q = 1 / np.sqrt(nx * nx + ny * ny + nz * nz)
    cv.over(b, shade((nx * q, ny * q, nz * q), c, MATT), np.clip(d * SS + .5 + .8 * g, 0, 1))
    r = np.random.default_rng(8)
    for _ in range(26):  # pebbles and bits of shell
        x, s = r.uniform(10, W - 10), r.uniform(2.5, 7.5)
        yy = y + 7 * sin(x / 150) + r.uniform(6, 30)

        def draw(c, x=x, yy=yy, s=s):
            c.save(); c.translate(x, yy); c.rotate(.3); c.scale(1.4, .8); c.arc(0, 0, s, 0, 7); c.restore(); c.fill()
        kit.solid(cv, draw, kit.plain(["8E8678", "C9BBA0", "6E6558", "EDE3D0"][int(r.integers(4))], .10, 5, .2), Mat(.25, 25, 0, .4), .6, shadow=.4, soft=2)


def edge(cv, x, y, d, most):
    """How far what is painted reaches from x, y to the left (-1) or right (1)."""
    row = cv.a[int(y * SS)] > .5
    i = int(x * SS)
    while 0 < i < len(row) - 1 and row[i] and abs(i / SS - x) < most * 1.35:
        i += d
    return max(4., abs(i / SS - x) + .6)


def wraps(cv, x, y0, y1, half, n=8, lean=.7):
    """Bait elastic wound round something upright: each turn bites into it a little."""
    for i in range(n):
        a, b = y0 + (y1 - y0) * i / n, y0 + (y1 - y0) * (i + lean) / n
        j = 3 * (float(rnd(i, 3)) - .5)
        l, r = (edge(cv, x, q + j, d, half) for q, d in ((a, -1), (b, 1)))
        p = kit.curve([(x - l, a + j), (x - l * .45, (a + b) / 2 + 6), (x + r * .45, (a + b) / 2 + 7), (x + r, b + j)], 160)
        kit.tube(cv, p, 1.9, kit.even_skin("DDEBF3", .03), Mat(1., 60, .1, .9, .6), .5, soft=2.4, caps=False)


# ---- creatures
def worm(cv, pts, r, back="B4543F", belly="D98A72", ring_="7A2A20", saddle=None, bristles=0, seed=1, gap=9., mat=WET, vein="6E1A18", ends=(.75, .30)):
    """A ringed worm along a line. [saddle]: the pale band of an earthworm (from, to). [bristles]: feet with hairs along both sides."""
    P = kit.curve(pts, 500) if len(pts) < 60 else np.asarray(pts, float)
    L = float(np.hypot(*np.diff(P, axis=0).T).sum())
    kb, kl, kr, kv = rgb(back), rgb(belly), rgb(ring_), rgb(vein)

    def wide(q):
        s = r * (1 + .05 * np.sin(q * 23 + seed) + .035 * np.sin(q * 61))
        s = s * (ends[0] + (1 - ends[0]) * step(q, 0, .10)) * (ends[1] + (1 - ends[1]) * step(1 - q, 0, .16))
        return s * (1 + .13 * step(q, saddle[0] - .01, saddle[0] + .01) * (1 - step(q, saddle[1] - .01, saddle[1] + .01)) if saddle else 1)
    if bristles:
        d = np.gradient(P, axis=0); d /= np.hypot(d[:, 0], d[:, 1])[:, None]
        ls, feet = [], []
        for i in range(int(L / bristles)):
            j = min(499, int(499 * (i + .5) * bristles / L)); w = float(wide(j / 499))
            for s in (-1, 1):
                nrm = np.array([-d[j][1], d[j][0]]) * s
                b = P[j] + nrm * w * .82; t = P[j] + nrm * (w * 1.28) + d[j] * w * .10
                feet.append([b, t])
                for a in (-.5, 0, .5):
                    ls.append([t, t + (nrm + d[j] * (a + .25)) * w * .42])
        strokes(cv, ls, 1.0, "E9D7B8", Mat(.5), shadow=.1)
        strokes(cv, feet, r * .42, belly, mat, shadow=.2)

    def skin(S, A, L_, R):
        n, f = noise(S.shape, 22 * SS, seed, 4), noise(S.shape, 4 * SS, seed + 4, 3)
        s = S * L_
        e = np.mod(s / gap + .05 * n, 1)
        groove = bump(e - .5, .13)
        fine_ = bump(np.mod(s / gap * 3, 1) - .5, .2)
        c = blend(np.broadcast_to(kb, S.shape + (3,)), kl, step(A + .18 * n, .05, .95))
        c = blend(c, kl, step(-A + .1 * n, .72, 1.1) * .5)
        c = blend(c, kv, bump(A + .22 + .05 * n, .10) * .40 * (.6 + .4 * f))
        z = -(.085 * R + .35) * groove * 1.6 - .12 * fine_ + .12 * f
        if saddle:
            q = step(S, saddle[0], saddle[0] + .008) * (1 - step(S, saddle[1] - .008, saddle[1]))
            c = blend(c, rgb("E6AE98"), q * .85); z = z * (1 - .75 * q)
        else:
            q = 0
        c = blend(c, kr, groove * .55 * (1 - .8 * q))
        return c * (1 + .06 * n + .04 * f)[..., None], z
    kit.tube(cv, P, wide, skin, mat, .5, soft=5)


def shrimp(cv, at, shell=("F7B493", "FBE3D2", "D9653F"), head=True, claws=False):
    """Lying along x in its own measure, head left; the tail's tip at 300, 40."""
    a, b, spot = shell
    legc = spot
    m = Mat(.75, 70, 0, .85, .35)

    def body(X, Y, x0, x1, seed):
        lx, ly = at.of(X, Y)
        n, g = noise(X.shape, 18 * SS, seed, 5), noise(X.shape, 4 * SS, seed + 2, 3)
        c = blend(np.broadcast_to(rgb(a), X.shape + (3,)), rgb(b), step((ly - 30) / 46 + .16 * n, -.7, .7))
        c = blend(c, rgb(spot), freckles(X, Y, 260, .6, 2.1, seed + 5) * .75)
        t = (lx - x0) / (x1 - x0)
        c = blend(c, rgb(spot), bump(t - .93, .06) * .55 + bump(ly - 16 - 4 * n, 3) * .22)
        return c, lx, ly, n, g, t
    strokes(cv, [at(kit.curve([(66 + i * 36, 52), (58 + i * 36, 72), (40 + i * 36, 92)], 8)) for i in range(5)], 9 * at.k, b, m)
    strokes(cv, [at(kit.curve([(66 + i * 36, 52), (58 + i * 36, 72), (40 + i * 36, 92)], 8)) for i in range(5)], 3.6 * at.k, legc, m, shadow=0)
    # the fan of the tail, blade by blade
    for i, d in enumerate(("M284,34 C306,14 336,-2 356,-4 C356,12 330,34 292,44 Z", "M284,52 C306,62 336,80 354,78 C352,60 326,44 292,42 Z", "M286,38 C312,22 344,18 362,22 C358,36 326,46 290,46 Z", "M286,48 C312,56 344,62 360,56 C356,42 326,38 290,42 Z", "M282,34 C304,36 330,40 342,43 C328,48 304,52 282,52 Z")):
        def blade(X, Y, z, i=i):
            c, lx, ly, n, g, t = body(X, Y, 280, 360, 30 + i)
            an = np.arctan2(ly - 43, lx - 270)
            return blend(c, rgb(spot), step(lx + 4 * n, 325, 356) * .6), .35 * np.sin(an * 60) + .1 * g
        kit.solid(cv, at.path(d, 120), blade, m, .5, 5 * at.k, soft=2.5)
    for i in reversed(range(6)):
        x, h = 20 + i * 45, 46 - i * 4.6
        path = f"M{x},{40 - h} Q{x + 34},{34 - h} {x + 56},{44 - h * .8} C{x + 60},{40} {x + 58},{40 + h * .3} {x + 50},{40 + h * .62} Q{x + 40},{46 + h * .8} {x + 28},{42 + h * .62} Q{x + 14},{46 + h * .8} {x},{40 + h * .6} Z"

        def seg(X, Y, z, x=x, i=i, h=h):
            c, lx, ly, n, g, t = body(X, Y, x, x + 54, 10 + i)
            return c, .10 * g + .3 * n + 1.5 * step(t, .72, .84) * (1 - step(t, .94, 1.)) - .5 * bump(t - .30, .05)
        kit.solid(cv, at.path(path, 200), seg, m, .92, shadow=.45, soft=3)
    if head:
        feel = [kit.curve(p, 40) for p in ([(-118, 20), (-190, -14), (-262, -24), (-308, 0)], [(-116, 24), (-190, 40), (-250, 62), (-288, 86)], [(-116, 16), (-150, -14), (-186, -34)], [(-118, 24), (-150, 34), (-180, 36)])]
        strokes(cv, [at(q) for q in feel], 3.8 * at.k, spot, m, shadow=.15)
        strokes(cv, [at(kit.curve(p, 14)) for p in ([(-60, 62), (-70, 90), (-96, 106), (-110, 128)], [(-36, 66), (-42, 98), (-64, 118), (-70, 142)], [(-10, 68), (-12, 102), (-30, 126), (-30, 150)], [(10, 66), (12, 98), (0, 122), (4, 142)])], 6.5 * at.k, b, m)
        if claws:
            for p in ([(-86, 54), (-120, 92), (-170, 104), (-206, 92)], [(-60, 60), (-90, 108), (-140, 128), (-178, 122)]):
                kit.tube(cv, at(kit.curve(p, 100)), lambda q: (6 + 5 * bump(q - .8, .2)) * at.k, kit.even_skin("E3C79A", .10, rough=.3), m, .4)
                e = np.array(p[-1])
                for q in ([(0, 0), (-18, -14), (-36, -12)], [(0, 4), (-16, 14), (-34, 8)]):
                    kit.tube(cv, at(kit.curve([e + z for z in np.array(q, float)], 50)), lambda g: (6.5 - 4.8 * g) * at.k, kit.even_skin("E3C79A", .10), m, .3)

        def cara(X, Y, z):
            c, lx, ly, n, g, t = body(X, Y, -118, 34, 40)
            gut = np.exp(-((lx + 44) / 30) ** 2 - ((ly - 14) / 17) ** 2)
            c = blend(c, rgb("5A3322"), gut * .62)
            return c, .12 * g + .5 * n + 1.6 * bump(ly - 20 - .1 * lx, 3) * step(-lx, 10, 60) + 1.4 * bump(lx - 22, 4)
        kit.solid(cv, at.path("M34,-6 Q-50,-28 -110,8 L-166,-10 L-120,24 Q-74,76 34,70 C42,44 42,18 34,-6 Z", 260), cara, m, .85, shadow=.45)
        strokes(cv, [at([(-150 + 13 * i, -6 + 3.2 * i), (-156 + 13 * i, -14 + 3 * i)]) for i in range(5)], 4 * at.k, spot, m, shadow=0)
        x, y = at.at(-92, 12)
        kit.tube(cv, at([(-80, 18), (-92, 12)]), 5.5 * at.k, kit.even_skin(b), m, .3)
        ball(cv, x, y, 10.5 * at.k, "3A2A22", .72, rgb("1A0E0A"), "round")


def crab(cv, at):
    leg = ("8E8146", "5C5426")
    for q in (-1, 1):
        for i, (a, l) in enumerate(((-6, 118), (16, 124), (40, 112))):
            x, y = 88 * cos(radians(a)) * q, 40 * sin(radians(a)) + 6
            p = np.array([(x * .9, y), (x + q * l * .28, y - 14 + i * 9), (x + q * l * .55, y - 22 + i * 22), (x + q * l * .80, y + i * 16), (x + q * l, y + 22 + i * 28)], float)
            for j, (u, v, w0, w1) in enumerate(((0, 2, 8.6, 7.8), (2, 3, 7.4, 5.8), (3, 4, 5.4, .8))):
                seg = kit.curve(p[u:v + 1], 80)

                def skin(S, A, L, R, j=j, i=i):
                    n, g = noise(S.shape, 14 * SS, 3 + i + j, 4), noise(S.shape, 4 * SS, 9 + j, 3)
                    c = blend(np.broadcast_to(rgb(leg[0]), S.shape + (3,)), rgb(leg[1]), step(A + .3 * n, -.3, 1.))
                    c = blend(c, rgb("3E3818"), step(n, .4, 1.4) * .5)
                    return blend(c, rgb("C9A860"), bump(S - 1, .10) * .55), .25 * g + .9 * bump(np.abs(S - .02), .05)
                kit.tube(cv, at(seg), lambda t, w0=w0, w1=w1: (w0 + (w1 - w0) * t) * at.k, skin, SKIN, .42, soft=4)
    # claws folded in front
    for q in (-1, 1):
        kit.tube(cv, at(kit.curve([(q * 66, 44), (q * 82, 74), (q * 62, 94)], 80)), lambda t: (12 + 3 * t) * at.k, lambda S, A, L, R: (rgb("8A7A3E") * (1 + .16 * noise(S.shape, 12 * SS, 5, 4))[..., None], .35 * noise(S.shape, 5 * SS, 6, 3)), SKIN, .45)
        for d in (f"M{q * 74},86 C{q * 66},118 {q * 34},122 {q * 10},108 C{q * 26},104 {q * 40},98 {q * 44},84 C{q * 54},74 {q * 72},74 {q * 74},86 Z", f"M{q * 50},84 C{q * 36},80 {q * 20},86 {q * 8},100 C{q * 24},98 {q * 36},100 {q * 46},100 Z"):
            kit.solid(cv, at.path(d, 160), hide("8E7F42", "C9B27A", *sorted((at.at(0, 80)[1], at.at(0, 122)[1])), 14, .2, .3, .3, ("3E3818", 90, .8, 2.6, .6), 7), SKIN, .8, soft=3)
        for i in range(4):
            pass

    def shell(X, Y, z):
        x, y = at.of(X, Y)
        n, g, w = noise(X.shape, 30 * SS, 5, 5), noise(X.shape, 4 * SS, 6, 3), noise(X.shape, 11 * SS, 7, 4)
        c = blend(np.broadcast_to(rgb("A3934C"), X.shape + (3,)), rgb("5C5626"), step(y / 80 + .22 * n, -.7, .9))
        c = blend(c, rgb("38330F"), step(w + .5 * n, .5, 1.7) * .60)
        c = blend(c, rgb("D9C98A"), freckles(X, Y, 420, .7, 2.6, 8) * .6)
        c = blend(c, rgb("C98A3E"), step(np.abs(x) / 104 + .1 * n, .70, 1.05) * .35)
        h = 2.6 * at.k
        groove = sum(bump(np.abs(np.abs(x) - (30 + 9 * np.sin((y + 34) / 30))), 3.6) * step(y, -44, -30) * (1 - step(y, 8, 24)) for _ in (0,))
        groove = groove + bump(y - 18 + .035 * x * x / 6, 3.4) * (1 - step(np.abs(x), 16, 30)) + bump(x, 2.6) * step(y, 20, 30) * (1 - step(y, 44, 58))
        boss = np.exp(-((np.abs(x) - 52) / 24) ** 2 - ((y + 22) / 22) ** 2) + np.exp(-(x / 26) ** 2 - ((y + 14) / 26) ** 2) + np.exp(-((np.abs(x) - 44) / 26) ** 2 - ((y - 34) / 20) ** 2)
        return blend(c, rgb("2E2A0E"), groove * .55), h * (2.4 * boss - .9 * groove) + .42 * g + .8 * freckles(X, Y, 520, 1.2, 3.2, 9) + .4 * w
    kit.solid(cv, at.path("M-104,-14 L-100,-28 L-90,-30 L-88,-44 L-76,-46 L-72,-58 L-58,-60 Q-46,-72 -30,-70 L-24,-78 L-14,-72 L0,-78 L14,-72 L24,-78 L30,-70 Q46,-72 58,-60 L72,-58 L76,-46 L88,-44 L90,-30 L100,-28 L104,-14 Q88,62 34,74 Q0,80 -34,74 Q-88,62 -104,-14 Z", 420), shell, SKIN, .62, 30 * at.k, .5, soft=6)
    for q in (-1, 1):
        x, y = at.at(q * 31, -76)
        kit.tube(cv, at([(q * 33, -62), (q * 31, -76)]), 5 * at.k, kit.even_skin("8A7A3E", .1), SKIN, .35)
        ball(cv, x, y - 2, 8.2 * at.k, "2A2412", .74, rgb("0E0C06"), "round")


def kernel(cv, x, y, rot=0., k=1.):
    """A grain of maize: glassy yellow, pale and wrinkled where it sat on the cob."""
    at = At(x, y, k, rot)

    def skin(X, Y, z):
        a, b = at.of(X, Y)
        n, g = noise(X.shape, 16 * SS, 3 + int(x), 4), noise(X.shape, 3.5 * SS, 4, 3)
        c = blend(np.broadcast_to(rgb("F2B51E"), X.shape + (3,)), rgb("FFD95A"), step(-b / 30 + .2 * n, -.2, .9))
        c = blend(c, rgb("C97A10"), step(np.abs(a) / 26 + .1 * n, .62, 1.05) * .45)
        c = blend(c, rgb("F7EBC4"), step(b, 12, 30) * .9)
        c = blend(c, rgb("6E4A1E"), bump(b - 32, 3.5) * .6)
        return c, -1.8 * np.exp(-(a / 10) ** 2 - ((b + 20) / 8) ** 2) + .5 * np.sin(a * 1.1 + n) * step(b, 8, 26) + .2 * g
    kit.solid(cv, at.path("M-23,-20 C-18,-34 -8,-34 0,-31 C8,-34 18,-34 23,-20 C32,4 16,28 5,35 C1,37 -1,37 -5,35 C-16,28 -32,4 -23,-20 Z"), skin, Mat(.95, 80, 0, .95, .4), .8, 17 * k, soft=3.5)


def hair(cv, x, y, k=1.):
    """A hair rig: the bare hook, the whipping on its shank, the hair and the stop."""
    at = At(x, y, k)
    line(cv, at([(0, -14), (0, -600)]), 2.4, "4E8A3C")
    hook(cv, x, y, k, "sbp")
    kit.tube(cv, at(kit.curve([(4, 118), (12, 190), (30, 262), (34, 330), (34, 500)], 200)), 2.0 * k, kit.even_skin("5C9A46", .05), Mat(.4, 30, 0, .6), .3, caps=False)
    for i in range(17):
        yy = 6 + i * 7
        kit.tube(cv, at(kit.curve([(-8.6, yy + 2.6), (0, yy + 4.2), (8.6, yy)], 40)), 3.3 * k, lambda S, A, L, R: (rgb("4F8C3C") * (1 + .10 * np.sin(S * L * 1.7 + A * 3))[..., None], .25 * np.sin(S * L * 1.7 + A * 3)), Mat(.35, 30, 0, .5), .4, soft=1.6)
    return at


def stop(cv, at):
    kit.tube(cv, at([(20, 498), (48, 498)]), 4.2 * at.k, kit.even_skin("E2352B", .03), Mat(.7, 60, 0, .6, .3), .35)


def fish(name):
    return Image.open(OUT / f"{name}.webp").convert("RGBA").resize((W, H), Image.LANCZOS)


ART = {}


def art(f):
    ART[f.__name__] = f
    return f


# each draws on the canvas and returns its marks: (x, y, Turkish, English) in pixels
@art
def karides(cv):
    hook(cv, 250, 90, 1.25)
    shrimp(cv, At(212, 440, .95, -90), head=False)
    hook(cv, 250, 90, 1.25, "p")
    at = At(690, 330)
    line(cv, [(912, -10), (912, 132)])
    shrimp(cv, at)
    hook(cv, 912, 150, .8, "s"); hook(cv, 912, 150, .8, "bp"); hole(cv, 914, 338, 6, "A2452A"); hole(cv, 1000, 352, 5, "A2452A", .4)
    return [(250, 175, "Ölü karides: kuyruktan sokulur, et iğneyi izler", "Dead shrimp: enter at the tail, flesh follows the hook"), (420, 300, "İğne ucu açıkta", "Point left bare"),
            (920, 345, "Canlı karides: yalnız bir kez, kuyruktan önceki boğum", "Live shrimp: once only, the joint before the tail"), (642, 344, "Beyin: buraya değmeyin", "The brain: keep clear")]


@art
def mamun(cv):
    hook(cv, 560, 70, 1.35)
    shrimp(cv, At(526, 392, .85, -90), ("E9D3AE", "FBF1DC", "B98A5A"), True, True)
    hook(cv, 560, 70, 1.35, "p"); wraps(cv, 560, 190, 350, 44, 6)
    return [(560, 120, "Kuyruktan sokun", "Enter at the tail"), (560, 270, "Gevşek yem lastiği", "Loose bait elastic"), (744, 300, "Uç bacakların arasından çıkar", "Point comes out between the legs")]


@art
def borukurdu(cv):
    hook(cv, 560, 70, 1.35)
    worm(cv, join([(560, 36), (560, 407)], arc(651.8, 407.5, 91.8, 180, 36), kit.curve([(726, 461), (752, 438), (790, 432), (826, 446), (862, 440), (900, 456), (936, 482), (966, 484), (994, 468)], 200)), 21, "A8492F", "D98E6C", "6E2216", None, 11, 2, 8)
    hook(cv, 560, 70, 1.35, "p"); hole(cv, 742, 442, 10)
    return [(560, 60, "Kurt misinaya kadar çekilir", "The worm is pulled up onto the line"), (743, 310, "İğne ucu açıkta", "Point left bare"), (940, 466, "1–2 cm kuyruk serbest", "1–2 cm of tail free")]


@art
def solucan(cv):
    e = ("B4604E", "DDA08C", "7E382C")
    hook(cv, 260, 80, 1.2)
    worm(cv, join([(260, 150), (260, 380)], arc(341.6, 380, 81.6, 180, 40), kit.curve([(404, 432), (430, 412), (456, 428), (482, 452), (520, 440)], 100)), 17.5, *e, (.12, .20), 0, 3, 7.5)
    hook(cv, 260, 80, 1.2, "p"); hole(cv, 420, 416, 8)
    hook(cv, 820, 80, 1.2)
    for i in range(5):
        x, y = 822 + (i - 1) * 34, 398 + (30 if 0 < i < 4 else 0)
        worm(cv, kit.path_points(f"M{x - 60 + i * 8},{y - 130 + i * 14} C{x - 100},{y - 40} {x - 20},{y - 30} {x},{y} S{x + 90},{y + 50} {x + 40 + i * 26},{y + 110 - i * 16}", 500), 13, *e, (.20, .30), 0, 5 + i, 6.5)
    hook(cv, 820, 80, 1.2, "p")
    return [(260, 190, "Baştan sokup sapa kadar geçirin", "Enter near the head and thread up the shank"), (490, 450, "2–3 cm kuyruk kıvrılsın", "2–3 cm of tail to wriggle"),
            (850, 415, "Demet: her solucan ortasından bir kez (yayın)", "Bunch: each worm once through the middle (catfish)")]


def fibres(f, along=lambda X, Y: X, k=.7, amp=.35):
    """Adds the strands of meat to a skin."""
    def g(X, Y, z):
        c, h = f(X, Y, z)
        n = noise(X.shape, 12 * SS, 31, 3)
        s = np.sin(along(X, Y) * k + 2.4 * n)
        return c * (1 + .05 * s)[..., None], h + amp * s
    return g


@art
def sulunes(cv):
    hook(cv, 560, 60, 1.35)
    b = kit.path_points("M520,118 C552,90 600,100 606,168 C614,240 604,320 612,388 C608,436 592,452 556,448 C520,444 510,420 516,380 C524,300 508,200 520,118 Z")

    def meat(X, Y, z):
        c, h = hide("FFF6E6", "E8D2AE", 90, 460, 36, .2, .2, .8, ("C9A272", 140, .8, 2.4, .5), 3, lambda X, Y: Y * .4 + X * 1.0 - 300)(X, Y, z)
        c = blend(c, rgb("B98C62"), step(Y + 6 * noise(X.shape, 20 * SS, 4), 132, 108) * .55)
        return c, h + 1.6 * bump(np.mod(Y / 46 + .12 * np.sin(X / 9), 1) - .5, .10) - 2.4 * bump(X - 566 - 6 * np.sin(Y / 40), 3.2) * step(Y, 170, 220)
    kit.solid(cv, b, meat, Mat(.75, 60, 0, .95, .3), .85, soft=6)
    hook(cv, 560, 60, 1.35, "p"); wraps(cv, 562, 150, 390, 48, 9)

    def shell(X, Y, z):
        q, r = At(925, 280, 1, -10).of(X, Y)
        n, g = noise(X.shape, 40 * SS, 5, 5), noise(X.shape, 3 * SS, 6, 2)
        ringz = np.sin((r + .10 * q * q / 10 + 5 * n) / 3.1)
        c = blend(np.broadcast_to(rgb("C9A968"), X.shape + (3,)), rgb("7A5C30"), step(np.sin(r / 23 + n) + .5 * n, .1, 1.3) * .75)
        c = blend(c, rgb("EFE0BA"), step(q + 8 * n, 30, 80) * .6)
        c = blend(c, rgb("4E3A1C"), bump(q + 66, 7) * .6)
        return c * (1 + .06 * ringz)[..., None], .30 * ringz + .15 * g
    kit.solid(cv, kit.path_points("M846,122 C900,102 960,92 1008,92 C1024,96 1024,120 1026,150 L1046,420 C1048,440 1040,446 1020,450 C970,466 920,472 884,470 C868,466 866,450 864,430 L836,150 C834,134 836,126 846,122 Z"), shell, Mat(.55, 45, .06, .4, .2), .5, 24, .45, soft=6)
    return [(566, 130, "Sert ayak ucundan başlayın", "Start at the firm foot"), (566, 300, "Lastikle baştan sona", "Elastic from end to end"), (743, 300, "Uç açıkta", "Point bare"), (950, 260, "Sülünesin kabuğu", "The razor clam's shell")]


def mussel_meat(X, Y, z):
    n, g = noise(X.shape, 34 * SS, 3, 5), noise(X.shape, 7 * SS, 4, 3)
    c = blend(np.broadcast_to(rgb("F7A238"), X.shape + (3,)), rgb("D2601C"), step(n + .4 * g, -.5, 1.8))
    c = blend(c, rgb("FFD08A"), step(-n, .5, 1.8) * .6)
    return blend(c, rgb("8E3A12"), freckles(X, Y, 160, .8, 2.6, 5) * .45), 1.3 * n + .45 * g


def frill(cv, pts, w=8.):
    """The dark ruffled rim of a mussel's mantle."""
    kit.tube(cv, pts, lambda q: w * (1 + .16 * np.sin(q * 90) + .12 * np.sin(q * 47 + 1)), lambda S, A, L, R: (blend(np.broadcast_to(rgb("2C1D16"), S.shape + (3,)), rgb("8A5A34"), step(noise(S.shape, 10 * SS, 5, 4), .3, 1.6) * .7), .9 * np.sin(S * L / 2.6 + 2 * A)), WET, .4)


@art
def midye(cv):
    hook(cv, 560, 60, 1.35)
    kit.solid(cv, kit.path_points("M500,250 C508,186 548,176 584,196 C650,206 660,262 650,320 C642,410 606,424 560,420 C492,412 488,330 500,250 Z"), mussel_meat, Mat(.9, 70, 0, .95, .35), .85, soft=7)
    kit.tube(cv, kit.curve([(590, 214), (612, 270), (600, 330), (614, 384)], 200), lambda q: 10 * np.sin(np.clip(q, .02, .98) * pi) ** .6, kit.even_skin("FFC57A", .08, rough=.4), WET, .35)
    frill(cv, kit.curve([(502, 256), (494, 320), (508, 390), (560, 421), (614, 404), (646, 360), (650, 318)], 300))
    hook(cv, 560, 60, 1.35, "p"); wraps(cv, 574, 225, 400, 74, 8)

    def outside(X, Y, z):
        n, g = noise(X.shape, 40 * SS, 6, 5), noise(X.shape, 3 * SS, 7, 2)
        d = np.hypot((X - 1078) * .8, Y - 168)
        r = np.sin((d + 7 * n) / 4.2)
        c = blend(np.broadcast_to(rgb("18222F"), X.shape + (3,)), rgb("3F5878"), step(np.sin(d / 26 + n), .1, 1.2) * .8)
        return blend(c, rgb("8A6A4A"), step(n, 1.0, 2.0) * .5) * (1 + .10 * r)[..., None], .42 * r + .15 * g
    kit.solid(cv, kit.path_points("M850,300 C870,140 1000,120 1060,150 C1124,168 1118,220 1100,260 C1046,410 940,418 900,400 C846,380 846,340 850,300 Z"), outside, Mat(.8, 70, .08, .3, .3), .5, 26, .5, soft=7)

    def pearl(X, Y, z):
        n = noise(X.shape, 50 * SS, 8, 4)
        d = np.hypot((X - 1078) * .8, Y - 168)
        ph = d / 17 + 1.5 * n
        c = rgb("D9E2EE") * (1 + .16 * np.stack([np.cos(ph), np.cos(ph + 2.1), np.cos(ph + 4.2)], -1))
        edge = step(d + 9 * n, 190, 232)
        return blend(c, rgb("5A6FA0"), edge * .7), -z * 1.75 + .12 * np.sin(d / 3)
    kit.solid(cv, kit.path_points("M876,302 C898,180 1000,160 1050,176 C1096,188 1094,222 1076,256 C1024,372 946,386 914,374 C872,360 872,338 876,302 Z"), pearl, Mat(.8, 80, .35, .5, .3, .7), .42, 15, 0)
    kit.solid(cv, kit.path_points("M908,306 C926,226 990,206 1032,218 C1056,250 1034,292 1000,322 C950,352 904,360 908,306 Z"), mussel_meat, Mat(.9, 70, 0, .95, .35), .6, 26, .5, soft=5)
    frill(cv, kit.curve([(910, 300), (912, 342), (950, 348), (1000, 322), (1038, 272), (1036, 222)], 300), 5.5)
    return [(590, 250, "Turuncu et iğnenin çevresinde katlanır", "Orange meat folded round the shank"), (520, 390, "Sert koyu kenardan da geçirin", "Pass through the tough dark rim too"),
            (743, 300, "Uç açıkta", "Point bare"), (980, 270, "Et kabuktan bütün çıkarılır", "Take the meat out whole")]


@art
def yengec(cv):
    line(cv, [(760, -10), (760, 90)])
    crab(cv, At(560, 290, 1.65))
    hook(cv, 760, 110, .95, "sbp"); hole(cv, 762, 352, 9, "1E1A08", .8); hole(cv, 742, 372, 12, "2A240C", .5)
    return [(745, 375, "Arka bacağın yuvasından sokun", "Enter at the socket of a back leg"), (890, 270, "Uç yan kenardan çıkar", "Point out at the edge"), (560, 270, "Ortasını delmeyin", "Don't pierce the middle")]


@art
def yaprak(cv):
    hook(cv, 560, 70, 1.35)
    axis = kit.curve([(540, 130), (620, 280), (760, 390), (880, 440), (1020, 500)], 300)

    def fillet(X, Y, z):
        d, t, s = kit.away(X, Y, axis[::12])
        q = d * s
        n = noise(X.shape, 26 * SS, 3, 5)
        a, b = X / 11., Y / 11.
        u, v = a * .72 + b * .70, -a * .70 + b * .72   # small scales in rows
        e = np.hypot(np.mod(u + .5 * np.mod(np.floor(v), 2), 1) - .5, np.mod(v, 1) - .5)
        c = blend(np.broadcast_to(rgb("DCE6EA"), X.shape + (3,)), rgb("2F6F92"), step(q + 3 * n, 6, 26))
        c = blend(c, rgb("F8FAF8"), step(-q + 3 * n, 14, 40))
        c = blend(c, rgb("17384C"), step(e, .38, .52) * .4 * step(q, -10, 12))
        cut = step(-q + 2 * n, 36, 44)
        c = blend(c, rgb("E8A79A"), cut * .8)
        ph = t * 20 + n
        return c * (1 + .08 * np.stack([np.cos(ph), np.cos(ph + 2), np.cos(ph + 4)], -1)), .5 * bump(e - .40, .10) + .4 * n - 1.1 * bump(q, 2.2), {"metal": .62 * (1 - cut) * step(-q, -26, 4) + .15}
    kit.solid(cv, kit.path_points("M520,150 C540,126 610,132 640,190 C690,320 760,366 850,400 C920,430 980,470 1022,502 C940,492 850,470 780,440 C610,380 530,280 520,150 Z"), fillet, Mat(.8, 70, .5, .5, .3), .55, 20, soft=6)
    kit.tube(cv, kit.curve([(520, 152), (536, 250), (606, 356), (700, 412), (800, 446)], 300), lambda q: 4.4 * (1 - .8 * q), kit.even_skin("EBB3A6", .14, rough=.4), WET, .2)
    hook(cv, 560, 70, 1.35, "p")
    kit.tube(cv, arc(651.8, 407.5, 91.8, 92, 0), 8.6, wire_skin(), STEEL, .4)
    hole(cv, 648, 498, 9, "5A2A22", .6) ; hole(cv, 566, 176, 9, "5A2A22", .55)
    return [(566, 170, "Geniş uçtan iki kez geçirin", "Pass twice at the broad end"), (743, 300, "Uç açıkta", "Point bare"), (960, 465, "Sivri uç serbest dalgalanır", "Pointed tip waves freely")]


@art
def canlibalik(cv):
    cv.paste(fish("istavrit"))
    hook(cv, 28, 160, .6, "lsbp"); hook(cv, 255, 55, .5, "lsbp")
    hole(cv, 68, 342, 5); hole(cv, 257, 184, 6, "14201E")
    return [(69, 350, "Sürütmede ve akıntıda: alt ve üst dudaktan", "Trolling or current: through both lips"), (290, 212, "Durarak avlanırken: sırt yüzgecinin önü, omurganın üstü", "Fishing still: in front of the back fin, above the spine")]


@art
def olubalik(cv):
    f = fish("sardalya"); cv.paste(f)
    body = np.asarray(f)[:, :, 3] > 235   # the solid part, without the clear fins
    kit.tube(cv, kit.curve([(1200, 170), (1050, 192), (890, 248), (640, 244), (505, 226)], 300), 2.4, lambda S, A, L, R: (rgb("8E989F") * (1 + .16 * np.sin(S * L * 1.3 + A * 2.5))[..., None], .3 * np.sin(S * L * 1.3 + A * 2.5)), STEEL, .35, caps=False)
    hook(cv, 1010, 196, .6, "sbp", 78); hook(cv, 500, 214, .6, "sbp", 78)
    for x in range(560, 870, 42):
        on = np.nonzero(body[:, x])[0]; y, h = on[0] - 1, on[-1] - on[0] + 2
        kit.tube(cv, kit.curve([(x, y), (x + 12, y + h * .3), (x + 12, y + h * .7), (x, y + h)], 160), 1.9, kit.even_skin("DDEBF3"), Mat(1., 60, .1, .9, .6), .5, soft=2.4)
    return [(960, 270, "Birinci iğne kuyruk kökünde", "First hook at the root of the tail"), (700, 280, "Yumuşak balığı lastikle sarın", "Bind soft fish with elastic"), (430, 280, "İkinci iğne solungacın arkasında", "Second hook behind the gill")]


@art
def kalamaryem(cv):
    hook(cv, 270, 50, 1.2)
    axis = kit.curve([(270, 130), (310, 290), (420, 420), (560, 510)], 200)

    def strip(X, Y, z):
        d, t, s = kit.away(X, Y, axis[::10])
        q = d * s
        n = noise(X.shape, 30 * SS, 4, 5)
        c = blend(np.broadcast_to(rgb("FCF6EC"), X.shape + (3,)), rgb("E6D3C4"), step(n, -.4, 1.8))
        skin_ = step(q + 5 * n, 14, 30)
        c = blend(c, rgb("D9968E"), skin_ * .75)
        c = blend(c, rgb("8E3A38"), freckles(X, Y, 420, .8, 3., 5) * skin_ * .85)
        return c, .5 * n + .22 * np.sin(q / 1.9 + n) - .8 * bump(q - 15, 2.4)
    kit.solid(cv, kit.path_points("M212,134 C240,118 300,118 330,132 C352,280 400,368 470,430 C510,466 540,492 562,512 C440,476 360,440 300,380 C226,290 206,200 212,134 Z"), strip, Mat(.85, 65, 0, .98, .35), .5, 22, soft=6)
    hook(cv, 270, 50, 1.2, "p")
    kit.tube(cv, arc(351.6, 350, 81.6, 92, 0), 7.7, wire_skin(), STEEL, .4)
    hole(cv, 350, 431, 8, "7A4A42", .6); hole(cv, 276, 158, 8, "7A4A42", .5)
    cv.paste(fish("kalamar").resize((600, 280), Image.LANCZOS), 600, 130)  # a whole live squid beside the strip
    hook(cv, 780, 105, .5, "lsbp"); hook(cv, 1085, 118, .5, "lsbp")
    return [(280, 150, "Şerit: geniş uçtan iki kez", "Strip: twice at the broad end"), (520, 480, "Sivri uç dalgalanır", "The tip waves"), (1120, 262, "Canlı kalamar: ön iğne gövdenin sivri ucunda", "Live squid: front hook in the pointed end"), (815, 256, "Arka iğne gözlerin üstünde", "Rear hook above the eyes")]


def chicken(X, Y, z):
    """Raw breast: bundles of long strands with pale seams between them, and a few streaks of fat."""
    x = X - 560 + 10 * np.sin(Y / 62) + .10 * (Y - 290)
    down = X.shape[::-1]   # strands run down the piece
    fine, mid = noise(down, 3.2 * SS, 4, 3, 14).T, noise(down, 9 * SS, 5, 3, 9).T
    n = noise(down, 34 * SS, 3, 2, 4).T
    e = np.mod(x / 21 + .35 * n, 1)
    seam = bump(e - .5, .10) * step(noise(down, 26 * SS, 6, 3, 3).T, -.9, .4)
    c = blend(np.broadcast_to(rgb("F7C6B4"), X.shape + (3,)), rgb("E79C88"), step(mid + .5 * n, -.4, 1.8))
    c = blend(c, rgb("FBE3D8"), step(fine, .3, 1.8) * .45)
    c = blend(c, rgb("FFF4EA"), seam * .7)
    return c, .55 * fine + 1.3 * mid + 2.2 * np.abs(np.sin(pi * (e + .5))) ** .6


@art
def tavuk(cv):
    hook(cv, 560, 60, 1.35)
    m = Mat(.7, 55, 0, .98, .3)
    kit.solid(cv, torn("M506,152 C536,126 590,126 616,150 C632,180 634,210 626,244 C606,300 616,340 632,372 C634,410 624,434 600,442 C556,452 530,440 516,392 C536,320 520,290 510,258 C496,220 496,180 506,152 Z", 4.5, 5),
              chicken, m, .62, 26, soft=6)
    for p in ([(536, 160), (552, 240), (540, 330), (556, 420)], [(588, 150), (602, 230), (590, 320), (604, 410)]):
        kit.tube(cv, kit.curve(p, 200), lambda q: 2.4 * np.sin(np.clip(q, .02, .98) * pi), kit.even_skin("FFEFE4", .05), m, .10, soft=2)
    hook(cv, 560, 60, 1.35, "p")
    kit.tube(cv, kit.curve([(878, 336), (930, 274), (1000, 232), (1104, 188)], 300), lambda q: 14 * (1 + .10 * np.sin(q * 17) + .06 * np.sin(q * 41)), lambda S, A, L, R: (rgb("F5C3B0") * (1 + .05 * np.sin(A * 13 + 2 * noise(S.shape, 40 * SS, 3)) + .06 * noise(S.shape, 26 * SS, 4))[..., None], .5 * np.sin(A * 13 + 2 * noise(S.shape, 40 * SS, 3))), m, .4, ground=0)
    return [(566, 220, "Lif yönünde kesilmiş şerit, iki kez geçirilir", "Strip cut along the fibre, passed twice"), (743, 300, "Uç açıkta", "Point bare"), (1000, 235, "Zargana için ince ve uzun", "Thin and long for garfish")]


def crumb(X, Y, z):
    """The inside of bread: a net of bubbles."""
    n, w, g = noise(X.shape, 40 * SS, 3, 4), noise(X.shape, 13 * SS, 4, 4), noise(X.shape, 4 * SS, 5, 3)
    pores = freckles(X, Y, int(X.size / SS / SS / 130), 1.2, 7.5, 6)
    big = freckles(X, Y, int(X.size / SS / SS / 900), 4, 11, 16)
    c = blend(np.broadcast_to(rgb("FDF3DC"), X.shape + (3,)), rgb("F0DDB4"), step(w + .7 * n, -.4, 2.))
    c = blend(c, rgb("D2AE76"), np.clip(pores * .40 + big * .45, 0, 1))
    return c, 1.0 * w + .28 * g - 2.4 * pores - 4.2 * big


def pinched(X, Y, z):
    """The same, pressed shut round the shank."""
    c, h = crumb(X, Y, z)
    q = 1 - step(Y + 5 * noise(X.shape, 20 * SS, 9), 190, 262)
    f = np.sin(X / 4.6 + 1.6 * noise(X.shape, 26 * SS, 8, 3))
    return blend(c, rgb("E6D0A0"), q * .5), h * (1 - .75 * q) + 1.1 * f * q


@art
def ekmek(cv):
    hook(cv, 560, 60, 1.35)
    kit.solid(cv, torn("M520,170 C540,152 584,152 602,172 C616,220 664,240 690,272 C722,312 716,364 690,400 C660,456 610,466 560,462 C500,458 456,420 450,370 C446,312 476,282 500,252 C520,226 516,200 520,170 Z", 5.5, 4), pinched, Mat(.06, 15, 0, .75, .04), .8, soft=7)
    hook(cv, 560, 60, 1.35, "p")
    kit.solid(cv, torn("M880,248 C930,240 1000,232 1042,232 C1052,280 1064,330 1070,378 C1020,392 960,402 912,410 C898,360 886,300 880,248 Z", 2.6, 6), crumb, Mat(.06, 15, 0, .75, .04), .5, 24, .4, soft=7)
    kit.solid(cv, kit.path_points("M874,226 C920,208 990,200 1036,200 C1044,212 1046,226 1042,238 C990,240 930,248 882,256 C874,248 872,236 874,226 Z"), hide("B9702C", "6E3A12", 200, 256, 20, .3, .5, .9, ("E9B468", 120, .8, 3, .6), 7), Mat(.3, 25, 0, .5, .1), .6, soft=3)
    return [(560, 185, "Yalnız burayı sıkın", "Squeeze only here"), (520, 420, "Alt taraf kabarık kalsın", "Leave the rest fluffy"), (743, 300, "Uç serbest", "Point free"), (960, 215, "Yüzeyde: kabuklu küp", "On the surface: a cube with crust")]


def dough(X, Y, z):
    n, w, g = noise(X.shape, 60 * SS, 3, 4), noise(X.shape, 22 * SS, 4, 4), noise(X.shape, 3 * SS, 5, 2)
    c = blend(np.broadcast_to(rgb("F3E2B6"), X.shape + (3,)), rgb("D9BC82"), step(w + n, -.6, 2.))
    c = blend(c, rgb("A98A54"), freckles(X, Y, 260, .7, 2.4, 6) * .5)
    dents = bump(np.hypot(X - 520, (Y - 350) * .8) - 26, 9) * .8 + bump(np.hypot(X - 640, (Y - 392) * .7) - 22, 8) * .7
    return c, 1.8 * w + .25 * g - 2.2 * dents


@art
def hamur(cv):
    hook(cv, 560, 60, 1.35)
    kit.solid(cv, kit.path_points("M540,180 C548,160 574,160 582,180 C592,250 640,284 680,322 C732,380 712,436 660,460 C600,494 516,482 480,440 C442,390 460,342 500,300 C532,264 536,230 540,180 Z"), dough, Mat(.28, 25, 0, .8, .12), .88, soft=7)
    hook(cv, 560, 60, 1.35, "p"); hole(cv, 742, 398, 8, "8A6A3A", .4)
    return [(562, 210, "Sapta ince", "Thin at the shank"), (560, 430, "Kıvrımda kalın: armut biçimi", "Thick at the bend: a pear"), (743, 300, "Uç hafifçe açıkta", "Point just showing")]


@art
def misir(cv):
    hook(cv, 270, 60, 1.25)
    kernel(cv, 290, 420, -30, 1.35); kernel(cv, 420, 415, 35, 1.35); kernel(cv, 355, 455, 0, 1.35)
    hook(cv, 270, 60, 1.25, "p"); hole(cv, 438, 396, 7, "8A4E0A", .6)
    at = hair(cv, 830, 40, .95)
    for y, r in ((392, 0), (450, 180)):
        x, yy = at.at(34, y); kernel(cv, x, yy, r, 1.05)
    stop(cv, at)
    return [(355, 455, "Tanenin kalın kabuğundan, ucu açık", "Through the thick skin, point bare"), (862, 440, "Saç köstek: taneler ipte, iğne boş", "Hair rig: grains on the hair, hook bare")]


@art
def boili(cv):
    at = hair(cv, 540, 30)

    def ball_(X, Y, z):
        n, w, g = noise(X.shape, 26 * SS, 3, 5), noise(X.shape, 7 * SS, 4, 3), noise(X.shape, 3 * SS, 5, 2)
        c = blend(np.broadcast_to(rgb("B4532C"), X.shape + (3,)), rgb("7E2E16"), step(n + .4 * w, -.3, 1.8))
        c = blend(c, rgb("E9A667"), freckles(X, Y, 330, .8, 3.4, 6) * .75)
        c = blend(c, rgb("4A160A"), freckles(X, Y, 260, .8, 3.0, 7) * .7)
        return c, .55 * g + .9 * w + 1.1 * freckles(X, Y, 330, .8, 3.4, 6)

    def disc(c):
        c.arc(*at.at(34, 422), 66, 0, 7); c.fill()
    kit.solid(cv, disc, ball_, Mat(.30, 24, 0, .45, .12), 1., soft=6)
    hole(cv, *at.at(34, 362), 9, "2A0C05", .8); hole(cv, *at.at(34, 484), 9, "2A0C05", .7)
    stop(cv, at)
    return [(541, 90, "Düğümsüz düğüm", "Knotless knot"), (676, 230, "İğne tamamen boş", "Hook quite bare"), (574, 450, "Delinip ipe dizilen boili", "Boilie drilled and threaded"), (574, 528, "Durdurucu", "Stop")]


@art
def sackostek(cv):
    at = hair(cv, 540, 30)
    kernel(cv, 574, 30 + 392, 0, 1.2); kernel(cv, 574, 30 + 456, 180, 1.2); stop(cv, at)
    return [(541, 90, "Sapa 7–8 tur sarılan düğümsüz düğüm", "Knotless knot, 7–8 turns round the shank"), (570, 330, "Saç: yemle kıvrım arası yarım santim", "The hair: half a centimetre from bend to bait"), (574, 528, "Durdurucu yemi tutar", "The stop holds the bait")]


@art
def kurtcuk(cv):
    hook(cv, 520, 70, 1.3)

    def maggot(x, y, r, seed):
        at = At(x, y, 1.1, r)
        P = at(kit.curve([(-2, -132), (4, -70), (-5, 0), (3, 60), (-4, 112)], 300))

        def skin(S, A, L, R):
            n = noise(S.shape, 20 * SS, seed, 4)
            e = np.mod(S * 11.5, 1)
            g_ = bump(e - .5, .10)
            c = blend(np.broadcast_to(rgb("FBF1D6"), S.shape + (3,)), rgb("E2C795"), step(A + .3 * n, -.2, 1.1) * .8)
            c = blend(c, rgb("8E5A34"), np.exp(-((S - .55) / .20) ** 2 - ((A - .05) / .26) ** 2) * .38)
            c = blend(c, rgb("C9A468"), g_ * .45)
            return c, -2.3 * g_ + .5 * bump(np.mod(S * 34, 1) - .5, .2) + .3 * n
        kit.tube(cv, P, lambda q: 37 * (.72 + .28 * step(q, 0, .22)) * (1 - .66 * step(q, .52, 1.) ** 1.2), skin, Mat(.8, 65, 0, .98, .35), .5, soft=5)
        for d in (-1, 1):  # breathing holes at the blunt end
            a, b = at.at(d * 9, -126); hole(cv, a, b, 3.8, "5A2A12", .9)
        a, b = at.at(-4, 112); hole(cv, a, b, 4, "2A140A", .9)
    maggot(610, 470, -62, 3); maggot(740, 440, -100, 8)
    hook(cv, 520, 70, 1.3, "p")
    return [(640, 440, "Yalnız küt uçtaki deriden ince bir tutam", "Just a nip of skin at the blunt end"), (697, 290, "Uç açıkta", "Point bare")]


@art
def suluk(cv):
    hook(cv, 420, 60, 1.3)
    P = join(kit.path_points("M560,430 C640,380 700,520 800,440 C880,378 960,360 1062,430", 400))

    def skin(S, A, L, R):
        n, g = noise(S.shape, 26 * SS, 3, 5), noise(S.shape, 5 * SS, 4, 3)
        c = blend(np.broadcast_to(rgb("4B4B28"), S.shape + (3,)), rgb("1E2010"), step(n + .3 * g, -.2, 1.5))
        for a, w in ((-.52, .07), (.40, .08)):
            c = blend(c, rgb("C98A2E"), bump(A - a - .05 * n, w) * .85 * step(np.sin(S * 150 + 2 * n), -.6, .1))
        c = blend(c, rgb("8E8E4A"), step(A + .1 * n, .72, 1.) * .7)
        e = bump(np.mod(S * L / 6.5, 1) - .5, .16)
        return c, -.95 * e + .15 * g
    kit.tube(cv, P, lambda q: 27 * (.52 + .48 * step(q, .02, .30)) * (1 - .62 * step(q, .62, 1.)), skin, Mat(.95, 80, 0, .4, .35), .5, soft=6)

    def disc(c):
        c.save(); c.translate(566, 430); c.scale(1, .94); c.arc(0, 0, 47, 0, 7); c.restore(); c.fill()

    def suck(X, Y, z):
        d, a = np.hypot(X - 566, (Y - 430) / .94), np.arctan2(Y - 430, X - 566)
        n = noise(X.shape, 14 * SS, 5, 4)
        c = blend(np.broadcast_to(rgb("6A6A3C"), X.shape + (3,)), rgb("2C2E18"), step(d + 3 * n, 30, 46))
        c = blend(c, rgb("A3A06A"), step(28 - d, 0, 12) * .6)
        return c * (1 + .05 * np.sin(a * 30))[..., None], -np.clip(z - 8, 0, 99) * 1.6 + 2.0 * bump(d - 36, 6) + .5 * np.sin(a * 30) * step(d, 12, 34)
    kit.solid(cv, disc, suck, Mat(.95, 80, 0, .4, .35), .7, soft=5)
    hook(cv, 420, 60, 1.3, "p")
    kit.tube(cv, arc(508.4, 385, 88.4, 92, 0), 8.3, wire_skin(), STEEL, .45)
    hole(cv, 505, 474, 8, "0C0E04", .3); hole(cv, 594, 408, 11, "0C0E04", .75)
    return [(566, 430, "Büyük arka vantuzdan bir kez", "Once through the large rear sucker"), (597, 280, "Uç açıkta", "Point bare"), (900, 420, "Gövde serbest yüzer", "The body swims freely")]


@art
def cekirge(cv):
    at = At(470, 340, 1.25)
    green = lambda a, b, s=3, **k: hide(a, b, at.at(0, -52)[1], at.at(0, 52)[1], 22, .2, .22, .3, ("3F5A16", 260, .6, 2., .55), s, **k)
    m = Mat(.5, 45, 0, .55, .2)

    def limb(p, w0, w1, a="86AE3A", b="4E6E1E", spines=0):
        P = at(kit.curve(p, 120))
        kit.tube(cv, P, lambda q: (w0 + (w1 - w0) * q) * at.k, lambda S, A, L, R: (blend(np.broadcast_to(rgb(a), S.shape + (3,)), rgb(b), step(A + .3 * noise(S.shape, 12 * SS, 3), -.2, 1.)), .2 * noise(S.shape, 4 * SS, 5, 3)), m, .4, soft=4)
        if spines:
            d = P[-1] - P[0]; d = d / np.hypot(*d); nn = np.array([-d[1], d[0]])
            strokes(cv, [[P[int(118 * (.2 + .75 * i / spines))] + nn * w1 * .8, P[int(118 * (.2 + .75 * i / spines))] + nn * (w1 + 7) + d * 5] for i in range(spines)], 2.6, "3E5216", shadow=0)
    # the far hind leg, then the body and the near one
    limb([(150, -10), (230, -104), (272, -138)], 13, 5, "6E9230", "3F5A18"); limb([(272, -138), (322, -40), (378, 44)], 4, 3, "6E9230", "3F5A18")
    for a, b, c in (((-20, 44), (-46, 78), (-54, 112)), ((8, 44), (26, 80), (20, 116)), ((62, 42), (92, 76), (108, 110))):
        limb([a, b], 5.5, 4); limb([b, c, (c[0] + 12, c[1] + 4)], 3.6, 2)
    strokes(cv, [at(kit.curve(p, 40)) for p in ([(-104, -40), (-160, -92), (-232, -102)], [(-98, -44), (-134, -116), (-188, -146)])], 5.5, "5E7A26", shadow=.15)

    def belly(X, Y, z):
        c, h = green("8FB53C", "C9D487")(X, Y, z)
        x, y = at.of(X, Y)
        e = np.mod((x - 40) / 30 + .02 * y, 1)
        g_ = bump(e - .5, .07) * step(x, 50, 70)
        return blend(c, rgb("4E6A1C"), g_ * .7), h - 2.6 * g_ + 1.2 * bump(y - 24, 3) * step(x, 40, 60)
    kit.solid(cv, at.path("M20,-30 C120,-40 250,-30 340,2 C368,14 362,32 330,38 C220,52 110,54 20,50 Z"), belly, m, .8, soft=5)

    def wing(X, Y, z):
        x, y = at.of(X, Y)
        n = noise(X.shape, 26 * SS, 6, 4)
        c = blend(np.broadcast_to(rgb("BFD67A"), X.shape + (3,)), rgb("84A33E"), step(y + 5 * n, -46, 4))
        v = sum(bump(y - (-46 + 9.5 * i) - x * (.05 + .021 * (4 - i)), 1.3) for i in range(6))
        cross = bump(np.mod(x / 10 + .4 * np.sin(y / 5), 1) - .5, .09)
        c = blend(c, rgb("4F6A20"), np.clip(v * .6 + cross * .28, 0, 1))
        c = blend(c, rgb("7A5A2A"), freckles(X, Y, 130, 1.2, 4, 8) * .5)
        return c, .9 * v + .25 * cross
    kit.solid(cv, at.path("M-14,-50 C100,-76 260,-60 404,-18 C330,8 180,14 16,0 C-6,-12 -16,-34 -14,-50 Z"), wing, Mat(.5, 45, 0, .9, .3), .3, 12, .45, soft=5)

    def neck(X, Y, z):
        c, h = green("8CB63A", "BCD070")(X, Y, z)
        x, y = at.of(X, Y)
        g_ = bump(x + 26 + y * .06, 2.4) + bump(x + 6 + y * .06, 2.)
        c = blend(c, rgb("E9E2A0"), bump(y + 46 - .1 * x, 3.5) * .5 + bump(x - 14, 3.5) * .5)
        return blend(c, rgb("3F5A16"), g_ * .55), h - 1.8 * g_ + 2 * bump(y + 18, 3)
    kit.solid(cv, at.path("M-58,-50 C-30,-60 4,-58 18,-46 C26,-14 22,30 12,50 C-14,58 -44,54 -56,46 C-64,14 -66,-22 -58,-50 Z"), neck, m, .8, soft=5)

    def face(X, Y, z):
        c, h = green("93BC40", "C4D67E", 5)(X, Y, z)
        x, y = at.of(X, Y)
        g_ = bump(x + 98 + .25 * (y - 10), 1.8) * step(y, 0, 8) + bump(y - 26 + .3 * (x + 90), 1.8) * step(-x, 74, 84)
        return blend(c, rgb("4A6418"), g_ * .7), h - 1.6 * g_
    kit.solid(cv, at.path("M-56,-48 C-84,-60 -108,-48 -116,-26 C-122,0 -118,30 -104,48 C-90,58 -66,54 -54,44 C-46,14 -46,-20 -56,-48 Z"), face, m, .85, soft=4)
    for d in ((-104, 48), (-92, 52)):
        kit.tube(cv, at(kit.curve([d, (d[0] - 6, d[1] + 12), (d[0] + 2, d[1] + 20)], 40)), 2.4, kit.even_skin("7E9A3A"), m, .2)
    x, y = at.at(-92, -14)
    ball(cv, x, y, 16, "6A4A22", .60, rgb("24180A"), "round")

    def thigh(X, Y, z):
        x, y = at.of(X, Y)
        q = At(180, -6, 1, -54.3).of(x, y)
        n = noise(X.shape, 18 * SS, 8, 4)
        c = blend(np.broadcast_to(rgb("9CC344"), X.shape + (3,)), rgb("56781F"), step(q[1] / 18 + .3 * n, -.4, 1.1))
        ch = np.sin((q[0] + np.abs(q[1]) * 1.1) / 3.6)
        return blend(c, rgb("3A5212"), step(ch, .45, 1.) * .42 * step(14 - np.abs(q[1]), 0, 6)), .7 * ch * step(14 - np.abs(q[1]), 0, 6) + 1.4 * bump(np.abs(q[1]) - 13, 2.2)
    kit.solid(cv, at(At(180, -6, 1, -54.3)(kit.path_points("M-14,2 C-6,-20 40,-24 80,-16 C130,-8 170,-6 206,-7 C214,-2 214,6 206,8 C160,8 120,14 80,18 C30,24 -8,20 -14,2 Z"))), thigh, m, .8, soft=5)
    limb([(300, -172), (362, -54), (424, 62)], 5.5, 4, "8DB53E", "56781F", 9)
    limb([(424, 62), (438, 72), (452, 70)], 4, 2)
    line(cv, [(436, -10), (436, 106)])
    hook(cv, 436, 118, .62, "s"); hook(cv, 436, 118, .62, "bp"); hole(cv, 437, 284, 7, "1E2A08", .8); hole(cv, 519, 262, 7, "1E2A08", .55)
    return [(450, 300, "Başın arkasındaki sert yakadan", "At the hard collar behind the head"), (520, 235, "Kanat altından çıkar", "Out under the wings"), (640, 385, "Karnına değmeyin", "Keep clear of the belly")]


@art
def dut(cv):
    hook(cv, 560, 40, 1.35)
    kit.tube(cv, kit.curve([(584, 214), (590, 168), (606, 136), (634, 108)], 120), lambda q: 6.5 - 1.5 * q + 2.5 * bump(q - 1, .1), kit.even_skin("7C9A3E", .14, rough=.4), Mat(.35, 30, 0, .5), .35)
    kit.solid(cv, kit.path_points("M584,196 C640,190 682,230 682,300 C682,380 636,466 582,470 C528,466 484,380 484,300 C484,230 528,190 584,196 Z"), kit.plain("1C0416"), Mat(.05, 20, 0, .1, 0.), .8, soft=6)
    r = np.random.default_rng(5)
    P = []
    for j in range(11):  # rows of little fruits, packed like bricks
        y = 214 + j * 24.5
        half = 96 * np.sqrt(max(0., 1 - ((y - 330) / 146) ** 2)) ** 1.15
        n = max(1, int(round(2 * half / 34)))
        for i in range(n + 1):
            q = (i + .5 * (j % 2)) / n * 2 - 1
            if q <= 1.02:
                P.append((583 + half * sin(q * 1.35) / sin(1.35) + r.normal(0, 2), y + r.normal(0, 2.5) - 5 * q * q, 1 - .28 * abs(q)))
    P.sort(key=lambda t: t[2] + r.uniform(-.05, .05))
    for i, (x, y, k) in enumerate(P):
        q = float(r.uniform(18, 21.5)); hue = r.random()

        def disc(c, x=x, y=y, q=q, k=k):
            c.save(); c.translate(x, y); c.scale(k ** .7, 1.06); c.arc(0, 0, q, 0, 7); c.restore(); c.fill()

        def skin(X, Y, z, i=i, hue=hue):
            n = noise(X.shape, 12 * SS, 10 + i, 3)
            c = blend(np.broadcast_to(rgb("3A0C30"), X.shape + (3,)), rgb("8E1F42") if hue > .72 else rgb("551441"), step(n, -.4, 1.4))
            return blend(c, rgb("9A7AA8"), step(noise(X.shape, 16 * SS, 40 + i, 3), .5, 1.8) * .12), .2 * n
        kit.solid(cv, disc, skin, Mat(1.0, 90, 0, .65, .45), .95, shadow=.6, soft=3)
        if i % 3 == 0:
            strokes(cv, [kit.curve([(x + 2, y - 2), (x + 6, y - 9), (x + 3 + 5 * hue, y - 15)], 10)], 1.8, "8E7A3E", shadow=0)
    for a in (-60, -20, 25, 65):
        at = At(584, 206, 1, a)
        kit.solid(cv, at.path("M-6,2 C-12,-14 -6,-30 0,-38 C8,-28 12,-12 6,2 Z") if abs(a) > 30 else at.path("M-6,2 C-14,14 -8,30 0,36 C9,28 13,12 6,2 Z"), hide("8FAE4A", "5E7E28", 170, 240, 14, .3, .2, .4), Mat(.3, 30, 0, .7), .5, soft=2.5)
    hook(cv, 560, 40, 1.35, "p")
    return [(575, 190, "Sap tarafından sokun", "Enter at the stalk"), (743, 270, "Uç yandan azıcık çıkar", "Point shows slightly at the side")]


@art
def peynir(cv):
    hook(cv, 560, 40, 1.35)
    m = Mat(.32, 28, 0, .95, .14)

    def face(a, b, holes, seed, side=0.):
        def f(X, Y, z):
            n, w, g = noise(X.shape, 40 * SS, seed, 4), noise(X.shape, 9 * SS, seed + 1, 3), noise(X.shape, 3 * SS, seed + 2, 2)
            c = blend(np.broadcast_to(rgb(a), X.shape + (3,)), rgb(b), step(n, -.6, 1.8))
            h = .5 * w + .2 * g + 1.1 * n
            for x, y, r in holes:
                d = np.hypot((X - x) / r, (Y - y) / r / .86) + .05 * w
                c = blend(c, rgb("B47E1E"), (1 - step(d, .75, 1.05)) * .55)
                h = h - r * .75 * np.sqrt(np.clip(1 - d * d, 0, 1)) + 1.2 * bump(d - 1.08, .1)
            c = blend(c, rgb("C99A34"), freckles(X, Y, 90, .8, 3, seed + 4) * .4)
            return c, h
        return f
    kit.solid(cv, kit.path_points("M472,262 C530,248 590,238 638,232 C644,238 676,400 680,418 C640,436 560,452 512,460 C506,452 474,280 472,262 Z"), face("FFDF7A", "F0BC44", [(540, 330, 15), (602, 392, 11), (618, 290, 8), (556, 420, 7)], 3), m, .5, 10, soft=7)
    kit.solid(cv, kit.path_points("M470,260 C490,240 508,222 522,211 C580,200 640,190 684,186 C672,200 654,220 640,232 C590,238 530,250 470,260 Z"), face("FFF0B8", "FBDC84", [(590, 214, 7), (532, 232, 5)], 6), m, .4, 6, .2)
    kit.solid(cv, kit.path_points("M640,232 C654,216 672,200 685,186 C694,230 716,340 722,370 C708,390 694,406 680,420 C672,380 650,280 640,232 Z"), face("DDA83A", "B9801E", [(684, 300, 9)], 9), m, .4, 6, .2)
    hook(cv, 560, 40, 1.35, "p"); hole(cv, 560, 214, 9, "7A5210", .7); hole(cv, 716, 376, 9, "5A3A08", .5)
    return [(560, 220, "1 cm'lik küp, köşesinden", "A 1 cm cube, through a corner"), (743, 270, "Uç açıkta", "Point bare")]


@art
def yemlastigi(cv):
    hook(cv, 560, 60, 1.35)
    kit.solid(cv, kit.path_points("M510,150 C530,124 592,124 612,150 C634,250 634,330 606,430 C586,454 536,454 516,430 C490,330 490,250 510,150 Z"), mussel_meat, Mat(.9, 70, 0, .95, .35), .85, soft=6)
    hook(cv, 560, 60, 1.35, "p"); wraps(cv, 561, 160, 410, 60, 11)
    kit.tube(cv, kit.curve([(618, 204), (720, 158), (850, 168), (930, 250)], 300), 1.7, kit.even_skin("DDEBF3"), Mat(1., 60, .1, .9, .6), .3, caps=False)

    def disc(r):
        def f(c):
            c.arc(980, 300, r, 0, 7); c.fill()
        return f

    def flange(X, Y, z):
        d = np.hypot(X - 980, Y - 300)
        return rgb("E9EEF2") * (1 + .02 * noise(X.shape, 20 * SS, 3))[..., None], 1.6 * bump(d - 72, 3.5) - 1.2 * bump(d - 57, 3)
    kit.solid(cv, disc(79), flange, Mat(.75, 70, 0, .7, .3), .4, 9, .5, soft=6)

    def thread(X, Y, z):
        d, a = np.hypot(X - 980, Y - 300), np.arctan2(Y - 300, X - 980)
        s = np.sin(d * 2.1 + 1.2 * np.sin(a * 3))
        return blend(np.broadcast_to(rgb("DCEAF2"), X.shape + (3,)), rgb("7FA9C2"), step(-s, 0, 1) * .6), .8 * s
    kit.solid(cv, disc(53), thread, Mat(.95, 70, 0, .9, .4), .5, 12, .45, soft=4)
    kit.solid(cv, disc(21), kit.plain("F2F5F7", .02), Mat(.7, 70, 0, .7, .3), .4, 6, .4)
    hole(cv, 980, 300, 11, "0A1014", 1.)
    return [(561, 180, "Sapın üstünden aşağı, sonra geri", "Down from the top of the shank and back"), (743, 300, "Ucu sarmayın", "Don't wrap the point"), (980, 300, "Düğüm yok: çekip koparın", "No knot: pull until it snaps")]


@art
def capari(cv):
    line(cv, [(-10, 110), (1070, 110)], 2.3)
    swivel(cv, 60, 110, 90); lead(cv, 1118, 112, 1.2, -90)
    r = np.random.default_rng(3)
    for i in range(5):
        x = 170 + i * 190
        line(cv, [(x, 110), (x + 13, 150), (x + 10, 206)], 1.8)
        hook(cv, x + 10, 220, .62, "s")
        for col, n, w, l in (("FFFFFF", 26, 2.6, 150), ("FFC3D3", 16, 2.4, 138), ("FFF6F0", 14, 2.0, 118), ("FF7FA0", 8, 2.2, 128), ("E8F2F8", 10, 1.3, 154)):  # the feather, hair by hair
            ls = []
            for _ in range(n):
                q = r.normal(0, 13); e = l * r.uniform(.82, 1.05)
                ls.append(kit.curve([(x + 10 + q * .12, 226), (x + 10 + q * 1.1, 226 + e * .5), (x + 10 + q * 1.75 + 3 * sin(q), 226 + e)], 14))
            strokes(cv, ls, w, col, Mat(.5, 40, 0, .95, .3), shadow=.12, soft=2.5)
        hook(cv, x + 10, 220, .62, "bp")
        for j in range(5):
            kit.tube(cv, kit.curve([(x + 3, 219 + j * 3.2), (x + 10, 221 + j * 3.2), (x + 17, 218 + j * 3.2)], 30), 1.9, kit.even_skin("D8281E"), Mat(.6, 50, 0, .5), .3, soft=1.2)
        kit.tube(cv, kit.curve([(x - 5, 107), (x, 112), (x + 5, 107)], 30), 4.6, kit.even_skin("D8281E"), Mat(.9, 80, 0, .6, .3), .3, soft=2)
    return [(60, 110, "Fırdöndü: ana misina buraya", "Swivel: your line goes here"), (370, 170, "Kısa yan köstek", "Short side leader"), (560, 330, "Tüylü iğne", "Feathered hook"), (1118, 112, "En altta kurşun", "Lead at the end")]


def dimpled(cx, cy, col, gold=None, k=17.):
    """Hammered metal: small round dents in rows."""
    def f(X, Y, z):
        a, b = X / k, Y / (k * .86)
        j = np.round(b)
        d = np.hypot(np.mod(a + .5 * np.mod(j, 2), 1) - .5, (b - j) * .86)
        n = noise(X.shape, 4 * SS, 3, 3, 8)
        c = np.broadcast_to(rgb(col), X.shape + (3,)) * (1 + .03 * n)[..., None]
        if gold is not None:
            c = blend(c, rgb("E8B23A"), gold(X, Y))
        return c, -1.5 * np.sqrt(np.clip(1 - (d / .46) ** 2, 0, 1)) + .05 * n
    return f


@art
def kasik(cv):
    line(cv, [(-10, 280), (180, 280)])
    ring(cv, 238, 280, 15, 3.2); treble(cv, 966, 280, 1.5, -90); swivel(cv, 196, 280, 90)

    def side(X, Y):
        return step(X - 800 + ((Y - 280) / 12) ** 2 * .55 + 3 * noise(X.shape, 40 * SS, 5), -3, 3)
    kit.solid(cv, kit.path_points("M250,280 C300,196 420,170 620,170 C840,170 920,220 952,280 C920,342 840,392 620,392 C420,392 300,364 250,280 Z"), dimpled(600, 280, "D3DADF", side), Mat(.95, 120, .97, .2, .5, .95), .55, 34, .5, soft=8)
    for x in (274, 928):
        hole(cv, x, 280, 8, "0A0C0E", 1.)
    ring(cv, 262, 280, 15, 3.4, gap=40); ring(cv, 944, 280, 15, 3.4)
    return [(196, 280, "Fırdöndü misinanın burulmasını önler", "The swivel stops line twist"), (600, 250, "Bükük metal yalpalar ve parlar", "Bent metal wobbles and flashes"), (1050, 280, "Üçlü iğne", "Treble hook")]


@art
def donerkasik(cv):
    line(cv, [(-10, 300), (130, 300)]); treble(cv, 905, 300, 1.6, -90)
    r = np.random.default_rng(4)
    for col, n in (("D8281E", 22), ("FFFFFF", 18), ("F06A5A", 9)):
        strokes(cv, [kit.curve([(944, 300), (1010, 300 + q * .7), (1092, 300 + q * 1.35)], 14) for q in r.normal(0, 22, n)], 2.4, col, Mat(.5, 40, 0, .9, .3), shadow=.12)
    for j in range(7):
        kit.tube(cv, kit.curve([(938 + j * 2.4, 291), (940 + j * 2.4, 300), (938 + j * 2.4, 309)], 30), 1.6, kit.even_skin("A81C14"), Mat(.6), .25, soft=1)
    kit.tube(cv, [(170, 300), (902, 300)], 3.2, wire_skin(), STEEL, .4, caps=False)
    swivel(cv, 150, 300, 90)
    kit.solid(cv, kit.path_points("M266,292 C300,190 420,110 560,120 C610,124 634,146 620,176 C590,240 420,300 266,292 Z"), dimpled(440, 200, "D3DADF", lambda X, Y: step(Y - 150 + (X - 440) * .18 + 2 * noise(X.shape, 40 * SS, 5), 62, 68) * .0 + bump(Y - 206 + (X - 440) * .32, 15) * .9), Mat(.95, 120, .97, .2, .5, .95), .5, 24, .5, soft=8)
    hole(cv, 292, 278, 7, "0A0C0E", 1.); ring(cv, 284, 294, 11, 2.6, "D8AC4C")
    bead(cv, 660, 300, 24)
    kit.solid(cv, kit.path_points("M690,276 C700,268 800,262 818,264 C846,280 846,320 818,336 C800,338 700,332 690,324 C684,308 684,292 690,276 Z"), lambda X, Y, z: (rgb("D8AC4C") * (1 + .05 * noise(X.shape, 5 * SS, 3, 3, 6))[..., None], -2.2 * sum(bump(X - q, 2.2) for q in (712, 726, 796)) + .05 * noise(X.shape, 3 * SS, 4, 2)), BRASS, 1., soft=5)
    bead(cv, 862, 300, 11, "2A6FA8")
    return [(150, 300, "Klipsli fırdöndü", "Snap swivel"), (480, 190, "Mil çevresinde dönen levha", "Blade turning round the wire"), (740, 300, "Atış için ağırlık", "Weight for casting")]


def lure(top, bottom, x0, x1, ymid, half, bars=None, k=13., seed=3, belly="F6F8F8", scale=.8, gill=None):
    """Painted fish skin over foil: a dark back sprayed over shining scales, a white belly, clear lacquer over all."""
    def f(X, Y, z):
        n, g = noise(X.shape, 40 * SS, seed, 4), noise(X.shape, 2 * SS, seed + 1, 2)
        v = (Y - ymid) / half
        a, b = X / k, Y / (k * .62)
        j = np.round(b)
        ex, ey = np.mod(a + .5 * np.mod(j, 2), 1) - .5, (b - j) * .62
        d = np.hypot(ex + .12, ey)
        i = np.floor(a + .5 * np.mod(j, 2))
        r = rnd(i, j)
        ph = 6.3 * r + X / 60 + 2 * n
        foil = rgb(bottom) * (1 + .30 * np.stack([np.cos(ph), np.cos(ph + 2.1), np.cos(ph + 4.2)], -1)) * (.80 + .35 * r)[..., None]
        spray = step(v + .05 * n + .02 * g, .02, -.55)
        c = blend(foil, rgb(top), spray)
        c = blend(c, rgb(top) * .35, step(v + .05 * n, -.45, -1.05) * .75)
        c = blend(c, rgb(top) * .5, step(d, .40, .52) * .45 * step(v, .5, -.2))
        w = step(v + .06 * n + .02 * g, .42, .82)
        c = blend(c, rgb(belly), w)
        if bars:
            m = np.zeros_like(X)
            for q in bars[1:]:
                m = np.maximum(m, 1 - step(np.abs(X - q - 10 * v * abs(v).clip(0, 1) + 2.5 * n) + 3 * g * .3, bars[0] * .5, bars[0] * 1.05))
            c = blend(c, rgb(top) * .22, m * .85 * step(v, .35, .05))
        h = scale * .5 * bump(d - .42, .09) + .02 * g
        if gill:
            e = np.hypot(X - gill[0], (Y - ymid) * .9) - gill[1]
            on = step(X, gill[0] + gill[1] * .35, gill[0] + gill[1] * .6)
            c = blend(c, rgb("C2261C"), bump(e - 5, 5) * on * .8 * (np.abs(v) < .8)); h = h - 1.8 * bump(e, 2.2) * on
        return c, h, {"metal": .74 * (1 - spray * .75) * (1 - .8 * w)}
    return f


@art
def jig(cv):
    line(cv, [(-10, 280), (236, 280)])
    at = At(262, 290)
    kit.tube(cv, at(kit.curve([(0, 0), (24, 34), (52, 60), (62, 72)], 120)), 5, lambda S, A, L, R: (rgb("DCC23A") * (1 + .16 * np.sin(S * L * .9 + A * 4) * np.sign(A))[..., None], .5 * np.sin(S * L * .9 + A * 3)), Mat(.3, 30, 0, .6), .4)
    hook(cv, 322, 356, .6, "sbp", -30)
    for j in range(5):
        q = at((56 + j * 3.4, 62 + j * 5)); kit.tube(cv, kit.curve([(q[0] - 7, q[1] + 4), (q[0], q[1] + 2), (q[0] + 7, q[1] - 4)], 30), 2.6, kit.even_skin("C22A20"), Mat(.5), .3, soft=1.5)
    ring(cv, 300, 280, 13, 3.2); ring(cv, 958, 280, 13, 3.2); ring(cv, 262, 280, 18, 3.6)
    kit.solid(cv, kit.path_points("M302,280 C350,214 480,196 700,200 C860,206 920,240 962,280 C920,322 860,350 700,356 C480,362 350,344 302,280 Z"), lure("1F6E9E", "D6E2E8", 300, 960, 279, 78, None, 14., gill=(372, 62)), Mat(1., 120, .7, .3, .45, .75), .62, 40, .5, soft=8)
    ball(cv, 370, 268, 18, "F2D23A", .52, rgb("5A4A10"), "round")
    return [(262, 280, "Misina üst halkaya", "Line to the top ring"), (330, 400, "Asist iğne: ipte serbest sallanır", "Assist hook: swings on a cord"), (650, 250, "Ağır, balık biçimli gövde", "Heavy, fish-shaped body")]


@art
def rapala(cv):
    line(cv, [(-10, 262), (120, 263), (246, 266)])
    treble(cv, 520, 356, 1.2); treble(cv, 800, 336, 1.2); ring(cv, 1006, 264, 9, 2.8)

    def lip(X, Y, z):
        n = noise(X.shape, 30 * SS, 3, 3)
        d = X - Y + 90
        return rgb("CFE4EE") * (1 + .03 * n)[..., None], 1.4 * bump(np.mod(d / 1., 400) - 200, 3)
    b, m = kit.mask(cv, kit.outline(kit.path_points("M308,300 C270,336 226,376 199,404 C196,420 216,432 240,430 C262,426 270,412 290,392 C312,366 334,340 354,320 C346,304 326,296 308,300 Z")))
    X, Y = cv.at(b)
    z = kit.swell(m) / SS; z = 7 * z / np.sqrt(49 + z * z)
    n_ = kit.slope(z * SS)
    col = shade(n_, np.broadcast_to(rgb("CFE4EE"), X.shape + (3,)), GLASS)
    cv.over(b, col, m * (.46 + .5 * (1 - n_[2])))   # a clear plate: seen mostly by its edges
    kit.solid(cv, kit.path_points("M278,268 C330,204 480,184 660,190 C840,198 930,232 1002,262 C930,300 840,340 660,350 C480,358 330,336 278,268 Z"), lure("27607E", "D6E2E8", 280, 1000, 268, 80, (17, 480, 566, 652, 736, 812, 874), 13., gill=(352, 62)), Mat(1., 120, .7, .3, .45, .75), .85, soft=8)
    ball(cv, 366, 250, 20, "F2C23A", .52, rgb("5A4210"), "round")
    ring(cv, 262, 268, 12, 3.2)
    for x, y in ((520, 350), (800, 332)):
        ring(cv, x, y, 6, 2.6)
    return [(262, 268, "İlmekli düğüm: serbest sallansın", "Loop knot: let it swing"), (240, 400, "Dudak: daldırır ve sallar", "Lip: makes it dive and wobble"), (520, 420, "Üçlü iğneler", "Treble hooks")]


@art
def suustu(cv):
    water(cv, 300, deep=258, level=.26)
    line(cv, [(-10, 180), (120, 214), (240, 262)])
    treble(cv, 520, 352, 1.2); treble(cv, 900, 306, 1.1)
    kit.solid(cv, kit.path_points("M250,198 C340,176 620,178 760,200 C890,220 950,244 982,262 C940,290 880,312 760,330 C620,350 400,352 250,332 C230,290 230,240 250,198 Z"), lure("2A6A8C", "D9E4EA", 250, 980, 264, 76, (15, 470, 540, 610, 680, 750), 13., 5, gill=(330, 70)), Mat(1., 120, .7, .3, .45, .75), .9, soft=8)

    def cupz(X, Y, z):
        d = np.hypot((X - 251) / 21, (Y - 265) / 67)
        n = noise(X.shape, 20 * SS, 4, 4)
        return blend(np.broadcast_to(rgb("E23A2A"), X.shape + (3,)), rgb("6E0E0A"), step(.95 - d + .05 * n, .05, .75)), -z * 2.1 + 3 * bump(d - .92, .1)
    kit.solid(cv, kit.path_points("M250,198 C264,200 276,232 274,266 C274,300 264,330 250,332 C234,318 230,290 230,264 C230,236 238,204 250,198 Z"), cupz, PAINT, .8, shadow=0)
    ball(cv, 366, 236, 21, "F2D23A", .52, rgb("5A4210"), "round")
    ring(cv, 262, 262, 8, 2.8)
    r = np.random.default_rng(6)
    for i in range(38):  # spray thrown by the mouth
        a, d = r.uniform(170, 265), r.uniform(30, 150) ** 1.0
        x, y, q = 238 + d * cos(radians(a)) * 1.05, 268 + d * sin(radians(a)) * .95 + 10, r.uniform(1.4, 7.5) * (1.1 - d / 220)

        def drop(c, x=x, y=y, q=q):
            c.arc(x, y, q, 0, 7); c.fill()
        b, m = kit.mask(cv, drop, 3)
        X, Y = cv.at(b)
        nz = np.sqrt(np.clip(1 - ((X - x) ** 2 + (Y - y) ** 2) / q / q, .02, 1))
        cv.over(b, shade(((X - x) / q, (Y - y) / q, nz), np.broadcast_to(rgb("A9D8EE"), X.shape + (3,)), GLASS, None, .25), m * (.45 + .5 * (1 - nz)))
    kit.solid(cv, lambda c: (c.set_line_width(5), c.move_to(150, 302), c.curve_to(180, 286, 214, 292, 236, 300), c.stroke(), c.set_line_width(4), c.move_to(110, 312), c.curve_to(150, 302, 190, 306, 232, 314), c.stroke()), kit.plain("F2FAFD"), Mat(.6, 40, 0, .9), .8, shadow=0)
    return [(262, 262, "Oyuk ağız su sıçratır", "Hollow mouth throws water"), (1080, 292, "Gövde yüzeyde kalır", "The body stays on the surface")]


@art
def silikon(cv):
    line(cv, [(290, -10), (290, 190)]); knot(cv, 290, 184, 4.4, 5)
    w = join([(300, 270), (640, 270)], kit.curve([(640, 270), (706, 262), (746, 232), (752, 190), (736, 150), (690, 130)], 120))
    n = 500
    kit.tube(cv, w, lambda q: 6.4 * (.05 + .95 * np.clip((1 - q) * 11, 0, 1) ** .8), wire_skin(), STEEL, .4)

    def rubber(X, Y, z):
        n_, g = noise(X.shape, 40 * SS, 3, 4), noise(X.shape, 3 * SS, 4, 2)
        v = (Y - 272) / 76
        c = blend(np.broadcast_to(rgb("4E8E1E"), X.shape + (3,)), rgb("BFE86A"), step(v + .08 * n_, -.75, .55))
        c = blend(c, rgb("EAF7B8"), step(v, .55, 1.1) * .5)
        r = np.random.default_rng(5)
        fl = freckles(X, Y, 560, .8, 2.6, 7)
        c = blend(c, rgb("1E2A0C"), fl * .85); c = blend(c, rgb("F6E27A"), freckles(X, Y, 260, .8, 2.2, 9) * .8)
        e = bump(np.mod(X / 17 + .012 * np.abs(Y - 272), 1) - .5, .10) * step(X, 380, 420) * (1 - step(X, 850, 900))
        return c, -1.3 * e + .08 * g - 1.6 * bump(Y - 274 - 3 * n_, 2.5) * step(X, 420, 470) * (1 - step(X, 640, 700))
    kit.solid(cv, kit.path_points("M322,262 C330,206 380,194 470,196 C650,200 770,240 860,262 C930,268 976,250 1000,200 C1030,168 1066,190 1056,258 C1050,330 1010,362 964,352 C940,322 910,312 860,314 C740,346 600,360 470,350 C380,346 328,322 322,262 Z"), rubber, Mat(.85, 60, 0, .99, .4), .9, soft=8)
    kit.tube(cv, w[int(n * .85) - 1:], lambda q: 6.4 * (.05 + .95 * np.clip((1 - q) * 2.4, 0, 1) ** .8), wire_skin(), STEEL, .35, caps=False)
    kit.solid(cv, [(716, 135), (704, 146), (702, 164), (712, 158), (724, 142)], metal(), STEEL, .8, shadow=.2, pad=3)
    hole(cv, 750, 226, 10, "1E3A08", .7)

    def head(c):
        c.arc(286, 268, 62, 0, 7); c.fill()
    kit.solid(cv, head, lambda X, Y, z: (blend(np.broadcast_to(rgb("5F6A72"), X.shape + (3,)), rgb("2F5A1A"), step(-(Y - 262) + 5 * noise(X.shape, 26 * SS, 3), 0, 34) * .55) * (1 + .05 * noise(X.shape, 10 * SS, 4))[..., None], .35 * noise(X.shape, 14 * SS, 5, 4) + 2 * bump(np.hypot(X - 330, Y - 268) - 44, 2.4) * step(-(X - 330), 10, 24)), Mat(.85, 70, .35, .3, .4), 1., soft=6)
    ring(cv, 290, 200, 13, 4.2)
    ball(cv, 262, 256, 15, "F2E23A", .55, rgb("4A4210"), "round")
    return [(336, 270, "Burnun tam ortasından girer", "Enters the very middle of the nose"), (752, 215, "İşaretli yerde sırttan çıkar", "Comes out of the back at the mark"), (560, 330, "Gövde dümdüz", "Body dead straight"), (1030, 270, "Kuyruk en yavaş sarışta bile oynar", "Tail works on the slowest retrieve")]


@art
def egi(cv):
    line(cv, [(-10, 190), (100, 216), (226, 240)])
    for a in np.linspace(-62, 62, 9):  # the crown of barbless pins, the far ones first
        q = a * 1.05
        kit.tube(cv, kit.curve([(936, 300), (974, 300 + q * .42), (1010, 300 + q * .95), (1016, 300 + q * .95 - 12), (1004, 300 + q * .95 - 25)], 100), lambda g: 3.1 * (.06 + .94 * np.clip((1 - g) * 5, 0, 1)), wire_skin("9AA4AB"), STEEL, .3, soft=2)
    lead_ = lambda X, Y, z: (rgb("7C868D") * (1 + .08 * noise(X.shape, 14 * SS, 3, 5))[..., None], .3 * noise(X.shape, 9 * SS, 4, 4))
    kit.solid(cv, kit.path_points("M426,344 C440,380 452,410 468,432 C500,444 540,446 562,440 C552,410 536,372 522,344 Z"), lead_, LEADM, .7, 12, soft=5)
    hole(cv, 512, 424, 7, "0A0C0E", .9)

    def cloth(X, Y, z):
        n, g = noise(X.shape, 46 * SS, 5, 4), noise(X.shape, 2.4 * SS, 6, 2)
        v = (Y - 268) / 82
        c = blend(np.broadcast_to(rgb("9A1E14"), X.shape + (3,)), rgb("F2682E"), step(v + .10 * n, -.95, .25))
        c = blend(c, rgb("FFE3B0"), step(v + .08 * n, .35, 1.0) * .85)
        m = np.zeros_like(X)
        for i, q in enumerate((408, 446, 492, 536, 584, 630, 680, 728, 780, 830)):
            m = np.maximum(m, 1 - step(np.abs(X - q - 15 * np.sin((Y - 210) / 26 + i) - 5 * n), 5, 11))
        c = blend(c, rgb("4A0C08"), m * .62 * step(v, .55, .0))
        weave = np.sin(X * .95) * np.sin(Y * .95)
        gl = freckles(X, Y, 1500, .6, 1.5, 8)
        c = blend(c, rgb("FFF2C0"), gl * .75)
        return c * (1 + .05 * g)[..., None], .35 * weave + .25 * g, {"metal": .25 + .3 * gl}
    fin = lambda f: kit.solid(cv, kit.path_points(f), lambda X, Y, z: (blend(np.broadcast_to(rgb("F2E6D6"), X.shape + (3,)), rgb("C9A48A"), step(np.sin((X * .55 + Y) / 3.0), .1, 1.) * .5), .5 * np.sin((X * .55 + Y) / 3.0)), Mat(.4, 40, 0, .95, .3), .4, 5, .35, soft=4)
    fin("M516,204 C566,140 640,116 722,140 C660,160 628,180 604,214 Z")
    kit.solid(cv, kit.path_points("M248,250 C300,178 420,166 560,190 C740,226 860,276 944,300 C860,326 740,352 560,350 C400,350 292,326 248,250 Z"), cloth, Mat(.45, 40, .2, .5, .3), .85, soft=8)
    for i in range(9):
        kit.tube(cv, kit.curve([(262 + i * 3.6, 229 - i * 2.8), (266 + i * 3.6, 250 + i * .6), (262 + i * 3.6, 272 + i * 3.4)], 50), 2., kit.even_skin("5E120C"), Mat(.5), .3, soft=1.2)
    strokes(cv, [kit.curve([(560, 262), (600, 262 + q), (650, 270 + q * 2.4)], 12) for q in np.linspace(-16, 16, 15)], 2.4, "FFF3E2", Mat(.5, 40, 0, .95, .3), shadow=.2)
    ball(cv, 330, 230, 21, "FFD84A", .50, rgb("5A3A10"), "round")
    ring(cv, 240, 244, 12, 3.4)
    return [(240, 244, "Klips burundaki halkaya", "Clip to the ring on the nose"), (500, 400, "Kurşun: burnu aşağıda süzülür", "Lead: it glides nose down"), (1000, 300, "Kancasız iğne tacı", "Crown of barbless pins")]


@art
def ipek(cv):
    line(cv, [(-10, 280), (300, 280)]); r = np.random.default_rng(4)
    for col, n, w in (("D9690E", 26, 2.4), ("FF9A22", 40, 2.2), ("FFC94A", 40, 2.0), ("FFF0B4", 26, 1.5), ("FFFFFF", 9, 1.1)):
        ls = []
        for _ in range(n):
            q = float(np.clip(r.normal(0, 72), -158, 158)); e = r.uniform(.90, 1.04); a = r.uniform(-14, 14)
            ls.append(kit.curve([(332, 280 + q * .03), (440, 280 + q * .34 + a), (580, 280 + q * .92 - a), (720, 280 + q * 1.06 + a * .8), (332 + (590 - abs(q) * .5) * e, 280 + q + a * 1.4)], 40))
        strokes(cv, ls, w, col, Mat(.9, 45, .1, .95, .5), shadow=.22, soft=3, taper=False)
    for j in range(9):
        kit.tube(cv, kit.curve([(312 + j * 3.6, 267), (315 + j * 3.6, 280), (312 + j * 3.6, 293)], 40), 2.6, kit.even_skin("C8231A", .05), Mat(.6, 50, 0, .5), .35, soft=1.6)
    ring(cv, 296, 280, 11, 3)
    return [(300, 280, "1–2 m köstek", "1–2 m leader"), (700, 230, "İplikler minik dişlere dolanır; iğne yok", "Threads tangle in the tiny teeth; no hook")]


@art
def sinek(cv):
    line(cv, [(-10, 300), (310, 300)])
    at = At(330, 300, 1.15, -90)
    hook(cv, 330, 300, 1.5, "sbp", -90, 4.6)
    r = np.random.default_rng(7)
    strokes(cv, [at(kit.curve([(0, 296), (q * .4, 340), (q, 392 + r.uniform(-8, 10))], 16)) for q in r.normal(0, 9, 11)], 2.8, "8E5E2E", Mat(.4), shadow=.2)

    def body(S, A, L, R):
        n = noise(S.shape, 5 * SS, 3, 3)
        t = np.sin(S * L * .95 + A * 1.6)
        c = blend(np.broadcast_to(rgb("7A4E26"), S.shape + (3,)), rgb("4E2E14"), step(n + t * .4, -.2, 1.4))
        e = np.mod(S * 9.4 - .16 * A, 1)
        rib = bump(e - .5, .10)
        c = blend(c, rgb("F2C45A"), rib)
        return c, .8 * t + .5 * n + 2.4 * rib
    P = at([(0, 40), (0, 302)])
    strokes(cv, [[P[0] + (P[1] - P[0]) * q, P[0] + (P[1] - P[0]) * q + (r.uniform(2, 11), s * r.uniform(17, 31))] for q in r.uniform(.05, .98, 90) for s in (-1, 1)], 1.1, "A9763E", Mat(.3), shadow=0)
    kit.tube(cv, P, lambda q: 22 * (1 - .52 * q), body, Mat(.35, 30, 0, .6), .45, soft=5)
    for s in (-1, 1):  # wings of split feather
        q = at(kit.curve([(s * 5, 58), (s * 50, 150), (s * 74, 250), (s * 58, 306), (s * 24, 230), (s * 4, 74)], 200))

        def vane(X, Y, z, s=s):
            x, y = at.of(X, Y)
            b = np.sin((y * .9 - s * x * 1.5) * .95 + .7 * noise(X.shape, 20 * SS, 5))
            c = blend(np.broadcast_to(rgb("EDF2F2"), X.shape + (3,)), rgb("8FA0A6"), step(b, .1, 1.) * .55)
            return blend(c, rgb("6E7A7E"), step(noise(X.shape, 26 * SS, 6, 3), .6, 1.4) * .4), .5 * b
        kit.solid(cv, q, vane, Mat(.5, 45, 0, .95, .4), .3, 5, .35, soft=4)
        kit.tube(cv, at(kit.curve([(s * 5, 60), (s * 36, 160), (s * 62, 290)], 80)), lambda g: 2.2 * (1 - .7 * g), kit.even_skin("F7F3E6"), Mat(.6), .1)
    ls = []
    for i in range(120):  # the hackle: stiff hairs all round behind the head
        a = r.uniform(0, 360); l = r.uniform(80, 128)
        ls.append(at(kit.curve([(0, 46 + r.uniform(-7, 9)), (cos(radians(a)) * l * .5, 48 + sin(radians(a)) * 12), (cos(radians(a)) * l, 62 + sin(radians(a)) * 34)], 12)))
    strokes(cv, ls[:70], 2.0, "7A4A20", Mat(.5), shadow=.15); strokes(cv, ls[70:], 1.6, "C98E4A", Mat(.6), shadow=.12)
    kit.tube(cv, at([(0, 14), (0, 48)]), lambda q: 13 + 7 * np.sin(np.clip(q, 0, 1) * 2.2), lambda S, A, L, R: (rgb("17191C") * (1 + .2 * np.sin(S * L * 1.6))[..., None], .3 * np.sin(S * L * 1.6)), Mat(1., 80, 0, .3, .5), .4)
    ring(cv, *at.at(0, -14), 16, 4.6)
    return [(380, 300, "Baş: köstek buraya bağlanır", "Head: tie the leader here"), (400, 210, "Boyun tüyü bacakları andırır", "Hackle looks like legs"), (600, 300, "İplik gövde", "Body of thread")]


@art
def ahtapotzoka(cv):
    line(cv, [(560, -10), (560, 70)], 2.8); knot(cv, 560, 66, 5, 5)
    for q in (-1, 1):
        kit.tube(cv, kit.curve([(560 + q * 20, 388), (560 + q * 34, 460), (560 + q * 76, 506), (560 + q * 128, 498), (560 + q * 156, 462), (560 + q * 148, 418)], 300), lambda t: 8 * (.05 + .95 * np.clip((1 - t) * 6, 0, 1) ** .8), wire_skin(), STEEL, .4)
        kit.solid(cv, [(560 + q * x, y) for x, y in ((153, 440), (143, 446), (131, 462), (142, 460), (155, 456))], metal(), STEEL, .8, shadow=.2, pad=3)
    kit.tube(cv, [(560, 96), (560, 360)], 5.5, wire_skin(), STEEL, .4)
    kit.solid(cv, kit.path_points("M498,334 C530,326 590,326 622,334 C632,352 640,380 642,398 C600,408 520,408 478,398 C480,380 488,352 498,334 Z"), lambda X, Y, z: (rgb("78828A") * (1 + .09 * noise(X.shape, 18 * SS, 3, 5) - .3 * freckles(X, Y, 90, .8, 3., 4))[..., None], .35 * noise(X.shape, 9 * SS, 4, 4) - .9 * freckles(X, Y, 90, .8, 3., 4)), LEADM, .8, 22, soft=6)
    crab(cv, At(560, 210, 1.15))
    for y in (180, 236):
        kit.tube(cv, kit.curve([(442 if y > 200 else 458, y - 4), (500, y + 8), (560, y + 11), (620, y + 8), (678 if y > 200 else 662, y - 4)], 200), 2.2, kit.even_skin("DDEBF3"), Mat(1., 60, .1, .9, .6), .5, soft=3)
    ring(cv, 560, 84, 13, 4)
    return [(560, 200, "Yengeç ya da taklidi", "Crab or a copy of one"), (560, 370, "Dibe indiren kurşun", "Lead to take it down"), (700, 470, "Büyük çatal iğne", "Large double hooks")]


@art
def diptakimi(cv):
    seabed(cv)
    line(cv, [(420, -10), (420, 60)]); line(cv, [(420, 95), (420, 452)]); swivel(cv, 420, 78)
    for i, y in enumerate((170, 270, 370)):
        line(cv, [(420, y), (490, y - 6), (560, y + 4)], 1.7)
        bead(cv, 420, y, 8)
        hook(cv, 566, y + 4, .34, "sbp", -75)
        shrimp(cv, At(612, y + 34, .2, -18), head=False)
    lead(cv, 420, 490, .9)
    return [(420, 78, "Fırdöndü: ana misina", "Swivel: main line"), (500, 165, "10–20 cm yan köstek", "10–20 cm side leader"), (420, 320, "Köstek arası 25–30 cm", "25–30 cm between leaders"), (420, 490, "Kurşun dipte", "Lead on the bottom")]


@art
def gezer(cv):
    seabed(cv)
    line(cv, [(-10, 60), (120, 220), (250, 378), (336, 462), (430, 480), (512, 488)], 2.4)
    at = At(400, 476, 1, 6)

    def skin(X, Y, z):
        d = freckles(X, Y, 70, .8, 3., 6)
        return rgb("7C868D") * (1 + .10 * noise(X.shape, 12 * SS, 5, 5) - .30 * d)[..., None], .3 * noise(X.shape, 8 * SS, 6, 4) - .9 * d
    kit.solid(cv, at.path("M-60,0 C-40,-28 -20,-35 0,-35 C20,-35 40,-28 60,0 C40,28 20,35 0,35 C-20,35 -40,28 -60,0 Z"), skin, LEADM, 1., soft=6)
    for x in (-57, 57):
        hole(cv, *at.at(x, 0), 5, "06080A", .9)
    bead(cv, 490, 486, 12); swivel(cv, 530, 490, 90)
    line(cv, [(556, 490), (700, 498), (820, 492), (900, 470)], 1.8)
    hook(cv, 906, 470, .5, "sbp", -75)
    worm(cv, [(928, 474), (970, 482), (1012, 494), (1060, 499), (1104, 480)], 10.5, "A8492F", "D98E6C", "6E2216", None, 8, 4, 6)
    return [(400, 476, "Delikli kurşun misinada kayar", "Drilled lead slides on the line"), (490, 486, "Boncuk düğümü korur", "Bead protects the knot"), (530, 490, "Fırdöndü kurşunu durdurur", "Swivel stops the lead"), (760, 492, "60–150 cm ince köstek", "60–150 cm thin leader")]


@art
def samandira(cv):
    line(cv, [(-10, 20), (200, 30), (400, 66), (556, 120)], 1.8); line(cv, [(560, 236), (560, 430)], 1.8)

    def paint(X, Y, z):
        n = noise(X.shape, 14 * SS, 3, 3)
        c = blend(np.broadcast_to(rgb("F2401E"), X.shape + (3,)), rgb("FFE23A"), bump(Y - 88, 9) + bump(Y - 58, 5))
        c = blend(c, rgb("17191C"), bump(Y - 152, 4.5))
        c = blend(c, rgb("FBFBF6"), step(Y, 155, 158))
        return blend(c, rgb("1F6E9E"), bump(Y - 206, 4)) * (1 + .02 * n)[..., None], 0. * X
    kit.solid(cv, kit.path_points("M556,40 C557,34 563,34 564,40 L566,116 C578,122 592,146 591,168 C590,200 574,224 563,242 L557,242 C546,224 530,200 529,168 C528,146 542,122 554,116 Z"), paint, Mat(1., 110, 0, .45, .45), .95, soft=4)
    kit.tube(cv, [(560, 238), (560, 252)], 2.6, wire_skin(), STEEL, .2)
    water(cv, 150)
    for y, q in ((290, 15), (330, 12), (366, 9)):
        kit.solid(cv, lambda c, y=y, q=q: (c.arc(560, y, q, 0, 7), c.fill()), lambda X, Y, z, y=y, q=q: (rgb("78828A") * (1 + .10 * noise(X.shape, 8 * SS, 3, 4))[..., None], -2. * bump(X - 560 - .2 * (Y - y), 1.4) + .2 * noise(X.shape, 6 * SS, 4, 3)), LEADM, 1., soft=3)
    hook(cv, 560, 440, .3, "sbp")
    kit.solid(cv, lambda c: (c.arc(580, 526, 20, 0, 7), c.fill()), dough, Mat(.28, 25, 0, .8, .12), .95, soft=4)
    for a in (-7, -2, 3, 8):  # the stop knot
        kit.tube(cv, kit.curve([(478 + a - 2, 81), (478 + a, 91), (478 + a - 1, 101)], 30), 2.5, kit.even_skin("E2352B"), Mat(.7), .3, soft=1.4)
    strokes(cv, [[(470, 88), (460, 76)], [(488, 96), (498, 108)]], 2.6, "E2352B", shadow=0, taper=False)
    return [(478, 92, "Durdurucu derinliği belirler", "The stop sets the depth"), (560, 80, "Yalnız renkli uç görünür", "Only the coloured tip shows"), (560, 310, "Saçma kurşunlar: büyük üstte", "Split shot: big ones on top"), (575, 500, "40–60 cm köstek ve yem", "40–60 cm leader and bait")]


@art
def bombarda(cv):
    line(cv, [(-10, 120), (100, 184), (210, 250)], 2.2)

    def clear(c):
        c.move_to(208, 250); c.curve_to(270, 192, 340, 184, 420, 190); c.curve_to(490, 198, 536, 226, 562, 250); c.curve_to(536, 276, 490, 304, 420, 310); c.curve_to(340, 316, 270, 308, 208, 250); c.fill()
    b, m = kit.mask(cv, clear)
    X, Y = cv.at(b)
    wet = step(Y - 262 - 1.5 * np.sin(X / 17), -1, 1)
    c = blend(np.broadcast_to(rgb("D9EDF6"), X.shape + (3,)), rgb("4FA6D2"), wet * .85)
    z = kit.swell(m) / SS
    n = kit.slope(z * SS)
    cv.shadow(b, m, 2, 5, 6, .3)
    cv.over(b, c * (.75 + .25 * n[2])[..., None], m * (.34 + .34 * wet))
    kit.tube(cv, [(206, 250), (566, 250)], 4.2, kit.even_skin("C2D2DA"), Mat(.8, 80, .2, .8, .4), .25)
    cv.over(b, np.ones(3, np.float32), m * bump(Y - 262 - 1.5 * np.sin(X / 17), 1.4) * .85)
    r = np.random.default_rng(5)
    for _ in range(16):
        x, y, q = r.uniform(270, 510), r.uniform(268, 296), r.uniform(1.5, 4)
        d = np.hypot(X - x, Y - y); cv.over(b, np.ones(3, np.float32), m * bump(d - q, .9) * .6)
    g = shade(n, np.zeros(X.shape + (3,), np.float32) + .02, Mat(1.2, 120, .55, .1, .9))
    cv.over(b, np.clip(g, 0, 1.2), m * np.clip(g.max(-1) * 1.05 - .12, 0, .92))   # what the clear shell mirrors
    cv.over(b, np.zeros(3, np.float32) + rgb("5E8AA2"), m * step(1 - n[2], .55, .95) * .55)
    for x in (210, 560):
        kit.tube(cv, [(x - 12, 250), (x + 10, 250)], 7.5, kit.even_skin("E2352B" if x < 300 else "F2C23A", .03), Mat(.9, 80, 0, .6, .4), .3)
    water(cv, 240)
    bead(cv, 586, 252, 11); swivel(cv, 624, 254, 90)
    line(cv, [(650, 256), (740, 278), (840, 290), (940, 286)], 1.8)
    hook(cv, 946, 286, .42, "sbp", -75)
    kit.solid(cv, kit.path_points("M958,284 C980,270 1010,282 1050,298 C1080,304 1104,304 1122,298 C1100,318 1060,326 1020,314 C990,304 966,298 958,284 Z"), lure("2F6F92", "D6E2E8", 958, 1122, 296, 20, None, 7.), Mat(.9, 80, .6, .4, .4), .5, 9, .3)
    return [(400, 285, "Üçte iki su: ağırlık verir", "Two thirds water: gives weight"), (586, 252, "Boncuk ve fırdöndü", "Bead and swivel"), (800, 284, "1–2 m köstek", "1–2 m leader"), (1040, 305, "Yem yüzeye yakın", "Bait near the surface")]


@art
def surf(cv):
    water(cv, 240, 372, W, 330, .30)
    seabed(cv)
    P = kit.curve([(150, 524), (240, 292), (330, 62), (346, 18)], 400)

    def rod(S, A, L, R):
        n = noise(S.shape, 6 * SS, 3, 3)
        w = np.sin(S * L * .55 + A * 2.2) * np.sin(S * L * .55 - A * 2.2)
        c = blend(np.broadcast_to(rgb("23282D"), S.shape + (3,)), rgb("56616A"), step(w, .2, .9) * .5)
        c = blend(c, rgb("17130F"), step(.24 - S, 0, .004))
        c = blend(c, rgb("C99A5A"), step(S, .025, .03) * (1 - step(S, .14, .145)) * (.9 + .1 * n))
        c = blend(c, rgb("E2352B"), step(S, .90, .903)); c = blend(c, rgb("F6F6F0"), bump(S - .93, .006))
        return c, .25 * n * step(.15 - S, 0, .02)
    kit.tube(cv, P, lambda q: 9.5 * (1 - .78 * q) + 1.5 * step(.15 - q, 0, .01), rod, Mat(.9, 80, .1, .4, .4), .4)
    for q in (.36, .52, .66, .78, .88, .985):
        i = int(q * 399); x, y = P[i]; s = 12 * (1 - q * .62)
        kit.tube(cv, [(x, y), (x + s * 1.1, y + s * .4)], 1.8, wire_skin("4A5258"), STEEL, .2); ring(cv, x + s * 1.9, y + s * .6, s * .8, 1.9, "5A646B")
    # the reel
    kit.solid(cv, kit.path_points("M226,372 C246,366 268,374 270,392 C270,412 248,420 230,412 C216,404 214,380 226,372 Z"), lambda X, Y, z: (rgb("3A4248") * (1 + .05 * noise(X.shape, 10 * SS, 3))[..., None], -1.4 * bump(np.hypot(X - 243, Y - 393) - 12, 1.5)), DARK, .9, soft=4)
    kit.tube(cv, [(212, 372), (232, 388)], 4, wire_skin("5A646B"), STEEL, .3); kit.tube(cv, kit.curve([(262, 402), (284, 418), (290, 432)], 60), 3.2, wire_skin("5A646B"), STEEL, .3); bead(cv, 291, 436, 7, "2A2E32")
    line(cv, [(348, 20), (520, 62), (680, 180), (780, 330), (822, 440)], 1.9)
    lead(cv, 826, 482, .8)
    line(cv, [(826, 440), (880, 478), (950, 494), (1010, 496)], 1.7)
    hook(cv, 1012, 494, .35, "sbp", -75)
    worm(cv, [(1028, 494), (1054, 502), (1078, 506), (1104, 498)], 8.5, "A8492F", "D98E6C", "6E2216", None, 7, 5, 5)
    return [(345, 25, "Dik kamış: vuruşu ucundan izleyin", "Rod upright: watch the tip"), (620, 150, "8–10 m şok misina", "8–10 m shock leader"), (826, 470, "80–150 g kurşun", "80–150 g lead"), (930, 490, "1–2 m köstek", "1–2 m leader")]


@art
def igne(cv):
    hook(cv, 330, 60, 1.5)
    for i, (k, t) in enumerate(((.3, "No 16"), (.45, "No 8"), (.62, "No 1"), (.85, "4/0"))):
        x = 665 + i * 122
        hook(cv, x, 170, k, "sbp", 0, 7.2)

        def word(c, t=t, x=x, k=k):
            c.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); c.set_font_size(30)
            e = c.text_extents(t); c.move_to(x + 30 * k + 14 - e.width / 2, 140); c.show_text(t)
        b, m = kit.mask(cv, word)
        cv.over(b, np.zeros(3, np.float32) + rgb("2B2F33"), m)
    return [(330, 45, "Göz: misina buraya", "Eye: the line goes here"), (330, 250, "Sap", "Shank"), (430, 535, "Kıvrım", "Bend"), (522, 330, "Tırnak: ezilirse balık kolay bırakılır", "Barb: flatten it for easy release"), (882, 235, "Numara büyüdükçe iğne küçülür; 1/0'dan sonra büyür", "Higher number, smaller hook; from 1/0 it grows")]


# ---- the bread rigs of the grey mullet, and what else hangs between rod and fish
def twisted(col="8E989F", turn=1.3):
    """Steel strand: thin wires laid round each other."""
    return lambda S, A, L, R: (rgb(col) * (1 + .16 * np.sin(S * L * turn + A * 2.5))[..., None], .3 * np.sin(S * L * turn + A * 2.5))


def leaden(seed=5, col="7C868D", shine=0.):
    """Cast lead: dull, pitted; with [shine] scraped bright."""
    def f(X, Y, z):
        n, d = noise(X.shape, 12 * SS, seed, 5), freckles(X, Y, int(X.size / SS / SS / 260), .8, 3., seed + 1) * (1 - shine)
        return blend(np.broadcast_to(rgb(col), X.shape + (3,)), rgb("B4BEC5"), shine * np.ones(X.shape)) * (1 + .10 * n * (1 - shine) - .30 * d)[..., None], .30 * n * (1 - .8 * shine) - .9 * d
    return f


def olive(cv, x, y, k=1., rot=0.):
    """A drilled lead."""
    at = At(x, y, k, rot)
    kit.solid(cv, at.path("M-60,0 C-40,-28 -20,-35 0,-35 C20,-35 40,-28 60,0 C40,28 20,35 0,35 C-20,35 -40,28 -60,0 Z"), leaden(), LEADM, 1., soft=6)
    for q in (-57, 57):
        hole(cv, *at.at(q, 0), 5 * k, "06080A", .9)


def shot(cv, x, y, r, rot=0.):
    """Split shot pinched on the line."""
    a, b = cos(radians(rot)), sin(radians(rot))
    kit.solid(cv, lambda c: (c.arc(x, y, r, 0, 7), c.fill()), lambda X, Y, z: (rgb("78828A") * (1 + .10 * noise(X.shape, 8 * SS, 3, 4))[..., None], -.17 * r * bump((X - x) * a + (Y - y) * b, r * .11) + .2 * noise(X.shape, 6 * SS, 4, 3)), LEADM, 1., soft=3)


def brass(X, Y, z):
    return rgb("D8AC4C") * (1 + .05 * noise(X.shape, 6 * SS, 3))[..., None], .03 * noise(X.shape, 5 * SS, 4, 3)


def snap(cv, x, y, k=1., rot=0.):
    """A clip of bent wire with its brass lock; hangs from x, y."""
    at = At(x, y, k, rot)
    kit.tube(cv, at(join(kit.curve([(0, -4), (-13, 14), (-17, 44), (-15, 78), (0, 98)], 120), kit.curve([(0, 98), (15, 78), (17, 46), (12, 22), (4, 14)], 120))), 3.1 * k, wire_skin("A9B3BA"), STEEL, .35, soft=2.5, caps=False)
    kit.solid(cv, at.path("M-22,20 L20,20 C24,20 24,24 24,28 L24,42 C24,46 22,48 19,48 L-20,48 C-24,48 -25,45 -25,42 L-25,26 C-25,22 -24,20 -22,20 Z"), brass, BRASS, .5, 5 * k, soft=2.5)


def stuck(cv, x, y, k, rot, skin, w=17, h=34, seed=1):
    """Bread or dough pressed over a shank: hides the middle of it."""
    at = At(x, y, k, rot)
    kit.solid(cv, at(torn(f"M{-w},{-h * .6} C{-w * .5},{-h} {w * .5},{-h} {w},{-h * .6} C{w * 1.25},{h * .1} {w * 1.1},{h * .7} {w * .4},{h} C{-w * .2},{h * 1.1} {-w},{h * .8} {-w * 1.1},{h * .2} Z", 2.4, seed)), skin, Mat(.06, 15, 0, .75, .04), .42, 7 * k, .3, soft=3, pad=4)


def bread_roll(cv, x, y, k=1., rot=0., n=6, come=((-470, -30), (-400, -52))):
    """The Cyprus rig ready to cast: a cork, a slice of bread rolled round it crust inwards, the line wound over it and the hooks stuck in.
    [come]: the way of the line to it, in its own measure."""
    at = At(x, y, k, rot)

    def cork(S, A, L, R):
        g, m = noise(S.shape, 7 * SS, 4, 3), noise(S.shape, 26 * SS, 5, 4)
        c = blend(np.broadcast_to(rgb("D3A56C"), S.shape + (3,)), rgb("A9743C"), step(m + .4 * g, -.4, 1.6))
        d = step(g - .3 * m, 1.0, 1.7)
        return blend(c, rgb("4E2F16"), d * .8), .25 * g - 1.3 * d
    kit.tube(cv, at([(-385, 0), (385, 0)]), 42 * k, cork, Mat(.14, 20, 0, .4, .06), .45, caps=False, soft=5)
    kit.solid(cv, at(torn("M-312,-88 C-240,-108 -120,-101 0,-106 C120,-101 230,-110 306,-92 C330,-60 334,60 308,94 C220,108 110,100 0,107 C-120,101 -230,110 -310,92 C-334,60 -334,-60 -312,-88 Z", 4.5 * k, 4)), crumb, Mat(.06, 15, 0, .75, .04), .92, soft=8)

    def face(X, Y, z):  # the end of the roll: crumb, and the dark crust turning inwards to the cork
        a, b = at.of(X, Y)
        u, v = (a - 306) / 31, b / 91
        r, t = np.hypot(u, v), np.arctan2(v, u) / (2 * pi) % 1
        nn = noise(X.shape, 9 * SS, 3, 3)
        c, h = crumb(X, Y, z)
        w = (r - .46) / .27 - t + .06 * nn
        ring_ = bump(w - np.round(w), .13) * step(r, .44, .50) * (1 - step(r, .93, 1.))
        c = blend(c, rgb("9A5A24"), ring_ * .92) * (.93 + .07 * step(-r, -1., -.5))[..., None]
        k_ = 1 - step(r, .42, .46)
        return blend(c, rgb("C2925A") * 1.0, k_), .5 * h * (1 - k_) - 2.2 * ring_ + 3 * k_
    kit.solid(cv, at(np.stack([306 + 31 * np.cos(q := np.linspace(0, 2 * pi, 120)), 91 * np.sin(q)], 1)), face, Mat(.08, 15, 0, .7, .04), .25, 5 * k, .22, soft=4)
    kit.tube(cv, at([(320, 0), (392, 0)]), 40 * k, cork, Mat(.14, 20, 0, .4, .06), .3, caps=False, soft=4)
    kit.solid(cv, at(np.stack([392 + 12 * np.cos(q), 40 * np.sin(q)], 1)), lambda X, Y, z: (rgb("E2BA84") * (1 + .10 * noise(X.shape, 8 * SS, 6, 4))[..., None], .3 * noise(X.shape, 5 * SS, 7, 3)), Mat(.1), .2, 3 * k, .1, soft=2)
    step_ = 560 / n
    xs = [-282 + (i + .5) * step_ for i in range(n)]
    w = max(1.5, 2.3 * k)
    if come:
        line(cv, at([*come, (-340, -66), (-300, -96)]), w)
    for i, q in enumerate(xs):  # one turn of the body, and the hook on it
        line(cv, at([(q - 34, -103), (q - 20, -62), (q - 2, 0), (q + 14, 60), (q + 26, 104)]), w)
    for i, q in enumerate(xs):
        e, r = at.at(q - 12, -58 + 22 * (i % 2)), rot - 6 + 9 * (i % 2)
        hook(cv, *e, .46 * k, "sbp", r)
        m = At(*e, k, r).at(0, 48)
        stuck(cv, *m, k, r, crumb, 15, 25, 3 + i)
    return at


def open_rig(cv, x, y, n=6, gap=46, k=.27, w=1.8, left=120):
    """The same rig before baiting: small hooks close together on one line."""
    line(cv, [(x - left, y), (x + (n - 1) * gap + 40, y)], w)
    for i in range(n):
        knot(cv, x + i * gap, y + 3, 3.2, 2)
        hook(cv, x + i * gap, y + 9, k, "sbp")


@art
def kibris(cv):
    line(cv, [(-10, 64), (92, 64)], 2.2); swivel(cv, 116, 64, 90)
    open_rig(cv, 300, 64, 6, 62, .30, 1.9, 160)
    bread_roll(cv, 600, 344, 1.0, 0, come=((-612, -150), (-470, -92)))
    return [(548, 100, "Açık hali: tek misinada sık dizili, en çok 6 iğne", "Opened: hooks close together on one line, 6 at most"), (225, 344, "Mantar ya da sünger yüzdürür", "Cork or foam keeps it afloat"), (905, 385, "Kabuk içte, beyaz iç dışta", "Crust inside, white crumb outside"),
            (515, 285, "Misina ekmeği sarar, dağıtmaz", "The line wraps the bread and holds it"), (727, 412, "Saplar ekmeğe batık, uçlar açıkta", "Shanks buried, points bare")]


def dough_ball(cv, x, y, r, n=6, k=.42, reach=1.42, start=-62, sweep=304):
    """Dough round the body of a rig, the hooks pushed into it from all sides on short snoods that come from the knot above."""
    top = (x, y - r * 1.72)
    ang = [start + sweep * i / (n - 1) for i in range(n)]
    for a in ang:
        c, s = cos(radians(a)), sin(radians(a))
        e = (x + c * r * reach, y + s * r * reach)
        o = (e[0] + c * 25 * k, e[1] + s * 25 * k)   # the far side of the eye
        m = (x + c * r * reach * 1.13 + (12 if c > 0 else -12), (e[1] + top[1]) / 2 - r * .12)
        line(cv, [top, ((top[0] + m[0]) / 2, top[1] + (m[1] - top[1]) * .25), m, o] if s > -.6 else [top, ((top[0] + o[0]) / 2, (top[1] + o[1]) / 2 - 7), o], 1.7)
        hook(cv, *e, k, "sbp", np.degrees(np.arctan2(c, -s)))
    kit.solid(cv, torn(np.stack([x + r * 1.03 * np.cos(q := np.linspace(0, 2 * pi, 200)), y + r * .97 * np.sin(q)], 1), 4, 6), lump(x, y, r), Mat(.28, 25, 0, .8, .12), .9, soft=7)
    for a in ang:
        q = At(x, y, 1).at(cos(radians(a)) * r * .97, sin(radians(a)) * r * .93); hole(cv, *q, 7, "8A6A3A", .5)
    return top


def lump(x, y, r):
    """Kneaded bread, with the marks of the fingers."""
    def f(X, Y, z):
        n, w, g = noise(X.shape, 60 * SS, 3, 4), noise(X.shape, 22 * SS, 4, 4), noise(X.shape, 3 * SS, 5, 2)
        c = blend(np.broadcast_to(rgb("F3E2B6"), X.shape + (3,)), rgb("D9BC82"), step(w + n, -.6, 2.))
        c = blend(c, rgb("A98A54"), freckles(X, Y, 200, .7, 2.4, 6) * .5)
        d = sum(bump(np.hypot(X - x - r * a, (Y - y - r * b) * .8) - r * .24, r * .09) * .8 for a, b in ((-.36, -.2), (.34, .26), (.22, -.44)))
        return c, 1.8 * w + .25 * g - 2.0 * d
    return f


@art
def kibrishamur(cv):
    x, y, r = 400, 312, 98
    line(cv, [(x, -10), (x, 62)], 2.3); ring(cv, x, 74, 11, 3)
    line(cv, [(x, 86), (x, y - 60)], 2.6)
    line(cv, [(x, y + 60), (x, 500)], 2.2)
    t = dough_ball(cv, x, y, r)
    bead(cv, *t, 7); ring(cv, x, 508, 9, 2.6)
    # the bare rig beside it
    x = 860
    line(cv, [(x, -10), (x, 40)], 2.2); ring(cv, x, 52, 11, 3); line(cv, [(x, 64), (x, 446)], 2.4)
    for i, yy in enumerate((116, 176, 236)):
        for d in (-1, 1):
            w = 178 - i * 62
            line(cv, [(x, yy), (x + d * w * .45, yy - 7), (x + d * w * .85, yy + 8), (x + d * w, yy + 36)], 1.6)
            hook(cv, x + d * w, yy + 46, .30, "sbp", 0)
        bead(cv, x, yy, 6.5)
    lead(cv, x, 498, .85)
    return [(400, 74, "Üst halka: ana misina", "Top ring: main line"), (400, 330, "Ceviz kadar sıkı hamur", "Firm dough, the size of a walnut"), (539, 312, "İğneler dört yandan hamura batar", "Hooks go in from all sides"),
            (400, 508, "Alt halka: dipte kurşun", "Bottom ring: a lead for the bottom"), (958, 112, "Açık hali: 5–10 cm köstekler", "Opened: snoods of 5–10 cm")]


@art
def kibrisdip(cv):
    seabed(cv)
    line(cv, [(-10, 90), (90, 260), (170, 400), (236, 480)], 2.4)
    olive(cv, 292, 486, .92, 4); line(cv, [(344, 489), (366, 490)], 2.2)
    bead(cv, 372, 490, 11); swivel(cv, 410, 491, 90)
    bread_roll(cv, 800, 236, .56, -4, come=())
    line(cv, [(436, 490), (486, 474), (524, 410), (556, 300), (590, 222), (629, 194)], 2.0)
    r = np.random.default_rng(4)
    for i in range(20):  # crumbs drifting down to the bottom
        a, b, s = r.uniform(620, 1050), r.uniform(320, 480), r.uniform(2.2, 5.5)
        kit.solid(cv, lambda c, a=a, b=b, s=s: (c.arc(a, b, s, 0, 7), c.fill()), kit.plain("F5E7C4", .08, 4, .3), MATT, .8, shadow=.1, soft=2, pad=3)
    return [(292, 486, "Gezer kurşun dibe oturur", "Running lead lies on the bottom"), (410, 491, "Boncuk ve fırdöndü", "Bead and swivel"), (530, 370, "30–50 cm köstek: yem bu kadar yükselir", "30–50 cm leader: how high the bait rises"),
            (800, 236, "Mantar, ekmeği dipten kaldırır", "The cork lifts the bread off the bottom"), (840, 420, "Dökülen kırıntı sürüyü toplar", "Falling crumbs gather the shoal")]


def pinch(cv, x, y, s, seed=1):
    """A bit of bread squeezed on at the top, fluffy below."""
    at = At(x, y, s)
    kit.solid(cv, at(torn("M-12,-46 C-4,-54 8,-54 14,-46 C18,-24 40,-14 48,8 C56,34 34,54 4,54 C-30,54 -52,36 -46,8 C-42,-14 -18,-24 -12,-46 Z", 3.2, seed)), crumb, Mat(.06, 15, 0, .75, .04), .85, soft=4)


@art
def sacakli(cv):
    line(cv, [(-10, 24), (200, 30), (380, 58), (478, 86)], 2.0)
    swivel(cv, 502, 97, -66)
    line(cv, [(526, 108), (560, 124), (600, 146)], 2.0)
    kit.solid(cv, torn("M560,112 C600,84 690,82 728,108 C760,132 752,186 716,206 C676,226 600,222 566,200 C534,176 532,136 560,112 Z", 7, 3), crumb, Mat(.06, 15, 0, .75, .04), .8, soft=7)
    for a in (-1, 0, 1):
        kit.tube(cv, kit.curve([(596 + a * 6, 100), (610 + a * 7, 150), (604 + a * 6, 212)], 60), 1.7, kit.even_skin("5E90B4"), Mat(.8, 60, .1, .8, .4), .35, soft=1.6)
    water(cv, 150, deep=330)
    ends = ((470, 300, [(606, 212), (572, 236), (500, 252), (470, 290)]), (640, 384, [(620, 216), (640, 260), (646, 320), (640, 374)]), (830, 286, [(660, 214), (720, 226), (806, 236), (830, 276)]))
    for i, (x, y, p) in enumerate(ends):
        line(cv, p, 1.8)
        hook(cv, x, y + 6, .44, "sbp"); pinch(cv, x + 4, y + 82, .74, 4 + i)
        hook(cv, x, y + 6, .44, "p")
    bead(cv, 616, 214, 8)
    return [(502, 97, "Fırdöndü: ana misina", "Swivel: main line"), (660, 140, "İri ekmek yüzdürür ve çağırır", "The big piece floats and attracts"), (806, 238, "15–25 cm, farklı boyda köstekler", "15–25 cm snoods, each a different length"), (644, 470, "Uçlarda fındık kadar ekmek", "Hazelnuts of bread on the hooks")]


def weed(cv, x0, x1, y=524, n=34, tall=120, seed=3):
    r = np.random.default_rng(seed)
    for col in ("3E6B2A", "5C8A36", "2F5524"):
        ls = []
        for _ in range(n // 3):
            x, h, b = r.uniform(x0, x1), tall * r.uniform(.5, 1.), r.uniform(-26, 34)
            ls.append(kit.curve([(x, y + r.uniform(0, 14)), (x + b * .2, y - h * .5), (x + b, y - h)], 26))
        strokes(cv, ls, 7, col, Mat(.45, 40, 0, .6, .2), shadow=.25, soft=3)


def foil(cv, x, y, k=1., rot=0.):
    """A floater of cork painted and wrapped in glitter, threaded on the leader."""
    at = At(x, y, k, rot)

    def skin(X, Y, z):
        a, b = at.of(X, Y)
        g = rnd(np.floor(X / 3.4), np.floor(Y / 3.4), 5)
        c = blend(np.broadcast_to(rgb("F2541E"), X.shape + (3,)), rgb("F9E25A"), step(a, -6, -2) * (1 - step(a, 26, 30)))
        c = blend(c, rgb("E9F3F8"), step(g, .72, .8) * .8)
        return c, .9 * (g - .5), {"metal": .25 + .5 * step(g, .72, .8)}
    kit.solid(cv, at.path("M-52,0 C-46,-24 -20,-34 8,-32 C34,-30 50,-16 54,0 C50,16 34,30 8,32 C-20,34 -46,24 -52,0 Z"), skin, Mat(.9, 90, .3, .5, .4), 1., soft=5)
    for q in (-50, 52):
        hole(cv, *at.at(q, 0), 4.5 * k, "200A04", .85)


def fillet(cv, at, seed=3):
    """A strip cut from the side of a fish, from 0, 0 to 210, 24."""
    kit.solid(cv, at.path("M-14,-14 C10,-30 60,-26 110,-10 C150,2 186,14 214,26 C170,32 120,28 80,20 C40,14 0,14 -14,-14 Z"), lure("2F6F92", "DCE6EA", at.at(-14, 0)[0], at.at(214, 0)[0], at.at(100, 4)[1], 24 * at.k, None, 8.), Mat(.9, 80, .55, .45, .4), .5, 11 * at.k, .35, soft=4)


@art
def mantarli(cv):
    seabed(cv); weed(cv, 520, 1130)
    line(cv, [(-10, 40), (110, 230), (220, 400), (262, 452)], 2.4)
    swivel(cv, 276, 470, -40); line(cv, [(276, 480), (276, 486)], 1.6); lead(cv, 262, 514, .62, 10)
    line(cv, [(294, 484), (400, 470), (520, 380), (620, 306), (704, 290)], 1.9)
    foil(cv, 762, 288, 1.05, -2)
    kit.tube(cv, [(824, 280), (824, 296)], 3.2, kit.even_skin("E2352B"), Mat(.7), .3, soft=1.4)
    line(cv, [(816, 288), (862, 290)], 1.9)
    hook(cv, 868, 290, .50, "sbp", -84)
    line(cv, [(880, 292), (950, 316), (1010, 322)], 1.7); hook(cv, 1012, 322, .36, "sbp", -80)
    fillet(cv, At(930, 300, .98, 6)); hook(cv, 868, 290, .50, "p", -84); hook(cv, 1012, 322, .36, "p", -80)
    return [(262, 505, "Kurşun dipte", "Lead on the bottom"), (520, 380, "30–60 cm köstek", "30–60 cm leader"), (762, 288, "Parlak mantar yemi yükseltir", "Bright cork lifts the bait"), (824, 288, "Durdurucu düğüm", "Stop knot"), (1000, 330, "Yem otun üstünde, iki iğnede", "Bait clear of the weed, on two hooks")]


@art
def hirsizli(cv):
    x0, y0, k = 170, 60, .84
    line(cv, [(-10, 176), (90, 250), (156, 306)], 2.3)
    hook(cv, 164, 312, .58, "sbp", -84); hook(cv, 760, 262, .52, "sbp", -84)
    cv.paste(fish("sardalya").resize((int(W * k), int(H * k)), Image.LANCZOS), x0, y0)
    hook(cv, 164, 312, .58, "p", -84); hook(cv, 760, 262, .52, "p", -84)
    hole(cv, 312, 252, 6, "14201E"); hole(cv, 896, 212, 6, "14201E", .4)
    kit.tube(cv, kit.curve([(180, 316), (290, 350), (470, 346), (640, 306), (754, 263)], 300), 2.6, twisted("7FA9C2"), Mat(.7, 60, .2, .8, .4), .4, caps=False)
    hook(cv, 760, 262, .52, "s", -84); hole(cv, 800, 268, 8, "14201E", .6)
    for i in range(6):
        kit.tube(cv, kit.curve([(172 + i * 4.4, 304), (175 + i * 4.4, 314), (173 + i * 4.4, 323)], 30), 1.9, kit.even_skin("5E90B4"), Mat(.8, 60, .1, .8, .4), .3, soft=1.2)
    return [(300, 278, "Baş iğnesi: alttan girer, üstten çıkar", "Head hook: in below, out on top"), (470, 346, "Kısa bağ: gövde boyunca gevşek", "Short link, slack along the body"), (890, 250, "Hırsız: kuyruğa yakın ikinci iğne", "Stinger: second hook near the tail"), (1072, 296, "Kuyruğu ısıran burada yakalanır", "Tail biters are caught here")]


def zoka_(cv, x, y, k, d, shine=.7):
    """A hook with a body of bright lead cast round its shank; [d]: the body's outline from the eye down."""
    hook(cv, x, y, k, "sbp", 0, 7.2)
    at = At(x, y, k)
    kit.solid(cv, at.path(d), leaden(6, "7C868D", shine), Mat(.7, 80, .62, .2, .25, .3, side=.15), .95, soft=5)
    ring(cv, *at.at(0, -13), 12 * k, 4.6 * k)


GARLIC = "M-6,10 C-16,34 -46,48 -48,84 C-50,122 -24,140 0,142 C24,140 50,122 48,84 C46,48 16,34 6,10 Z"
NUT = "M-7,12 C-38,18 -44,46 -44,60 C-44,86 -24,104 0,104 C24,104 44,86 44,60 C44,46 38,18 7,12 Z"
SLUG = "M-7,8 C-18,24 -24,60 -24,98 C-24,140 -14,176 0,188 C14,176 24,140 24,98 C24,60 18,24 7,8 Z"


@art
def zokali(cv):
    x = 330
    line(cv, [(x, -10), (x, 56)], 2.3); knot(cv, x, 58)
    hook(cv, x, 84, 1.02, "sbp", 0, 7.2)
    fillet(cv, At(x + 40, 400, 1.75, 14))
    line(cv, [(x + 4, 246), (x - 44, 330), (x - 16, 420), (x + 80, 462), (x + 196, 448)], 2.2)
    hook(cv, x, 84, 1.02, "p", 0, 7.2)
    kit.tube(cv, At(x, 84, 1.02)(arc(68, 250, 68, 100, -4)), 7.7, wire_skin(), STEEL, .4)
    hook(cv, x + 206, 450, .44, "sbp", -76); hole(cv, x + 250, 456, 7, "14201E", .5)
    at = At(x, 84, 1.02)
    kit.solid(cv, at.path(GARLIC), leaden(6, "7C868D", .7), Mat(.7, 80, .62, .2, .25, .3, side=.15), .95, soft=5)
    ring(cv, *at.at(0, -13), 12, 4.6)
    for q, d in ((790, NUT), (930, GARLIC), (1070, SLUG)):
        zoka_(cv, q, 130, .66, d)
    return [(330, 170, "Kurşun gövde: parıltısı çağırır", "Lead body: its shine attracts"), (450, 425, "Yaprak yem kıvrımda", "Fish strip on the bend"), (590, 420, "Hırsız iğne", "Stinger hook"), (790, 170, "Fındık", "Hazelnut"), (930, 190, "Sarımsak", "Garlic"), (1070, 205, "Sülük", "Leech")]


@art
def telli(cv):
    y = 170
    line(cv, [(-10, y), (120, y)], 2.4); swivel(cv, 146, y, 90, 1.2)
    P = kit.curve([(172, y), (330, y + 10), (500, y + 6), (640, y)], 400)
    kit.tube(cv, P, 3.4, twisted("9AA4AB", 1.1), STEEL, .4, caps=False)
    for a, b in ((184, 236), (584, 634)):  # crimps
        kit.tube(cv, [(a, y + (1 if a < 300 else 2)), (b, y + (2 if a < 300 else 0))], 7, kit.even_skin("D8AC4C", .04, rough=.3), BRASS, .4, soft=3)
    swivel(cv, 664, y, 90, 1.0); snap(cv, 690, y, .92, -90)
    hook(cv, 792, y, .92, "sbp", -90 + 14, 8)
    fillet(cv, At(918, 212, 1.24, 10)); hook(cv, 792, y, .92, "p", -90 + 14, 8)
    # the strand under a glass
    cx, cy, r = 400, 400, 112
    line(cv, [(400, 184), (400, 284)], 1.3, "9AA4AB")
    kit.solid(cv, lambda c: (c.arc(cx, cy, r, 0, 7), c.fill()), kit.plain("DCEBF2", .01), Mat(.4, 60, 0, .9, .3), .1, 6, .4, soft=7)
    clip = np.zeros_like(cv.a); b = cv.cut(cx - r, cy - r, cx + r, cy + r); X, Y = cv.at(b); clip[b] = np.clip((r - 6 - np.hypot(X - cx, Y - cy)) * SS, 0, 1)
    keep = cv.c.copy(), cv.a.copy()
    for ph in range(7):  # seven wires laid round each other
        t = np.linspace(-150, 150, 260); q = ph * 2 * pi / 7
        for i in range(0, 260 - 26, 26):
            u = t[i:i + 28]; a = u / 34 + q
            if np.cos(a).mean() > -.15:
                kit.tube(cv, np.stack([cx + u, cy + 34 * np.sin(a)], 1), 13.5, wire_skin("AEB8BF", 3 + ph), STEEL, .35, caps=False, soft=3)
    m = clip[..., None]
    cv.c[:], cv.a[:] = cv.c * m + keep[0] * (1 - m), cv.a * clip + keep[1] * (1 - clip)
    ring(cv, cx, cy, r, 6, "6E7A82")
    return [(146, y, "Fırdöndü burulmayı önler", "The swivel stops twist"), (330, 180, "10–20 cm çelik tel", "10–20 cm of steel wire"), (740, y, "Klips: iğne çabuk değişir", "Snap: change hooks quickly"), (400, 400, "İnce tellerden örülü, diş kesemez", "Many fine wires: teeth cannot cut it"), (980, 215, "Uzun saplı iğne ve yem", "Long-shank hook and bait")]


@art
def uzunolta(cv):
    line(cv, [(-10, 40), (60, 92), (100, 134)], 2.4)
    swivel(cv, 116, 152, -40, 1.1)
    line(cv, [(118, 172), (112, 250), (112, 330)], 1.9); lead(cv, 112, 384, 1.05)
    line(cv, [(134, 166), (180, 214), (246, 283)], 2.1)
    x0, y0, k = 236, 62, .80
    pts = ((256, 288, .52), (530, 290, .46), (740, 284, .46))
    for x, y, q in pts:
        hook(cv, x, y, q, "sbp", -82)
    cv.paste(fish("zargana").resize((int(W * k), int(H * k)), Image.LANCZOS), x0, y0)
    kit.tube(cv, kit.curve([(262, 290), (380, 306), (462, 316), (530, 292), (640, 300), (740, 286)], 400), 2.7, twisted("8E989F", 1.2), STEEL, .4, caps=False)
    for x, y, q in pts:
        hook(cv, x, y, q, "p", -82)
        if x > 300:
            hook(cv, x, y, q, "s", -82); hole(cv, x + 100 * q / .46, y + 14, 7, "14201E", .6)
    return [(112, 384, "Kurşun kısa ayrı köstekte", "Lead on its own short snood"), (180, 214, "Uzun köstek: yem serbest süzülür", "Long leader: the bait glides freely"), (400, 308, "25–30 cm çelik tel", "25–30 cm of steel wire"), (655, 224, "Art arda üç iğne", "Three hooks in a row"), (900, 292, "Bütün zargana", "A whole garfish")]


def slider(cv, x, y, k=1.):
    """A big sliding float, sitting at y in the water."""
    at = At(x, y, k)

    def paint(X, Y, z):
        a, b = at.of(X, Y)
        c = blend(np.broadcast_to(rgb("F2541E"), X.shape + (3,)), rgb("F9F6EC"), step(b, 0, 3))
        c = blend(c, rgb("17191C"), bump(b + 2, 4)); c = blend(c, rgb("1F6E9E"), bump(b - 44, 5))
        return c * (1 + .02 * noise(X.shape, 14 * SS, 3, 3))[..., None], 0. * X
    kit.tube(cv, at([(0, -50), (0, -128)]), 4.6 * k, lambda S, A, L, R: (blend(np.broadcast_to(rgb("F2401E"), S.shape + (3,)), rgb("FFE23A"), step(np.sin(S * 14), -.1, .1)), 0.), Mat(.9, 90, 0, .5, .4), .3)
    kit.solid(cv, at.path("M-7,-62 C-34,-54 -46,-28 -46,0 C-46,36 -22,70 -7,92 L7,92 C22,70 46,36 46,0 C46,-28 34,-54 7,-62 Z"), paint, Mat(1., 110, 0, .45, .45), .95, soft=5)
    ring(cv, *at.at(0, 98), 7 * k, 2.4 * k)


@art
def canlisamandira(cv):
    line(cv, [(-10, 22), (170, 26), (320, 60), (398, 108)], 2.0)
    for a in (-8, -3, 2, 7):
        kit.tube(cv, kit.curve([(262 + a - 2, 34), (262 + a, 44), (262 + a - 1, 55)], 30), 2.8, kit.even_skin("E2352B"), Mat(.7), .3, soft=1.4)
    bead(cv, 306, 56, 7.5, "2A7AD8")
    line(cv, [(400, 240), (400, 296)], 2.0); slider(cv, 400, 142, 1.)
    water(cv, 146, deep=400)
    olive(cv, 400, 330, .52, 90); bead(cv, 400, 370, 7); swivel(cv, 400, 398, 0, .95)
    line(cv, [(400, 422), (440, 470), (540, 450), (640, 352), (709, 288)], 1.9)
    x0, y0, k = 660, 250, .42
    hook(cv, 716, 292, .40, "s", -56)
    cv.paste(fish("istavrit").resize((int(W * k), int(H * k)), Image.LANCZOS), x0, y0)
    hook(cv, 716, 292, .40, "bp", -56); hole(cv, 780, 326, 5, "14201E", .7)
    return [(262, 44, "Durdurucu: derinliği ayarlar", "Stop: sets the depth"), (400, 142, "Kayan iri şamandıra", "Big sliding float"), (400, 330, "Kurşun, boncuk, fırdöndü", "Lead, bead, swivel"), (590, 404, "40–60 cm kalın köstek", "40–60 cm thick leader"), (812, 292, "Sırttan tek iğne: yem yüzer", "One hook in the back: it swims")]


@art
def yemlikli(cv):
    seabed(cv)
    line(cv, [(-10, 60), (120, 230), (210, 350), (258, 392)], 2.4)
    at = At(400, 432, 1., 8)
    ring(cv, *at.at(-142, -18), 9, 2.8)

    def mash(X, Y, z):
        n, g = noise(X.shape, 16 * SS, 3, 5), noise(X.shape, 4 * SS, 4, 3)
        a, b = freckles(X, Y, 420, 1.6, 5., 5), freckles(X, Y, 120, 3., 7., 8)
        c = blend(np.broadcast_to(rgb("9A6A36"), X.shape + (3,)), rgb("D8AE68"), step(n + .5 * g, -.6, 1.6))
        c = blend(c, rgb("5A3718"), a * .55); c = blend(c, rgb("F4C22E"), b * .9)
        return c, 1.4 * n + .7 * g + 2.2 * b
    kit.solid(cv, at(torn("M-114,-48 C-60,-56 60,-56 114,-48 C126,-20 126,20 114,50 C60,58 -60,58 -114,50 C-126,20 -126,-20 -114,-48 Z", 4, 3)), mash, Mat(.1, 18, 0, .5, .05), .9, soft=6)
    for s in (-1, 1):  # the cage: wires wound both ways over it, and a hoop at each end
        for i in range(-3, 9):
            t = np.linspace(-1, 1, 60)
            q = np.stack([-128 + i * 32 + s * 24 * t + 14, 59 * np.sin(t * pi / 2)], 1)
            q = q[(q[:, 0] > -118) & (q[:, 0] < 118)]
            if len(q) > 8:
                kit.tube(cv, at(q), 2.3, wire_skin("9AA4AB"), STEEL, .45, caps=False, soft=2.5)
    for u in (-118, 118):
        kit.tube(cv, at(np.stack([u + 13 * np.cos(q := np.linspace(0, 2 * pi, 90)), 65 * np.sin(q)], 1)), 3.6, wire_skin("9AA4AB"), STEEL, .4, caps=False, soft=3)
    kit.solid(cv, at.path("M-96,40 L96,40 C102,40 104,44 104,48 L104,62 C104,68 100,70 96,70 L-96,70 C-102,70 -104,66 -104,62 L-104,48 C-104,44 -102,40 -96,40 Z"), leaden(), LEADM, .5, 7, soft=4)
    kit.tube(cv, at(kit.curve([(-134, -18), (-124, -10), (-116, 0)], 30)), 2.6, wire_skin("9AA4AB"), STEEL, .3)
    swivel(cv, *at.at(152, 0), 98)
    line(cv, [at.at(178, 4), (640, 474), (740, 470), (812, 452)], 1.9, "4E8A3C")
    hook(cv, 822, 452, .56, "sbp", -84)
    kit.tube(cv, kit.curve([(890, 456), (950, 474), (990, 480), (1074, 486)], 120), 1.7, kit.even_skin("5C9A46"), Mat(.4), .3)
    for i in range(3):
        kernel(cv, 1000 + i * 30, 482 + i * 1.5, -86, .62)
    return [(400, 420, "Tel kafes: ıslak yemleme dolu", "Wire cage packed with damp groundbait"), (396, 488, "Kurşun şerit ağırlık verir", "The lead strip gives weight"), (556, 456, "Fırdöndü", "Swivel"), (700, 473, "15–60 cm köstek", "15–60 cm leader"), (1030, 484, "Tek iğne, yem kafesin yanında", "One hook, the bait beside the cage")]


@art
def dropshot(cv):
    seabed(cv)
    x = 420
    line(cv, [(x, -10), (x, 216)], 2.1); line(cv, [(x, 226), (x, 446)], 2.1); knot(cv, x, 232, 4.4, 5)
    hook(cv, x + 10, 222, .62, "sbp", -90)

    def rubber(S, A, L, R):
        n = noise(S.shape, 14 * SS, 3, 4)
        c = blend(np.broadcast_to(rgb("F07AA0"), S.shape + (3,)), rgb("FFD7E2"), step(A + .1 * n, -.1, .9))
        c = blend(c, rgb("B8305E"), step(-A, .3, .95) * .6)
        g = rnd(np.floor(S * L / 3), np.floor(A * 6), 3)
        c = blend(c, rgb("FFF6C8"), step(g, .92, .96) * .8)
        return c, -.9 * bump(np.mod(S * L / 9, 1) - .5, .14) * step(.66 - S, 0, .05)
    kit.tube(cv, kit.curve([(516, 208), (580, 214), (650, 232), (720, 238), (786, 214), (836, 180)], 300), lambda q: 19 * (.62 + .38 * step(q, 0, .16)) * (1 - .74 * step(q, .45, .85)) + 5 * step(q, .9, 1.), rubber, Mat(.9, 60, 0, .99, .4), .45, soft=5)
    ball(cv, 532, 204, 7, "F2E23A", .5, rgb("2A1008"), "round")
    kit.tube(cv, At(x + 10, 222, .62, -90)(arc(68, 250, 68, 88, 0)), 4.1, wire_skin(), STEEL, .35, caps=False)
    hook(cv, x + 10, 222, .62, "p", -90); hole(cv, 584, 232, 6, "7A1E3E", .6)
    at = At(x, 486)
    ring(cv, x, 444, 8, 2.6)
    kit.solid(cv, at.path("M-6,-34 C-15,-20 -17,10 -14,28 C-10,42 10,42 14,28 C17,10 15,-20 6,-34 Z"), leaden(), LEADM, 1., soft=5)
    return [(x, 232, "İğne misinaya dik bağlanır", "The hook stands out from the line"), (690, 236, "Küçük silikon burnundan takılı", "Small soft bait hooked by the nose"), (x, 350, "Dipten 20–50 cm", "20–50 cm off the bottom"), (x, 486, "En altta 5–20 g kurşun", "5–20 g lead at the end")]


@art
def kursun(cv):
    # pear with its ring, drilled olive, split shot, grip lead, long sounding lead, leaf
    line(cv, [(110, -10), (110, 135)], 2.2); lead(cv, 110, 238, 1.85)
    line(cv, [(300, -10), (300, 560)], 2.2); olive(cv, 300, 250, 1.35, 90)
    line(cv, [(475, -10), (475, 560)], 2.2)
    for y, r in ((170, 27), (250, 21), (316, 16), (370, 12)):
        shot(cv, 475, y, r, 8)
    x = 680
    line(cv, [(x, -10), (x, 120)], 2.2)
    for a in (-1, 1):
        for b in (.55, 1.):
            kit.tube(cv, kit.curve([(x + a * 6, 300), (x + a * 34 * b, 330), (x + a * 78 * b, 312), (x + a * 100 * b, 262)], 90), 3., wire_skin("AEB8BF"), STEEL, .4, soft=3)
    lead(cv, x, 220, 1.8); kit.tube(cv, [(x, 296), (x, 322)], 8, wire_skin("9AA4AB"), STEEL, .3)
    x = 890
    line(cv, [(x, -10), (x, 86)], 2.2); ring(cv, x, 100, 12, 3.4)
    kit.solid(cv, kit.path_points(f"M{x - 9},112 C{x - 20},150 {x - 27},200 {x - 27},260 C{x - 27},320 {x - 21},384 {x - 13},420 L{x + 13},420 C{x + 21},384 {x + 27},320 {x + 27},260 C{x + 27},200 {x + 20},150 {x + 9},112 Z"), leaden(9), LEADM, 1., soft=6)
    ring(cv, x, 432, 12, 3.4)
    x = 1075
    line(cv, [(x, -10), (x, 560)], 2.2)

    def leaf(X, Y, z):
        c, h = leaden(8, "98A2A8")(X, Y, z)
        t = (Y + .34 * (X - x)) / 24
        return c, h * .6 + 5 * (np.mod(t, 1) - .5) * SS / SS
    kit.solid(cv, kit.path_points(f"M{x - 17},180 L{x + 14},168 L{x + 18},318 L{x - 14},330 Z"), leaf, LEADM, .95, soft=5)
    kit.solid(cv, kit.path_points(f"M{x + 10},292 L{x + 74},262 L{x + 82},292 L{x + 16},322 Z"), leaden(4, "98A2A8"), LEADM, .3, 4, soft=4)
    return [(110, 250, "Armut: dip takımı ve kıyı", "Pear: bottom rigs and the shore"), (300, 250, "Zeytin (gezer): misinada kayar", "Olive: runs on the line"), (475, 250, "Kıstırma: şamandıra altına", "Split shot: under a float"), (680, 250, "Tırnaklı: kuma tutunur", "Grip lead: holds in sand"), (890, 260, "İskandil: tekne ve çapari", "Sounding lead: boats and feather rigs"), (1075, 250, "Yaprak: istenen kadar sarılır", "Leaf: wrap as much as you need")]


@art
def firdondu(cv):
    line(cv, [(150, -10), (150, 176)], 2.5); swivel(cv, 150, 262, 0, 3.); line(cv, [(150, 346), (150, 570)], 2.5)
    line(cv, [(430, -10), (430, 120)], 2.5); swivel(cv, 430, 194, 0, 2.6); snap(cv, 430, 262, 2.05)
    x, y, k = 740, 262, 2.6
    line(cv, [(x, -10), (x, 172)], 2.5); line(cv, [(x, 354), (x, 570)], 2.5); line(cv, [(x + 92, y), (900, 280), (930, 340)], 2.2)
    for r in (0, 180, 90):  # three rings turning in one body
        at = At(x, y, k, r); ring(cv, *at.at(0, -29), 8 * k, 2.5 * k)
        kit.solid(cv, at.path("M-6,-19 C-9,-15 -8,-6 -6,0 L6,0 C8,-6 9,-15 6,-19 Z"), brass, BRASS, 1., soft=3)
    bead(cv, x, y, 24, "D8AC4C")
    kit.solid(cv, lambda c: (c.arc(x, y, 24, 0, 7), c.fill()), brass, BRASS, 1., shadow=.1, soft=3)
    snap(cv, 1060, 130, 2.6)
    return [(150, 262, "Düz fırdöndü: misina burulmaz", "Plain swivel: no line twist"), (430, 340, "Klipsli: sahte çabuk değişir", "Snap swivel: swap lures fast"), (740, 262, "Üçlü: yan köstek ayrı döner", "Three-way: the side leader turns freely"), (1060, 225, "Klips: ilmek gibi oynak", "Snap alone: moves like a loop knot")]


@art
def kepce(cv):
    cx, cy, rx, ry, deep = 400, 170, 250, 62, 330

    def net(u, v):
        s = np.sqrt(np.clip(1 - v ** 2.3, 0, 1))
        return np.stack([cx + rx * np.cos(u) * s, cy + ry * np.sin(u) * s + deep * v], -1)

    def mesh(back, col, w):
        ls = []
        for i in range(44):
            for d in (-1, 1):
                v = np.linspace(0, .985, 90); u = i * 2 * pi / 44 + d * v * 1.15
                on = (np.sin(u) < 0) == back
                p = net(u, v)
                for a in np.split(np.arange(90), np.flatnonzero(np.diff(on.astype(int))) + 1):
                    if on[a[0]] and len(a) > 3:
                        ls.append(p[a])
        strokes(cv, ls, w, col, Mat(.4, 30, 0, .6, .2), shadow=.12, taper=False, soft=2)

    def hoop(a0, a1):
        t = np.radians(np.linspace(a0, a1, 120))
        kit.tube(cv, np.stack([cx + rx * np.cos(t), cy + ry * np.sin(t)], 1), 7.5, kit.even_skin("AEB8BF", .04), Mat(.9, 80, .85, .2, .3, .4, side=.6), .4, caps=False, soft=4)
    hoop(180, 360); mesh(True, "2C5A4A", 2.0)
    f = fish("levrek").resize((390, 182), Image.LANCZOS).rotate(17, Image.BICUBIC, True)
    cv.paste(f, 205, 196)
    mesh(False, "3E8068", 2.4); hoop(0, 180)
    # yoke and telescopic handle
    kit.solid(cv, kit.path_points("M640,150 C668,140 704,146 716,160 L716,186 C704,200 668,202 640,192 C648,178 648,164 640,150 Z"), kit.plain("23282D", .06, 6, .2), Mat(.5, 50, .1, .4, .2), .9, soft=5)

    def pole(S, A, L, R):
        c = blend(np.broadcast_to(rgb("C3CCD2"), S.shape + (3,)), rgb("2E3439"), step(S, .43, .434))
        g = step(S, .74, .744)
        c = blend(c, rgb("17191B"), g)
        return c * (1 + .03 * noise(S.shape, 9 * SS, 3))[..., None], g * .9 * np.sin(S * L / 2.6) * np.sin(A * 9)
    kit.tube(cv, [(708, 173), (1186, 250)], lambda q: 9 + 3.5 * step(q, .43, .434) + 3 * step(q, .74, .744), pole, Mat(.8, 70, .45, .3, .3, .4, side=.4), .45, soft=5)
    return [(400, 232, "Geniş ağız", "Wide mouth"), (420, 460, "Kauçuk ya da düğümsüz ağ pulları korur", "Rubber or knotless mesh spares the scales"), (300, 330, "Balık önce başıyla girer", "The fish goes in head first"), (930, 208, "2–4 m uzayan sap", "Handle extends to 2–4 m")]


def draw(i):
    cv = Canvas()
    marks = ART[i](cv)
    return cv.image(), marks


def make(i):
    im, marks = draw(i)
    im.save(OUT / f"b_{i}.webp", quality=80, alpha_quality=88, method=6)
    return [[round(x / W, 3), round(y / H, 3), en, tr] for x, y, tr, en in marks]


def main():
    f = OUT / "baits.json"
    out = json.loads(f.read_text(encoding="utf-8")) if len(sys.argv) > 1 and f.exists() else {}
    ids = sys.argv[1:] or list(ART)
    with Pool(int(os.environ.get("ART_JOBS", 0)) or None) as q:
        out.update(zip(ids, q.imap(make, ids)))
    f.write_text("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in out.items()) + "\n}\n", encoding="utf-8")
    print(len(out), "pictures", sum(x.stat().st_size for x in OUT.glob("b_*.webp")) // 1024, "KB")


if __name__ == "__main__":
    main()
