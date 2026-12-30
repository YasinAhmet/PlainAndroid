"""Draws fish from the side, all to one standard: same length on the plate, same light, facing left (see build_fish_art.py).

A fish is an outline (heights above and below its axis along the body), colours from back to belly, patterns, fins and head details.
Lengths are parts of the standard length (snout to the root of the tail); u runs along the body 0..1, v across it from -1 (back) to 1 (belly)."""
from math import cos, pi, sin

import cairo
import numpy as np
from PIL import Image
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter

W, H, LEFT, LONG = 1200, 560, 50, 1100  # the plate, and where the whole fish lies on it
SS = 2
T = [0, .006, .025, .06, .11, .18, .28, .4, .55, .7, .82, .92, 1]

SHAPES = {  # above, below; a body depth of 1
    "bass": ([0, .05, .10, .16, .24, .33, .42, .46, .42, .32, .22, .165, .165], [0, .07, .13, .20, .28, .37, .46, .50, .45, .32, .20, .16, .165]),
    "bream": ([0, .08, .16, .28, .41, .52, .58, .57, .48, .32, .18, .11, .115], [0, .07, .12, .18, .25, .33, .40, .42, .38, .26, .15, .10, .11]),
    "slimbream": ([0, .07, .14, .23, .33, .43, .50, .50, .44, .31, .20, .13, .14], [0, .07, .12, .19, .28, .38, .47, .50, .44, .30, .18, .13, .14]),
    "tuna": ([0, .06, .13, .22, .32, .42, .49, .50, .43, .28, .14, .055, .05], [0, .06, .12, .21, .31, .41, .49, .50, .43, .28, .14, .055, .05]),
    "herring": ([0, .06, .13, .21, .30, .39, .46, .47, .42, .31, .21, .16, .17], [0, .07, .14, .23, .33, .43, .51, .53, .46, .31, .19, .15, .17]),
    "jack": ([0, .06, .13, .22, .33, .43, .49, .48, .39, .24, .12, .06, .07], [0, .07, .14, .23, .33, .43, .50, .50, .40, .24, .12, .06, .07]),
    "cod": ([0, .08, .16, .25, .35, .43, .47, .45, .38, .28, .19, .12, .12], [0, .08, .16, .26, .37, .47, .53, .50, .39, .27, .18, .11, .12]),
    "mullet": ([0, .10, .18, .26, .34, .41, .46, .48, .44, .35, .26, .20, .21], [0, .09, .17, .27, .37, .46, .52, .52, .46, .34, .24, .19, .21]),
    "goat": ([0, .10, .22, .37, .49, .55, .56, .52, .43, .32, .22, .16, .165], [0, .06, .11, .18, .26, .35, .42, .44, .39, .29, .20, .15, .165]),
    "gurnard": ([0, .06, .14, .27, .42, .52, .52, .46, .36, .25, .17, .12, .12], [0, .05, .10, .17, .26, .38, .48, .48, .38, .26, .16, .11, .12]),
    "scorpion": ([0, .09, .18, .30, .42, .50, .53, .50, .41, .28, .18, .14, .145], [0, .10, .18, .26, .34, .42, .47, .46, .38, .26, .17, .13, .145]),
    "grouper": ([0, .07, .13, .21, .31, .42, .51, .53, .48, .36, .25, .19, .195], [0, .09, .16, .24, .32, .40, .46, .47, .42, .32, .22, .18, .195]),
    "drum": ([0, .10, .19, .32, .46, .57, .61, .56, .44, .30, .19, .13, .135], [0, .07, .12, .18, .25, .33, .38, .39, .35, .26, .17, .125, .135]),
    "carp": ([0, .06, .13, .23, .35, .48, .57, .57, .46, .33, .23, .18, .19], [0, .06, .12, .20, .28, .37, .43, .43, .38, .28, .20, .17, .19]),
    "chub": ([0, .09, .17, .26, .35, .43, .49, .50, .45, .34, .25, .20, .21], [0, .08, .15, .24, .33, .42, .49, .50, .44, .32, .23, .19, .21]),
    "pike": ([0, .05, .11, .19, .29, .39, .46, .49, .49, .46, .33, .23, .24], [0, .08, .15, .23, .32, .42, .49, .51, .50, .44, .30, .22, .24]),
    "trout": ([0, .08, .16, .26, .36, .44, .50, .50, .44, .33, .24, .19, .20], [0, .08, .16, .26, .36, .45, .50, .50, .43, .32, .23, .19, .20]),
    "catfish": ([0, .13, .24, .36, .46, .52, .54, .48, .36, .26, .19, .13, .08], [0, .12, .22, .34, .44, .52, .56, .48, .36, .26, .19, .13, .08]),
    "eel": ([0, .15, .27, .38, .46, .50, .50, .50, .47, .40, .29, .17, .03], [0, .14, .25, .36, .45, .50, .50, .50, .46, .38, .27, .16, .03]),
    "cuda": ([0, .04, .10, .21, .33, .43, .49, .50, .47, .39, .29, .20, .20], [0, .07, .15, .26, .37, .45, .50, .50, .46, .37, .27, .19, .20]),
    "dorado": ([0, .22, .38, .52, .60, .62, .58, .50, .39, .27, .17, .10, .10], [0, .09, .15, .21, .27, .33, .37, .37, .31, .22, .14, .09, .10]),
    "puffer": ([0, .13, .22, .31, .39, .45, .48, .46, .38, .26, .17, .11, .11], [0, .12, .20, .29, .40, .52, .56, .50, .37, .22, .14, .10, .11]),
    "turbot": ([0, .08, .17, .28, .38, .46, .51, .52, .46, .32, .17, .08, .085], [0, .08, .17, .28, .38, .45, .49, .49, .44, .31, .17, .08, .085]),
    "sole": ([0, .16, .28, .37, .44, .49, .51, .51, .47, .38, .27, .16, .12], [0, .12, .23, .34, .42, .47, .49, .49, .45, .37, .26, .16, .12]),
    "weever": ([0, .10, .20, .32, .42, .48, .48, .46, .41, .34, .27, .21, .20], [0, .10, .20, .32, .43, .51, .54, .52, .43, .33, .25, .19, .20]),
    "gar": ([0, .02, .05, .10, .17, .28, .42, .48, .50, .48, .38, .22, .20], [0, .03, .06, .11, .18, .30, .45, .52, .52, .48, .36, .22, .20]),
}


def place(f, u, v):
    """Where a mark goes, as parts of the plate's width and height; beyond 1 are the tail (u) and the fins (v)."""
    if u > 1:
        y1 = f.y(1., 0)
        x, y = f.x0 + u * f.long, y1 + v * f.tail[2] * f.long / 2
    else:
        b = f.y(u, 1 if v > 0 else -1)
        x, y = f.x0 + u * f.long, f.y(u, v) if abs(v) <= 1 else b + (abs(v) - 1) * f.long * (1 if v > 0 else -1)
    if f.flip:
        x = W - x
    return round(float(x) / W, 3), round(float(y) / H, 3)


def rgb(h):
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def step(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Fish:
    def __init__(self, shape, deep, back, fins=(), tail=("fork", .22, .3, .5), axis=0., flip=False, up=0., size=1.):
        """[back]: colour stops {v: hex}. [axis]: how far the snout lies below the middle (parts of the depth)."""
        self.long = LONG * size / (1 + tail[1])
        self.x0, self.flip, self.tail, self.fins, self.shape = LEFT + LONG * (1 - size) / 2, flip, tail, fins, shape
        a, b = SHAPES[shape] if isinstance(shape, str) else shape
        self.top_, self.bot_ = PchipInterpolator(T, np.array(a) * deep), PchipInterpolator(T, np.array(b) * deep)
        self.drop, self.deep = axis * deep, deep
        hi = max([f[3 + 0] and max(f[3]) * .85 for f in fins if f[0] == "top"] or [0])
        lo = max([max(f[3]) * .8 for f in fins if f[0] == "bot"] or [0])
        up_, down = float(self.top_(np.linspace(0, 1, 200)).max()) + hi, float(self.bot_(np.linspace(0, 1, 200)).max()) + lo
        self.mid = H / 2 + (up_ - down) / 2 * self.long + up
        ys, xs = np.mgrid[0:H * SS, 0:W * SS]
        self.X, self.Y = (xs + .5) / SS, (ys + .5) / SS
        u = (self.X - self.x0) / self.long
        self.u = np.clip(u, 0, 1)
        t, b = self.y(self.u, -1), self.y(self.u, 1)
        self.half = np.maximum((b - t) / 2, .01)
        self.v = (self.Y - (t + b) / 2) / self.half
        self.in_ = np.clip((1 - np.abs(self.v)) * self.half * SS + .5, 0, 1) * (u >= 0) * np.clip((1 + .014 * (1 - np.minimum(self.v ** 2, 1)) - u) * self.long * SS / 5, 0, 1)
        ks = sorted(back)
        g = [rgb(back[k]) for k in ks]
        self.c = np.stack([np.interp(np.clip(self.v, -1, 1), ks, [q[i] for q in g]) for i in range(3)], -1)
        self.over, self.rough = [], 0
        self.gill = None

    # ---- where things are
    def mid_(self, u):
        return self.mid + self.long * self.drop * np.clip(1 - np.asarray(u) / .38, 0, 1) ** 2

    def y(self, u, v):
        """The height on the plate of a place on the body."""
        t, b = self.mid_(u) - self.top_(u) * self.long, self.mid_(u) + self.bot_(u) * self.long
        return (t + b) / 2 + v * (b - t) / 2

    def p(self, u, v):
        return self.x0 + u * self.long, float(self.y(min(max(u, 0), 1), v))

    def mix(self, a, col):
        a = np.clip(a, 0, 1)[..., None]
        self.c = self.c * (1 - a) + rgb(col) * a

    # ---- patterns
    def bars(self, us, w, col, a=.6, v0=-1.2, v1=1.2, lean=0., wob=0., seed=1):
        m = np.zeros_like(self.u)
        rng = np.random.default_rng(seed)
        for u in us:
            d = np.abs(self.u - u - lean * self.v * .1 - wob * .02 * np.sin(self.v * 5 + rng.random() * 6))
            m = np.maximum(m, 1 - step(d, w * .3, w * .62))
        self.mix(m * a * step(self.v, v0 - .12, v0 + .12) * (1 - step(self.v, v1 - .15, v1 + .15)), col)
        return self

    def stripes(self, vs, w, col, a=.6, u0=0., u1=1., wave=0.):
        m = np.zeros_like(self.u)
        for v in vs:
            m = np.maximum(m, 1 - step(np.abs(self.v - v - wave * np.sin(self.u * 40)), w * .3, w * .7))
        self.mix(m * a * step(self.u, u0 - .02, u0 + .02) * (1 - step(self.u, u1 - .03, u1 + .03)), col)
        return self

    def spots(self, n, r, col, a=.8, u0=.05, u1=.97, v0=-.95, v1=.6, seed=3, halo=None, jitter=.35, long=1.):
        rng = np.random.default_rng(seed)
        pts = []
        for _ in range(n * 40):
            u, v = rng.uniform(u0, u1), rng.uniform(v0, v1)
            q = self.p(u, v)
            if all((q[0] - o[0]) ** 2 + (q[1] - o[1]) ** 2 > (2.5 * r * self.long) ** 2 for o in pts):
                pts.append((*q, r * self.long * rng.uniform(1 - jitter, 1 + jitter)))
                if len(pts) >= n:
                    break
        m, k = np.zeros_like(self.u), np.zeros_like(self.u)
        for x, y, q in pts:
            s = np.s_[max(0, int((y - 3 * q) * SS)):int((y + 3 * q) * SS) + 1, max(0, int((x - 3 * q * long) * SS)):int((x + 3 * q * long) * SS) + 1]
            d = np.hypot((self.X[s] - x) / long, self.Y[s] - y)
            m[s] = np.maximum(m[s], 1 - step(d, q * .75, q * 1.1))
            k[s] = np.maximum(k[s], 1 - step(d, q * 1.3, q * 1.8))
        if halo:
            self.mix(k * a * .8, halo)
        self.mix(m * a, col)
        return self

    def blotch(self, u, v, ru, rv, col, a=.8, soft=.45):
        d = np.hypot((self.u - u) / ru, (self.v - v) / rv)
        self.mix((1 - step(d, 1 - soft, 1 + soft * .4)) * a, col)
        return self

    def line(self, pts, col, w=1.6, a=.7, dash=0):
        """A line along the body through (u, v) points: the lateral line."""
        f = PchipInterpolator(*zip(*pts))
        d = np.abs(self.Y - self.y(self.u, f(self.u)))
        m = (1 - step(d, w * .5, w * 1.1)) * step(self.u, pts[0][0], pts[0][0] + .025) * (self.u <= pts[-1][0])
        if dash:
            m = m * (.35 + .65 * (np.sin(self.X * 2 * pi / dash) > -.2))
        self.mix(m * a, col)
        return self

    def worms(self, col, a=.7, v1=-.05, freq=125, w=.25):
        """A mackerel's wavy lines on its back."""
        s = np.sin(self.u * freq + 1.6 * np.sin(self.v * 7 + self.u * 9) + .8 * np.sin(self.v * 13))
        self.mix(step(s, w, w + .35) * a * (1 - step(self.v, v1 - .12, v1 + .05)) * step(self.u, .2, .25), col)
        return self

    def mottle(self, col, a=.5, size=.03, seed=5, v0=-1.2, v1=1.2, cut=.2, u0=-.1):
        n = gaussian_filter(np.random.default_rng(seed).standard_normal(self.u.shape), size * self.long * SS / 2)
        n /= n.std()
        self.mix(step(n, cut, cut + .7) * a * step(self.v, v0 - .1, v0 + .1) * (1 - step(self.v, v1 - .15, v1 + .15)) * (self.u > u0), col)
        return self

    def head(self, col, a=.5, to=.26, v0=-1.2, v1=1.2):
        self.mix((1 - step(self.u, to - .05, to + .03)) * a * step(self.v, v0 - .1, v0 + .1) * (1 - step(self.v, v1 - .2, v1 + .2)), col)
        return self

    def scales(self, size=.022, a=.35, start=None, light=.25):
        """Overlapping scales, their round edges towards the tail."""
        s = size * self.long
        across = np.arcsin(np.clip(self.v, -1, 1)) * self.half
        x, y = self.X / s, across / (s * .62)
        best, edge = np.full(x.shape, 1e9), np.zeros_like(x)
        j0 = np.round(y)
        for dj in (-1, 0, 1):
            j = j0 + dj
            off = np.mod(j, 2) * .5
            i0 = np.floor(x - off)
            for di in (-1, 0, 1):
                cx = i0 + di + off
                d = np.hypot(x - cx, (y - j) * .62 / .72)
                ok = (d < 1) & (cx < best)
                best = np.where(ok, cx, best)
                edge = np.where(ok, d, edge)
        g = start if start is not None else (self.gill or .25)
        where = step(self.u, g, g + .03) * (1 - step(np.abs(self.v), .9, 1)) * (1 - .5 * step(self.u, .93, 1))
        self.c *= (1 - a * step(edge, .72, 1.) * where)[..., None]
        self.c += ((1 - self.c) * (light * step(edge, .25, .6) * (1 - step(edge, .62, .8)) * where)[..., None])
        return self

    # ---- drawn over the body
    def eye(self, u, v, r, iris="C9B45A", pupil=.55, ring="20262B"):
        self.over.append(("eye", u, v, r, iris, pupil, ring))
        return self

    def mouth(self, v=.1, to=.08, dv=.25, col="3A2A28", w=2.4, lip=None, teeth=0):
        self.over.append(("mouth", v, to, dv, col, w, lip, teeth))
        return self

    def cover(self, u=.26, a=.5, pre=True, bulge=.035, spine=False):
        """The gill cover's edge."""
        self.gill = u
        self.over.append(("cover", u, a, pre, bulge, spine))
        return self

    def pectoral(self, u, v, long, wide, angle=12, col="C9CFC9", a=.75, rays=12, edge=None, dots=None, bars=None):
        self.over.append(("pec", u, v, long, wide, angle, col, a, rays, edge, dots, bars))
        return self

    def barbel(self, u, v, dx, dy, w=2.6, col="6B5A48"):
        self.over.append(("barbel", u, v, dx, dy, w, col))
        return self

    def tabs(self, pts, size, col):
        for u, v in pts:
            self.over.append(("tab", u, v, size, col))
        return self

    def stroke(self, pts, col, w=2, a=.8):
        self.over.append(("stroke", pts, col, w, a))
        return self

    # ---- putting it together
    def draw(self, flat=False, shine=.35, dark="1A2126"):
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * SS, H * SS)
        c = cairo.Context(surf)
        c.scale(SS, SS)
        c.set_line_join(cairo.LINE_JOIN_ROUND)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        self._tail(c)
        for f in self.fins:
            self._fin(c, *f)
        # the body, lit from above and in front
        v = np.clip(self.v, -1, 1)
        nz = np.sqrt(1 - (v * .97) ** 2)
        lit = (.62 + .42 * nz - .16 * v) if not flat else (.8 + .22 * nz - .05 * v)
        g = gaussian_filter(np.random.default_rng(9).standard_normal(v.shape), 1.2 * SS)
        col = self.c * (lit + g * .035)[..., None]
        col += (shine * (.55 * np.exp(-((v + .42) / .16) ** 2) + .18 * np.exp(-((v - .15) / .35) ** 2)))[..., None] * (1 - col) * .55
        if self.gill:
            col *= (1 - .07 * np.exp(-((self.u - self.gill - .035) / .018) ** 2) * (np.abs(v) < .8))[..., None]
        # the round of the head and the narrowing tail
        col *= (.86 + .14 * step(self.u, 0, .05))[..., None]
        col = np.clip(col, 0, 1)
        px = np.zeros((H * SS, W * SS, 4), np.uint8)
        for i, k in enumerate((2, 1, 0)):
            px[..., i] = col[..., k] * self.in_ * 255
        px[..., 3] = self.in_ * 255
        px = np.ascontiguousarray(px)
        body = cairo.ImageSurface.create_for_data(px, cairo.FORMAT_ARGB32, W * SS, H * SS)
        c.save(); c.scale(1 / SS, 1 / SS); c.set_source_surface(body, 0, 0); c.paint(); c.restore()
        us = np.linspace(0, 1, 160)
        for s in (-1, 1):
            c.new_path()
            for q in us:
                c.line_to(*self.p(q, s))
            c.set_source_rgba(*rgb(dark), .75); c.set_line_width(1.7); c.stroke()
        for o in self.over:
            getattr(self, "_" + o[0])(c, *o[1:])
        surf.flush()
        b = np.ndarray((H * SS, W * SS, 4), np.uint8, surf.get_data()).astype(float)
        al = np.maximum(b[..., 3:], 1)
        im = Image.fromarray(np.concatenate([np.clip(b[..., 2::-1] * 255 / al, 0, 255), b[..., 3:]], -1).astype(np.uint8), "RGBA")
        im = im.resize((W, H), Image.LANCZOS)
        return im.transpose(Image.FLIP_LEFT_RIGHT) if self.flip else im

    def _leaf(self, c, pts, col, a, rays, root, edge=None, dots=None, dark=.55):
        """A fin: its outline [pts], and rays from [root] to the points of the outer edge [rays]."""
        c.new_path()
        for q in pts:
            c.line_to(*q)
        c.close_path()
        k = rgb(col)
        c.set_source_rgba(*k, a); c.fill_preserve()
        c.set_source_rgba(*(k * .45), .8); c.set_line_width(1.5); c.stroke()
        c.save()
        c.new_path()
        for q in pts:
            c.line_to(*q)
        c.close_path(); c.clip()
        # a little darker at the root
        xs, ys = [q[0] for q in root], [q[1] for q in root]
        for (x0, y0), (x1, y1) in zip(root, rays):
            c.move_to(x0, y0); c.line_to(x0 + (x1 - x0) * .97, y0 + (y1 - y0) * .97)
        c.set_source_rgba(*(k * dark), .5); c.set_line_width(1.15); c.stroke()
        for (x0, y0), (x1, y1) in zip(root, rays):
            c.move_to(x0, y0); c.line_to(x0 + (x1 - x0) * .3, y0 + (y1 - y0) * .3)
        c.set_source_rgba(*(k * .5), .16); c.set_line_width(9); c.stroke()
        if dots:
            col2, rows, r = dots
            c.set_source_rgba(*rgb(col2), .8)
            for i, ((x0, y0), (x1, y1)) in enumerate(zip(root, rays)):
                for j in range(rows):
                    t = (j + .6 + .3 * (i % 2)) / (rows + .4)
                    c.arc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, 0, 7); c.fill()
        c.restore()

    def _fin(self, c, side, u0, u1, hs, col="8A949A", a=.8, spines=0, lean=.5, n=16, edge=None, dots=None, spot=None, gap=0.):
        s = -1 if side == "top" else 1
        f = PchipInterpolator(np.linspace(0, 1, len(hs)), hs) if len(hs) > 2 else (lambda q: np.interp(q, np.linspace(0, 1, len(hs)), hs))
        base, tip, out = [], [], []
        m = spines or n
        for i in range(m):
            q = i / (m - 1)
            h = float(f(q)) * self.long
            x, y = self.p(u0 + (u1 - u0) * q, s * .93)
            base.append((x, y))
            tip.append((x + lean * h, y + s * h))
        for i, t in enumerate(tip):
            out.append(t)
            if spines and i < m - 1:
                (x0, y0), (x1, y1), b0, b1 = t, tip[i + 1], base[i], base[i + 1]
                k = .84
                out.append(((x0 * .35 + x1 * .65) * k + (b0[0] * .35 + b1[0] * .65) * (1 - k), (y0 * .35 + y1 * .65) * k + (b0[1] * .35 + b1[1] * .65) * (1 - k)))
        if not spines and len(out) > 5:
            for _ in range(2):
                r = [out[0]]
                for p, q in zip(out, out[1:]):
                    r += [(p[0] * .75 + q[0] * .25, p[1] * .75 + q[1] * .25), (p[0] * .25 + q[0] * .75, p[1] * .25 + q[1] * .75)]
                out = r[1:] if len(r) > 3 else r
            b0, b1 = base[0], base[-1]
            out = [(out[0][0] * .9 + b0[0] * .1, out[0][1] * .9 + b0[1] * .1)] + out + [(out[-1][0] * .85 + b1[0] * .15, out[-1][1] * .85 + b1[1] * .15)]
        pts = [base[0]] + out + [base[-1]] + base[::-1]
        self._leaf(c, pts, col, a, tip, base, dots=dots)
        if spines:
            for b, t in zip(base, tip):
                c.move_to(*b); c.line_to(*t)
            c.set_source_rgba(*(rgb(col) * .4), .85); c.set_line_width(2); c.stroke()
        if edge:
            c.new_path()
            for q in out:
                c.line_to(*q)
            c.set_source_rgba(*rgb(edge), .9); c.set_line_width(4.5); c.stroke()
        if spot:
            q, h, r, k = spot
            i = min(m - 1, int(q * m))
            c.save()
            c.new_path()
            for z in pts:
                c.line_to(*z)
            c.clip()
            c.arc(base[i][0] + (tip[i][0] - base[i][0]) * h, base[i][1] + (tip[i][1] - base[i][1]) * h, r * self.long, 0, 7)
            c.set_source_rgba(*rgb(k), .85); c.fill(); c.restore()

    def _tail(self, c):
        kind, long, high, fork, *more = self.tail
        col, edge, dots, a = (list(more) + ["8A949A", None, None, .9][len(more):])
        if kind == "none":
            return
        x, L = self.x0 + self.long * .985, long * self.long
        yt, yb = self.p(1, -.97)[1], self.p(1, .97)[1]
        ym, hh = (yt + yb) / 2, high * self.long / 2
        n = 22
        out = []
        for i in range(n * 4 + 1):
            q = -1 + 2 * i / (n * 4)
            z = abs(q)
            if kind == "round":
                w = cos(q * pi / 2) ** .45 if z < 1 else 0
                out.append((x + L * (.45 + .55 * w), ym + hh * q * (1 if z < .97 else .97)))
            elif kind == "cut":
                out.append((x + L * (1 - fork * (1 - z ** 2) - .06 * z ** 6), ym + hh * q))
            elif kind == "moon":
                out.append((x + L * (1 - fork * (1 - z ** 1.7)), ym + hh * (abs(q) ** .95) * (1 if q > 0 else -1)))
            else:
                out.append((x + L * (1 - fork * (1 - z ** 1.15)), ym + hh * q))
        def curve(y0, y1, end):
            r = []
            for i in range(1, 16):
                t = i / 16
                px, py = x + (end[0] - x) * t, y0 + (end[1] - y0) * (t ** {"fork": 1.25, "moon": .9}.get(kind, .8))
                r.append((px, py))
            return r
        pts = [(x, yt)] + curve(yt, 0, out[0]) + out + curve(yb, 0, out[-1])[::-1] + [(x, yb)]
        rays = out[2:-2:4]
        roots = [(x, yt + (yb - yt) * (i + .5) / len(rays)) for i in range(len(rays))]
        self._leaf(c, pts, col, a, rays, roots, dots=dots)
        if edge:
            c.new_path()
            for q in out:
                c.line_to(*q)
            c.set_source_rgba(*rgb(edge), .9); c.set_line_width(5); c.stroke()

    def _eye(self, c, u, v, r, iris, pupil, ring):
        x, y = self.p(u, v)
        r *= self.long
        c.arc(x, y, r * 1.1, 0, 7); c.set_source_rgba(*rgb(ring), .55); c.fill()
        g = cairo.RadialGradient(x, y - r * .2, r * .2, x, y, r)
        k = rgb(iris)
        g.add_color_stop_rgb(0, *np.clip(k * 1.15, 0, 1)); g.add_color_stop_rgb(1, *(k * .72))
        c.arc(x, y, r, 0, 7); c.set_source(g); c.fill()
        c.arc(x, y, r * pupil, 0, 7); c.set_source_rgb(.03, .04, .06); c.fill()
        c.arc(x - r * .2, y - r * .25, r * .17, 0, 7); c.set_source_rgba(1, 1, 1, .9); c.fill()

    def _mouth(self, c, v, to, dv, col, w, lip, teeth):
        x0, y0 = self.p(.002, 0)
        y0 = float(self.y(.012, v))
        x1, y1 = self.p(to, v + dv)
        c.move_to(x0 + 1, y0)
        c.curve_to(x0 + (x1 - x0) * .4, y0 + (y1 - y0) * .1, x0 + (x1 - x0) * .75, y0 + (y1 - y0) * .5, x1, y1)
        if lip:
            c.set_source_rgba(*rgb(lip), .8); c.set_line_width(w * 3.6); c.stroke_preserve()
        c.set_source_rgba(*rgb(col), .9); c.set_line_width(w); c.stroke()
        for i in range(teeth):
            t = (i + .7) / (teeth + .7)
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * (.15 * t + .85 * t * t)
            for s in (1, -1):
                c.move_to(x - 2.6, y); c.line_to(x + (1 if s > 0 else -2), y + s * 7); c.line_to(x + 2.6, y); c.close_path()
            c.set_source_rgba(1, 1, .96, .95); c.fill()

    def _cover(self, c, u, a, pre, bulge, spine):
        for k, (at, v0, v1, al) in enumerate(((u, -.52, .86, a), (u * .72, -.1, .72, a * .55))[:2 if pre else 1]):
            c.new_path()
            for i in range(31):
                q = i / 30
                v = v0 + (v1 - v0) * q
                c.line_to(*self.p(at + bulge * sin(q * pi) ** .8 - .05 * q ** 3, v))
            c.set_source_rgba(.08, .09, .1, al); c.set_line_width(2.6 if k == 0 else 1.7); c.stroke()
        if spine:
            x, y = self.p(u + bulge, -.12)
            c.move_to(x - 9, y - 6); c.line_to(x + 11, y); c.line_to(x - 9, y + 6); c.close_path()
            c.set_source_rgba(.1, .1, .1, .7); c.fill()

    def _pec(self, c, u, v, long, wide, angle, col, a, rays, edge, dots, bars):
        x, y = self.p(u, v)
        L, wd = long * self.long, wide * self.long
        ca, sa = cos(angle * pi / 180), sin(angle * pi / 180)
        def at(p, q):
            return x + p * ca - q * sa, y + p * sa + q * ca
        out = []
        for i in range(41):
            q = -1 + i / 20
            out.append(at(L * (.42 + .58 * max(0, cos((q + .25) * pi / 2.6)) ** .7) if abs(q) < 1 else L * .4, wd * q * .5))
        root = [at(0, wd * .13 * (i / 20 - 1)) for i in range(41)]
        st = max(1, 41 // rays)
        self._leaf(c, [root[0]] + out + [root[-1]], col, a, out[1::st], root[1::st], dots=dots)
        if edge:
            c.new_path()
            for q in out[2:-2]:
                c.line_to(*q)
            c.set_source_rgba(*rgb(edge), .9); c.set_line_width(5); c.stroke()

    def _barbel(self, c, u, v, dx, dy, w, col):
        x, y = self.p(u, v)
        X, Y = x + dx * self.long, y + dy * self.long
        c.move_to(x, y); c.curve_to(x + (X - x) * .2, y + (Y - y) * .7, x + (X - x) * .6, Y, X, Y)
        c.set_source_rgba(*(rgb(col) * .5), .9); c.set_line_width(w + 1.4); c.stroke_preserve()
        c.set_source_rgb(*rgb(col)); c.set_line_width(w); c.stroke()

    def _tab(self, c, u, v, size, col):
        x, y = self.p(u, v)
        s = size * self.long
        d = -1 if v < 0 else 1
        c.move_to(x - s * .25, y); c.curve_to(x - s * .3, y + d * s * .6, x + s * .1, y + d * s, x + s * .3, y + d * s); c.curve_to(x + s * .3, y + d * s * .5, x + s * .3, y + d * s * .3, x + s * .25, y); c.close_path()
        c.set_source_rgba(*rgb(col), .95); c.fill_preserve(); c.set_source_rgba(*(rgb(col) * .4), .7); c.set_line_width(1.2); c.stroke()

    def _stroke(self, c, pts, col, w, a):
        c.new_path()
        for q in pts:
            c.line_to(*self.p(*q))
        c.set_source_rgba(*rgb(col), a); c.set_line_width(w); c.stroke()
