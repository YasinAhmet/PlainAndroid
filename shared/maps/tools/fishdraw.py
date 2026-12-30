"""Draws fish from the side, all to one standard: same length on the plate, same light, facing left (see build_fish_art.py).

A fish is an outline (heights above and below its axis along the body), colours from back to belly, patterns, fins and head details.
Lengths are parts of the standard length (snout to the root of the tail); u runs along the body 0..1, v across it from -1 (back) to 1 (belly).

The body is a round surface with everything on it raised or sunk: scales lying over each other, the bones of the head, lips, the lateral
line. artkit.py lets the light fall on that. Patterns follow the scales and waver a little; fins are thin skins stretched on rays."""
from math import cos, pi, sin

import numpy as np

import artkit as kit
from artkit import F, H, SS, W, Canvas, Mat, away, blend, blur, bump, noise, pchip, rgb, rnd, shade, sheet_grid, sheet_slope, slope, splat, step

LEFT, LONG = 50, 1100  # where the whole fish lies on the plate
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
    "goat": ([0, .19, .36, .50, .575, .60, .58, .52, .43, .32, .22, .16, .165], [0, .06, .11, .18, .26, .35, .42, .44, .39, .29, .20, .15, .165]),
    "gurnard": ([0, .10, .21, .36, .475, .53, .52, .46, .36, .25, .17, .12, .12], [0, .05, .10, .17, .26, .38, .48, .48, .38, .26, .16, .11, .12]),
    "scorpion": ([0, .09, .18, .30, .42, .50, .53, .50, .41, .28, .18, .14, .145], [0, .10, .18, .26, .34, .42, .47, .46, .38, .26, .17, .13, .145]),
    "grouper": ([0, .07, .13, .21, .31, .42, .51, .53, .48, .36, .25, .19, .195], [0, .09, .16, .24, .32, .40, .46, .47, .42, .32, .22, .18, .195]),
    "drum": ([0, .20, .34, .46, .55, .605, .615, .56, .44, .30, .19, .13, .135], [0, .07, .12, .18, .25, .33, .38, .39, .35, .26, .17, .125, .135]),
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


# how thick a body is against its height, how much of a mirror its flanks are
BUILD = {"bass": (.62, .62), "bream": (.42, .62), "slimbream": (.46, .62), "tuna": (.8, .72), "herring": (.55, .95), "jack": (.55, .75), "cod": (.72, .3), "mullet": (.72, .6), "goat": (.58, .25),
         "gurnard": (.8, .15), "scorpion": (.7, 0), "grouper": (.6, .05), "drum": (.55, .25), "carp": (.55, .4), "chub": (.58, .5), "pike": (.75, .15), "trout": (.65, .3), "catfish": (.85, .05),
         "eel": (1., .12), "cuda": (.8, .7), "dorado": (.42, .45), "puffer": (.95, .35), "turbot": (.10, 0), "sole": (.12, 0), "weever": (.65, .15), "gar": (.9, .75)}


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


def ball(cv, x, y, r, iris, pupil, back, kind="fish"):
    """An eye: a wet ball with a fibrous iris, dark above as under a lid, a window mirrored in it. [kind]: fish, round, w (cuttlefish), bar (octopus)."""
    b = cv.cut(x - r * 1.35, y - r * 1.35, x + r * 1.35, y + r * 1.35)
    X, Y = cv.at(b)
    ex, ey = (X - x) / r, (Y - y) / r
    d, an = np.hypot(ex, ey), np.arctan2(ey, ex)
    nz = np.sqrt(np.clip(1 - (d * .86) ** 2, .02, 1))
    n = ex * .86, ey * .86, nz
    nn = noise(X.shape, max(4, r * SS * .5), 3, 3)
    ray = .5 + .5 * np.sin(an * 38 + 2.5 * nn + 3 * np.sin(an * 7))
    k = rgb(iris)
    c = kit.mix(k * 1.20, k * .62, step(d, pupil, 1.)[..., None]) * (.80 + .30 * ray * step(d, pupil * .95, pupil * 1.5) + .10 * nn)[..., None]
    c = blend(c, back * .55 + k * .12, step(-ey + .12 * nn, .38, .92) * .85)   # dark over the top, as if under a lid
    c = blend(c, back * .4 + k * .2, step(ey + .10 * nn, .72, 1.05) * .45)
    dp = np.hypot(ex * .95 + .02, ey) - pupil * .13 * bump(an - pi, .55) - pupil * .13 * bump(an + pi, .55)
    c = blend(c, k * .5 + .5, bump(dp - pupil * 1.06, .055) * .85)
    if kind == "w":
        yy = ey - .30 * np.cos(ex * 2 * pi / .92) * -1 * (np.abs(ex) < .74) - .02
        dp = np.maximum(np.abs(yy) - .13, np.abs(ex) - .74) + pupil
    elif kind == "bar":
        dp = np.maximum(np.abs(ey - .02) - .17, np.abs(ex) - .66) * .9 + pupil
    pm = 1 - step(dp, pupil * .93, pupil * 1.03)
    c = blend(c, np.array([.004, .006, .010], F) + .03 * step(ey, .1, .6)[..., None] * np.array([.4, .8, 1.3], F), pm)
    c = blend(c, back * .18, step(d, .86, 1.0) * .8)
    col = shade(n, np.clip(c, 0, 1), Mat(.0, 80, 0, .5, .25), None, .32 * (1 - pm) * step(d, 1, .8), None, 0, .35)
    # the window in the eye, bent with the ball, and the dim floor below
    wx, wy = ex + .30 + .10 * ey, ey + .36 - .12 * ex
    win = (1 - step(np.abs(wx), .13, .20)) * (1 - step(np.abs(wy), .10, .17))
    win = win * (1 - .55 * bump(wx, .022))
    col = blend(col, np.array([.96, .98, 1.], F), win * .95)
    col = col + (.16 * bump(d - .74, .10) * step(np.cos(an - 1.0), .55, .95))[..., None] * np.array([.8, .95, 1.1], F)
    col = col + (.10 * bump(np.hypot(ex - .28, ey + .30), .14))[..., None]
    cv.over(b, col, np.clip((1 - d) * r * SS + .5, 0, 1))


def later(f):
    """Kept for when the fish is drawn: patterns need the scales, which may be given after them."""
    def g(self, *a, **k):
        self.todo.append((f, a, k))
        return self
    return g


class Fish:
    def __init__(self, shape, deep, back, fins=(), tail=("fork", .22, .3, .5), axis=0., flip=False, up=0., size=1., silver=None, thick=None, wet=.5, rough=0., cheek=True, seed=1):
        """[back]: colour stops {v: hex}. [axis]: how far the snout lies below the middle (parts of the depth). [silver]: how much of a
        mirror the flanks are. [wet]: how it gleams. [rough]: how warty the skin is. [cheek]: scales on the cheek."""
        self.long = LONG * size / (1 + tail[1])
        self.x0, self.flip, self.tail, self.fins, self.shape = LEFT + LONG * (1 - size) / 2, flip, tail, fins, shape
        a, b = SHAPES[shape] if isinstance(shape, str) else shape
        t0, s0 = BUILD.get(shape, (.6, .4)) if isinstance(shape, str) else (.6, .4)
        self.thick, self.silver = t0 if thick is None else thick, s0 if silver is None else silver
        self.wet, self.rough, self.cheek, self.seed = wet, rough, cheek, seed
        a, b = np.array(a, float), np.array(b, float)
        if tail[0] in ("fork", "moon", "cut") and self.thick > .2:  # the root of the tail spreads a little
            a[-1] *= 1.14; b[-1] *= 1.14
        self.top_, self.bot_ = pchip(T, np.array(a) * deep), pchip(T, np.array(b) * deep)
        self.drop, self.deep, self.back = axis * deep, deep, back
        hi = max([f[3 + 0] and max(f[3]) * .85 for f in fins if f[0] == "top"] or [0])
        lo = max([max(f[3]) * .8 for f in fins if f[0] == "bot"] or [0])
        q = np.linspace(0, 1, 200)
        up_, down = float(self.top_(q).max()) + hi, float(self.bot_(q).max()) + lo
        self.mid = H / 2 + (up_ - down) / 2 * self.long + up
        self.todo, self.over, self.scale, self.gill, self.gillv, self.eyes, self.jaw = [], [], None, None, (-.52, .86), [], None

    # ---- where things are
    def mid_(self, u):
        return self.mid + self.long * self.drop * np.clip(1 - np.asarray(u) / .38, 0, 1) ** 2

    def y(self, u, v):
        """The height on the plate of a place on the body."""
        t, b = self.mid_(u) - self.top_(u) * self.long, self.mid_(u) + self.bot_(u) * self.long
        return (t + b) / 2 + v * (b - t) / 2

    def p(self, u, v):
        return self.x0 + u * self.long, float(self.y(min(max(u, 0), 1), v))

    def ps(self, pts, n=60):
        """A soft line through places on the body."""
        return kit.curve([self.p(*q) for q in pts], n)

    def gill_line(self, q):
        """The gill cover's edge, from its top (0) to the throat (1)."""
        v0, v1 = self.gillv
        return self.gill + self.bulge * np.sin(np.clip(q, 0, 1) * 3.14159) ** .8 - .05 * q ** 3, v0 + (v1 - v0) * q

    def mix(self, a, col):
        self.c = blend(self.c, rgb(col), a)
        self.ink = np.maximum(self.ink, np.clip(a, 0, 1))

    # ---- patterns
    @later
    def bars(self, us, w, col, a=.6, v0=-1.2, v1=1.2, lean=0., wob=0., seed=1):
        m = np.zeros_like(self.u)
        rng = np.random.default_rng(seed)
        for u in us:
            d = np.abs(self.pu - u - lean * self.pv * .1 - wob * .02 * np.sin(self.pv * 5 + rng.random() * 6) - self.wave * w * .09)
            ww = w * (1 + .22 * np.sin(self.pv * 3 + rng.random() * 6))
            m = np.maximum(m, (1 - step(d, ww * .32, ww * .66)) * (.86 + .14 * rng.random()))
        self.mix(m * a * step(self.pv, v0 - .12, v0 + .12) * (1 - step(self.pv, v1 - .25, v1 + .2)) * self.patch, col)

    @later
    def stripes(self, vs, w, col, a=.6, u0=0., u1=1., wave=0.):
        m = np.zeros_like(self.u)
        for v in vs:
            m = np.maximum(m, 1 - step(np.abs(self.pv - v - wave * np.sin(self.pu * 40) - self.wave * w * .25), w * .15, w * .8))
        self.mix(m * a * step(self.pu, u0 - .02, u0 + .05) * (1 - step(self.pu, u1 - .06, u1 + .03)) * self.patch, col)

    @later
    def spots(self, n, r, col, a=.8, u0=.05, u1=.97, v0=-.95, v1=.6, seed=3, halo=None, jitter=.35, long=1., knob=0.):
        """[knob]: how far the spots stand up as warts."""
        rng = np.random.default_rng(seed)
        pts = []
        for _ in range(n * 40):
            u, v = rng.uniform(u0, u1), rng.uniform(v0, v1)
            q = self.p(u, v)
            if all((q[0] - o[0]) ** 2 + (q[1] - o[1]) ** 2 > (2.5 * r * self.long) ** 2 for o in pts):
                pts.append((*q, r * self.long * rng.uniform(1 - jitter, 1 + jitter), rng.uniform(.75, 1), rng.uniform(.85, 1.2)))
                if len(pts) >= n:
                    break
        m, h = np.zeros_like(self.u), np.zeros_like(self.u)
        R = r * self.long
        ox, oy = self.X[0, 0], self.Y[0, 0]
        wx, wy = self.X + self.wave * R * .22, self.Y + self.wave2 * R * .22
        for x, y, q, al, asp in pts:
            s = np.s_[max(0, int((y - 3 * q - oy) * SS)):max(0, int((y + 3 * q - oy) * SS) + 1), max(0, int((x - 3 * q * long - ox) * SS)):max(0, int((x + 3 * q * long - ox) * SS) + 1)]
            d = np.hypot((wx[s] - x) / long / asp, (wy[s] - y) * asp)
            m[s] = np.maximum(m[s], (1 - step(d, q * .6, q * 1.18)) * al)
            h[s] = np.maximum(h[s], (1 - step(d, q * 1.2, q * 1.9)) * al)
            if knob:
                self.z[s] += knob * q * np.sqrt(np.clip(1 - (d / q) ** 2, 0, 1)) - knob * .3 * q * bump(d - q * 1.15, q * .25)
        if halo:
            self.mix(h * a * .75, halo)
        self.mix(m * a, col)

    @later
    def blotch(self, u, v, ru, rv, col, a=.8, soft=.45):
        d = np.hypot((self.pu - u) / ru, (self.pv - v) / rv) + self.wave * .05
        self.mix((1 - step(d, 1 - soft - .1, 1 + soft * .5)) * a, col)

    @later
    def line(self, pts, col, w=1.6, a=.7, dash=0):
        """A line along the body through (u, v) points: the lateral line (thin), hard scutes (dashed), or a band of colour."""
        f = pchip(*zip(*pts))
        yy, ink = self.y(self.u, f(self.u)), self.ink.copy()
        d = self.Y - yy
        on = step(self.u, pts[0][0], pts[0][0] + .025) * (self.u <= pts[-1][0])
        if dash:  # keeled plates one after another
            e = np.mod(self.X / dash, 1)
            g = 1 - step(np.abs(d), w * .75, w * 1.3)
            self.z += g * on * (w * .22 * e + w * .3 * bump(d, w * .35) - w * .25 * bump(e - .02, .1))
            self.mix(g * on * a * (.35 + .5 * bump(e - .02, .16)), col)
            self.metal_ = np.maximum(self.metal_, g * on * self.silver * .8)
        elif w <= 2.4:  # small tubes with a pore on each scale
            g = max(6., (self.scale[0] if self.scale else .012) * self.long)
            e = np.mod(self.X / g, 1)
            self.z += on * bump(d, w * 1.3) * w * .42 * (.45 + .55 * step(e, .1, .5) * (1 - step(e, .75, .98)))
            self.mix(on * bump(d - w * .3, w * .85) * a * (.45 + .55 * bump(e - .86, .22)), col)
        else:
            q = w * (.46 + .035 * self.wave)
            self.mix(on * (1 - step(np.abs(d + self.wave2 * min(w * .06, 1.3)), q * .25, q * 1.75)) * a * self.patch, col)
            self.ink = np.minimum(self.ink, np.maximum(ink, .45))

    @later
    def worms(self, col, a=.7, v1=-.05, freq=125, w=.25):
        """A mackerel's wavy lines on its back."""
        s = np.sin(self.pu * freq + 1.6 * np.sin(self.pv * 7 + self.pu * 9) + .8 * np.sin(self.pv * 13) + self.wave * .55)
        self.mix(step(s, w, w + .4) * a * (1 - step(self.pv + self.wave2 * .05, v1 - .14, v1 + .07)) * step(self.pu, .17, .25) * self.patch, col)

    @later
    def mottle(self, col, a=.5, size=.03, seed=5, v0=-1.2, v1=1.2, cut=.2, u0=-.1):
        n = noise(self.u.shape, size * self.long * SS * 1.7, seed, 5, 1.15, .5)
        self.mix(step(n, cut - .05, cut + .6) * a * step(self.pv, v0 - .1, v0 + .1) * (1 - step(self.pv, v1 - .15, v1 + .15)) * (self.u > u0) * self.patch, col)

    @later
    def head(self, col, a=.5, to=.26, v0=-1.2, v1=1.2):
        self.mix((1 - step(self.pu, to - .05, to + .03)) * a * step(self.pv, v0 - .1, v0 + .1) * (1 - step(self.pv, v1 - .2, v1 + .2)), col)

    @later
    def stroke(self, pts, col, w=2, a=.8):
        if len(pts) < 2:
            return
        d, t, _ = self.near([self.p(*q) for q in pts], w * 2 + 4)
        q = w * (.5 + .08 * self.wave) * (.65 + .35 * np.sin(np.clip(t, .02, .98) * pi) ** .5)
        self.mix((1 - step(d, q * .5, q * 1.35)) * a, col)

    @later
    def ridge(self, pts, w=5., h=2., col=None, a=.4):
        """A bony crest or a fold through (u, v) points; a groove if [h] is below 0."""
        d, t, _ = self.near(self.ps(pts), w * 3 + 4)
        e = np.sin(np.clip(t, 0, 1) * 3.14159) ** .4 * (d < 1e5)
        self.z += h * bump(d, w * .6) * e
        self.ao *= 1 - .3 * bump(d - w * .9, w * .5) * e if h > 0 else 1 - .45 * bump(d, w * .6) * e
        if col:
            self.mix(bump(d, w * .6) * a * e, col)

    def scales(self, size=.022, a=.35, start=None, light=.25):
        """Overlapping scales, their round edges towards the tail."""
        self.scale = (size, a, start, light)
        return self

    # ---- things of the head, and what lies over the body
    def eye(self, u, v, r, iris="C9B45A", pupil=.55, ring="20262B"):
        self.eyes.append((u, v, r, iris, pupil, ring))
        return self

    def mouth(self, v=.1, to=.08, dv=.25, col="3A2A28", w=2.4, lip=None, teeth=0):
        self.jaw = (v, to, dv, col, w, lip, teeth)
        return self

    def cover(self, u=.26, a=.5, pre=True, bulge=.035, spine=False):
        """The gill cover's edge."""
        self.gill, self.bulge, self.pre, self.gspine, self.ga = u, bulge, pre, spine, a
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

    # ---- the body
    def near(self, pts, reach):
        """away() worked out only round the line; far off the distance is huge."""
        p = np.asarray(pts, float)
        if len(p) > 26:
            p = p[np.linspace(0, len(p) - 1, 26).round().astype(int)]
        x, y = self.X[0], self.Y[:, 0]
        j0, j1 = np.searchsorted(x, (p[:, 0].min() - reach, p[:, 0].max() + reach))
        i0, i1 = np.searchsorted(y, (p[:, 1].min() - reach, p[:, 1].max() + reach))
        d, t, s = np.full(self.X.shape, 1e6, F), np.zeros(self.X.shape, F), np.ones(self.X.shape, F)
        if i1 > i0 and j1 > j0:
            b = np.s_[i0:i1, j0:j1]
            d[b], t[b], s[b] = away(self.X[b], self.Y[b], p)
        return d, t, s

    def edge_(self, pts, h, w, dark, fall=1.6, ends=.12):
        """A plate of bone in front of the line, standing [h] above what lies behind."""
        d, t, s = self.near(pts, w * 7)
        q = d * s
        e = step(t, 0, ends) * (1 - step(t, 1 - ends, 1)) * (d < 1e5)
        self.z += h * e * np.where(q <= 0, np.exp(np.minimum(q, 0) / w), np.exp(-(q / fall) ** 2))
        self.ao *= 1 - dark * e * (q > 0) * np.exp(-np.maximum(q, 0) / (w * .32))
        self.ao *= 1 - dark * .55 * e * bump(q - fall * .5, fall * .8)
        return q, e

    def draw_scales(self):
        size, a, start, light = self.scale
        s = size * self.long
        hm = float(self.half.max())
        us = np.linspace(0, 1, 600)
        hu = np.maximum(np.asarray((self.top_(us) + self.bot_(us)) * self.long / 2), .05 * hm)
        su = s * np.clip(hu / hm, .3, 1) ** .55
        along = np.concatenate([[0], np.cumsum((1 / su)[1:] * self.long / 599)])
        sl = np.interp(self.u, us, su).astype(F)
        arc = np.arcsin(np.clip(self.v, -1, 1)) * self.half
        x = np.interp(self.u, us, along).astype(F) + .05 * self.wave2
        y = (arc / (sl * .62)).astype(F)
        best, edge, lx, ly, ci, cj = np.full(x.shape, 1e9, F), np.zeros_like(x), np.zeros_like(x), np.zeros_like(x), np.zeros_like(x), np.zeros_like(x)
        j0 = np.round(y)
        for dj in (-1, 0, 1):
            j = j0 + dj
            off = np.mod(j, 2) * .5
            i0 = np.floor(x - off)
            for di in (-1, 0, 1):
                cx = i0 + di + off
                dx, dy = x - cx, (y - j) * .62 / .72
                d = np.hypot(dx, dy)
                ok = (d < 1) & (cx < best)
                best = np.where(ok, cx, best); edge = np.where(ok, d, edge); lx = np.where(ok, dx, lx); ly = np.where(ok, dy, ly)
                ci = np.where(ok, i0 + di, ci); cj = np.where(ok, j, cj)
        self.sid = rnd(ci, cj), rnd(ci + 17, cj + 5), rnd(ci + 3, cj + 41)
        self.sl, self.sedge, self.slx, self.sly = sl, edge, lx, ly
        # where the middle of each scale lies, so that patterns take its colour whole
        self.su = np.clip(self.u - (lx - .45) * sl / self.long, 0, 1)
        self.sv = self.v - ly * .72 / .62 * sl * .62 / np.maximum(self.half, 1) * .9
        g0 = start if start is not None else (self.gill or .25)
        if start is None and self.gill:
            v0, v1 = self.gillv
            q = np.clip((self.v - v0) / (v1 - v0), 0, 1)
            g = self.gill_line(q)[0]
            g = np.where(self.v < v0, kit.mix(self.gill, self.gill * .62, step(-self.v, -v0, 1.)), g)  # scales run forward over the nape
            self.scaled = step(self.u, g + .001, g + .012)
        else:
            self.scaled = step(self.u, g0, g0 + .03)

    def relief_scales(self):
        size, a, start, light = self.scale
        r0, r1, r2 = self.sid
        s, e = self.sl, self.sedge
        big = float(np.clip((size * self.long - 6) / 16, .25, 1))
        where = self.scaled * (1 - .75 * step(np.abs(self.v), .93, 1))
        if self.cheek and self.gill and self.shape in ("bass", "bream", "slimbream", "grouper", "drum", "mullet", "goat", "cuda", "pike"):  # fainter ones on cheek and cover
            eu, ev, er = self.eyes[0][:3] if self.eyes else (.1, 0, .02)
            where = np.maximum(where, .42 * (1 - self.scaled) * step(self.u, eu + er * .6, eu + er * 1.8) * step(self.v, ev - .25, ev + .05) * (1 - step(self.v, .45, .62)))
        tilt = (self.slx - .2) * (.085 + .05 * (r0 - .5)) + self.sly * .07 * (r1 - .5)
        lip = -.055 * step(e, .74, 1.) + .012 * bump(e - .74, .10)
        self.z += s * (tilt + lip) * where * (.55 + a * 1.4) * (.55 + .45 * big)
        if size * self.long > 17:  # growth rings and the fan of grooves on large scales
            self.z += where * s * .0045 * np.sin(e * 34) + where * s * .004 * np.sin(np.arctan2(self.sly, self.slx + .2) * 26) * step(e, .3, .7)
        dark = a * (.80 * step(e, .80, 1.) + .35 * (1 - step(self.slx, .02, .5)))
        self.c *= (1 - dark * where)[..., None]
        self.c *= (1 + where * (.30 * (r2 - .5) * (.5 + a) + light * .35 * bump(e - .55, .22)))[..., None]
        self.c *= 1 + (where * .05)[..., None] * np.stack([r0 - .5, r1 - .5, r2 - .5], -1)
        self.spark = where * (r1 - .5)

    def bones(self):
        """The head: gill cover, cheek, jaws, nostrils, the rim of the eye."""
        L = self.long
        flat = self.thick < .2
        hd = float(self.half[:, int(self.half.shape[1] * .2)].max()) / 100
        if self.gill:
            g = self.gill
            line = [self.p(*[float(x) for x in self.gill_line(q)]) for q in np.linspace(0, 1, 40)]
            line = kit.curve(line[::6] + ([self.p(g * .84, .945), self.p(g * .70, .985), self.p(g * .56, 1.0)] if not flat else line[-1:]), 60)
            q, e = self.edge_(line, 3.6 * hd + 1.2, 13 * hd + 6, .30 + .5 * self.ga, 1.8, .06)
            self.mix(bump(q - 2.2, 2.2) * e * .38 * step(self.v, -.3, .5), "4A1A18")
            self.mix(bump(q + 2.5, 2.2) * e * .16, "F4F0E8")
            if self.gspine:
                for vv, l in ((-.16, .022), (.02, .018)):
                    x, y = self.p(g + self.bulge * .8, vv)
                    d, t, _ = self.near([(x - l * L, y - 2), (x + l * L * .45, y + 1.5)], 14)
                    m = 1 - step(d, (1 - t) * 3.4 + .2, (1 - t) * 4.4 + .9)
                    self.z += m * 3; self.mix(m * .5, "D8D2C0")
            head = 1 - self.scaled if self.scale and self.scale[2] is None else 1 - step(self.u, g - .01, g + .02)
            # fine grooves fanning over the gill cover, soft muscle and bone beneath the skin
            x, y = self.p(g * .74, -.3)
            an = np.arctan2(self.Y - y, self.X - x)
            fan = noise(self.u.shape, 9 * SS, 21, 2)
            on = head * step(self.u, g * .74, g * .80) * step(self.v, -.45, -.2)
            self.z += on * .16 * hd * np.sin(an * 30 + fan * .5)
            self.z += head * noise(self.u.shape, 60 * SS, 7, 2) * .55 * hd
            if self.pre and not flat:
                w = [(g * .735, -.34), (g * .755, -.05), (g * .75, .25), (g * .70, .47), (g * .58, .62), (g * .42, .68)]
                self.edge_(self.ps(w), 2.4 * hd + .5, 9 * hd + 4, .28 + .3 * self.ga, 1.6, .16)
                self.edge_(self.ps([(g * .655, -.16), (g * .665, .1), (g * .63, .33), (g * .53, .47), (g * .40, .53)]), 1.1 * hd, 6 * hd + 3, .16, 1.8, .22)
                for i in range(3):  # folds of the throat
                    self.edge_(self.ps([(g * (.50 + .05 * i), .73 + .06 * i), (g * (.72 + .03 * i), .77 + .055 * i), (g * (.93 + .01 * i), .75 + .05 * i)][::-1]), .9 * hd + .3, 5, .2, 1.4, .2)
        for n, (u, v, r, *_) in enumerate(self.eyes):
            x, y = self.p(u, v)
            r *= L
            if flat:  # eyes that stand up on knolls
                self.z += r * 1.1 * bump(np.hypot(self.X - x, self.Y - y), r * 1.7)
            d = np.hypot(self.X - x, (self.Y - y) * 1.04)
            an = np.arctan2(self.Y - y, self.X - x)
            self.z += r * (.20 + .07 * np.sin(an - 2.6)) * bump(d - r * 1.24, r * .20) - r * .16 * bump(d - r * 1.02, r * .12)
            self.ao *= 1 - .5 * bump(d - r * 1.03, r * .16)
            self.mix(bump(d - r * 1.1, r * .16) * .45, self.eyes[n][5])
            if n == 0 and not flat and self.jaw:  # nostrils, and the pores along the bone under the eye
                for k, (fu, fr) in enumerate(((.50, .13), (.64, .17))):
                    nx = self.x0 + (u * L - r) * fu + r * .1
                    ny = float(self.y((nx - self.x0) / L, v * .92 - .10))
                    dn = np.hypot((self.X - nx) / 1.25, self.Y - ny)
                    rr = max(1.7, r * fr)
                    self.z += rr * .55 * bump(dn - rr * 1.35, rr * .5) - rr * .9 * bump(dn, rr * .8)
                    self.mix(bump(dn, rr * .75) * .85, "14100E")
                for i in range(9):
                    t = i / 8
                    a = pi * (.95 - 1.05 * t)
                    px, py = x + cos(a) * r * (1.75 + .25 * t), y + abs(sin(a)) * r * 1.55 + r * .35
                    dn = np.hypot(self.X - px, self.Y - py)
                    self.z -= .5 * bump(dn, 1.7); self.mix(bump(dn, 1.5) * .22, "181410")
        if self.jaw:
            v, to, dv, col, w, lip, teeth = self.jaw
            x0, y0 = self.p(.002, 0)[0], float(self.y(.012, v))
            x1, y1 = self.p(to, v + dv)
            t = np.linspace(0, 1, 40)[:, None]
            P = [np.array(q) for q in ((x0 - 6, y0 - .5), (x0 + (x1 - x0) * .4, y0 + (y1 - y0) * .08), (x0 + (x1 - x0) * .75, y0 + (y1 - y0) * .5), (x1, y1))]
            self.gape = P[0] * (1 - t) ** 3 + 3 * P[1] * t * (1 - t) ** 2 + 3 * P[2] * t * t * (1 - t) + P[3] * t ** 3
            J = float(np.clip((x1 - x0) / 60, .45, 1.6))
            d, t, s = self.near(self.gape, 34 * J)
            on = (d < 1e5).astype(F)
            q = d * s  # above the gape is plus
            up, low = -q, q
            lw = (3.2 + 1.6 * bool(lip)) * J ** .6
            tip = 1 - step(t, .93, 1.)
            self.z += on * tip * (lw * .34 * bump(up - lw * .95, lw * .75) + lw * .40 * bump(low - lw * .95, lw * .8) - 2.2 * J ** .5 * bump(q, w * .55))
            self.ao *= 1 - on * .62 * bump(q, w * .75) * (1 - .35 * t)
            self.mix(on * bump(q, w * (.62 - .25 * t)) * .92, col)
            if lip:
                self.mix(on * tip * (bump(up - lw * .9, lw * .8) + bump(low - lw * .9, lw * .85)) * .55, lip)
            if to > .055 and not flat:  # the plate of the upper jaw, wider towards its end
                ln = np.array([self.gape[12] + (0, -2), self.gape[24] + (0, -3.2 * J), self.gape[34] + (1, -3.6 * J), self.gape[39] + (3 * J, .5)])
                d, t, s = self.near(kit.curve(ln, 40), 26 * J)
                wd = (1.6 + 4.4 * t ** 1.3) * J
                m = 1 - step(d, wd * .8, wd * 1.12)
                self.z += m * step(t, 0, .4) * (.5 * J + 1.1 * np.sqrt(np.clip(1 - (d / np.maximum(wd, .1)) ** 2, 0, 1)) * J)
                self.ao *= 1 - .30 * bump(d - wd * 1.12, 1.6 * J ** .5) * (d < 1e5) * step(t, .15, .6)
            cr = self.ps([(to * 1.02, v + dv + .02), (to * 1.22, min(v + dv + .2, .84)), (to * 1.32, min(v + dv + .42, .92))])
            d, t, _ = self.near(cr, 14)
            e = np.sin(np.clip(t, 0, 1) * 3.14159) * (d < 1e5)
            self.z -= 1.2 * J * bump(d, 2.4) * e; self.ao *= 1 - .3 * bump(d, 2.6) * e

    # ---- putting it together
    def draw(self, flat=False, shine=.35):
        L = self.long
        cv = self.cv = Canvas()
        q = np.linspace(0, 1, 200)
        ya, yb = float((self.mid_(q) - self.top_(q) * L).min()), float((self.mid_(q) + self.bot_(q) * L).max())
        b = self.box = cv.cut(self.x0 - 5, ya - 6, self.x0 + L * 1.025 + 5, yb + 6)
        self.X, self.Y = cv.at(b)
        shp = self.X.shape
        u = (self.X - self.x0) / L
        self.u = np.clip(u, 0, 1)
        self.wave, self.wave2 = noise(shp, 13 * SS, 31 + self.seed, 4), noise(shp, 13 * SS, 57 + self.seed, 4)  # what makes edges waver
        us = np.linspace(0, 1, 1200)
        t, bt = np.interp(self.u, us, self.y(us, -1)).astype(F), np.interp(self.u, us, self.y(us, 1)).astype(F)
        self.half = np.maximum((bt - t) / 2, .01)
        self.v = (self.Y - (t + bt) / 2) / self.half
        end = 1 + .012 * (1 - np.minimum(self.v ** 2, 1))
        self.in_ = np.clip((1 - np.abs(self.v)) * self.half * SS + .5, 0, 1) * np.clip((u + .0004) * L * SS, 0, 1) * step((end - u) * L + 3.5 * self.wave, 0, 13)
        self.z, self.ao = np.zeros(shp, F), np.ones(shp, F)
        self.metal_, self.ink = np.zeros(shp, F), np.zeros(shp, F)
        self.patch = np.clip(1 + .10 * noise(shp, 26 * SS, 77 + self.seed, 4), .6, 1.15)
        self.spark = np.zeros(shp, F)
        self.scaled = np.zeros(shp, F)
        self.pu, self.pv = self.u + .0016 * self.wave, self.v + .018 * self.wave2
        if self.scale:
            self.draw_scales()
            w = self.scaled * float(np.clip((self.scale[0] - .010) / .014, 0, .8))
            self.pu, self.pv = kit.mix(self.pu, self.su + .0016 * self.wave, w), kit.mix(self.pv, self.sv + .018 * self.wave2, w)
        # colour from back to belly, its borders uneven
        ks = sorted(self.back)
        g = np.array([rgb(self.back[q]) for q in ks]) ** .5
        vv = np.clip(self.pv + .035 * noise(shp, 60 * SS, 91 + self.seed, 4, 2.5), -1, 1)
        self.c = (np.stack([np.interp(vv, ks, g[:, i]) for i in range(3)], -1) ** 2).astype(F)
        for f, a, k in self.todo:
            f(self, *a, **k)
        lum, ink = self.c.mean(-1), self.ink.copy()
        g = self.c.mean(-1, keepdims=True)
        self.c = np.clip(g + (self.c - g) * 1.22, 0, 1) * (1 - .26 * step(-self.pv, .25, .95))[..., None]
        if self.scale:
            self.relief_scales()
        self.bones()
        # skin: blotchy tone, fine grain, slime streaks
        self.c *= (1 + .045 * noise(shp, 40 * SS, 5 + self.seed, 5) + .035 * noise(shp, 5 * SS, 6 + self.seed, 3))[..., None]
        self.c *= 1 + .03 * np.stack([noise(shp, 70 * SS, 40 + i, 3) for i in range(3)], -1)
        self.z += noise(shp, 5 * SS, 8, 3) * (.10 + .55 * self.rough) + self.rough * 1.2 * noise(shp, 22 * SS, 9, 4)
        if self.rough:
            self.ao *= np.clip(1 + .12 * self.rough * noise(shp, 7 * SS, 10, 3), .6, 1.1)
        v = np.clip(self.v, -1, 1)
        e = 2.25
        base = self.half * self.thick * np.clip(1 - np.abs(v) ** e, 0, 1) ** (1 / e) * (1 - .35 * step(self.u, .75, 1))
        nx, ny, nz = slope((base + self.z) * SS)
        head = 1 - self.scaled
        silver = self.silver * step(self.pv, -.72, .12) * (1 - .45 * step(self.pv, .5, 1)) * step(lum, .06, .32) * (1 - .78 * ink) * (1 - .42 * head * (self.gill is not None)) + self.metal_
        streak = noise(shp, 5 * SS, 12 + self.seed, 3, 9)
        silver = np.clip(silver * (1 + .85 * self.spark + .10 * streak * self.scaled), 0, .95)
        ph = 2 * pi * (.5 * noise(shp, 90 * SS, 14, 3, 2) + 1.1 * v + .35 * self.spark)
        irid = np.stack([np.cos(ph), np.cos(ph + 2.4), np.cos(ph + 4.4)], -1) * .085
        self.c = self.c * (1 + irid * (silver + .12)[..., None])
        m = Mat(self.wet * (.55 if flat else 1), 46, 0, .30, .16, .55)
        ao = np.clip(self.ao * (.80 + .20 * nz ** .7), 0, 1.1)
        col = shade((nx, ny, nz), np.clip(self.c, 0, 1), m, ao, silver, (self.wet * .72 if not flat else shine) * (1 - .62 * ink), 0, .30 + .14 * self.spark + .03 * streak * self.scaled)
        # a pale floor lights the belly; the light fades towards the tail
        col *= (1.03 - .10 * step(self.u, .55, 1))[..., None]
        self.body = b, col, self.in_
        far = [f for f in self.fins if f[0] == "bot" and f[8] == 7]
        self._tail()
        for f in far:
            self._pelvic(*f, back=True)
        for f in self.fins:
            if f not in far:
                self._fin(*f)
        cv.over(b, col, self.in_)
        for f in far:
            self._pelvic(*f)
        for a in self.eyes:
            self._eye(*a)
        if self.jaw and self.jaw[6]:
            self._teeth(self.jaw[6])
        for o in self.over:
            getattr(self, "_" + o[0])(*o[1:])
        im = cv.image()
        self.c = self.z = None
        return im.transpose(0) if self.flip else im

    def _skin(self, x, y, r, S, T_, n, col, a, edge=None, dots=None, spot=None, spines=False, base=None, end=None, seed=1, thick=1., fork=True, veil=.62, body=0., shadow=0.):
        """A fin: a thin skin on [n] rays over the grid S (across the rays) and T_ (root to edge) that lies at x, y; [r]: its height there."""
        ns, nt = S.shape
        xs, ys = np.gradient(x, axis=0), np.gradient(y, axis=0)
        gap = np.maximum(np.hypot(xs, ys) * (ns - 1) / max(n - 1, 1), .02)  # pixels between two rays
        q = S * (n - 1)
        i = np.round(q)
        f = q - i
        jit = .10 * (rnd(i, i * 0 + seed) - .5)
        f = f - jit * T_ * ((i > 0) & (i < n - 1))
        rng = noise((ns, nt), max(4, nt / 14), seed + 3, 3)
        if end is None:
            end = np.ones_like(S)
        if spines:
            half = np.clip(gap * .11, .8, 3.4) * (1.05 - .85 * T_) * thick + .35
            d = np.abs(f) * gap
            u = q - np.floor(q)
            end = end * (1 - .30 * np.sin(np.clip(u, 0, 1) ** .75 * 3.14159) ** .8)
            joint = 0
        else:
            o1, o2 = .25 * step(T_, .22, .80), .125 * step(T_, .58, .98)
            if not fork:
                o1, o2 = o1 * 0, o2 * 0
            d = np.abs(np.abs(np.abs(f) - o1) - o2) * gap
            half = np.clip(gap * .15 * (1 - .60 * T_), .42, 2.6) * thick
            k = np.maximum(r, 1) / 4.6
            joint = bump(np.mod(T_ * k + .37 * i, 1) - .5, .13) * step(T_, .22, .4)
            end = end * (1 - .018 * np.sin(np.abs(f) * pi) - .010 * np.abs(rng))
        ray = 1 - step(d, half * .62, half * 1.25 + .22)
        long_ = noise((ns, nt), max(3, ns / (n * 5)), seed + 5, 3, max(1., nt / max(3, ns / (n * 5)) / 3))
        z = half * .9 * np.sqrt(np.clip(1 - (d / (half * 1.25 + .2)) ** 2, 0, 1)) * 1.1 + .9 * np.sin(q * 1.1 + 3 * T_ + seed) * T_ + .10 * long_
        z = z - ray * joint * .35
        k0 = rgb(col)
        light = k0 + (1 - k0) * .10
        c = kit.mix(light, k0 * .80, step(T_, .75, 0)[..., None]) * (1 + .10 * long_ + .05 * rng)[..., None]
        c = blend(c, k0 * (.60 if not spines else .66), ray * .80)
        if spines:
            c = blend(c, k0 * .4 + .42, bump(d - half * .1, half * .5) * .45)
        else:
            c *= (1 - .20 * joint * ray)[..., None]
        veil = max(veil, min(.93, .60 + (a - .78) * 2.2))
        al = np.clip(a * veil * (1 + .10 * long_), 0, 1)
        al = kit.mix(al, np.minimum(1, a * 1.18), ray * .92)
        if dots:
            col2, rows, rr = dots
            m = np.zeros_like(S)
            for j in range(rows):
                for di in (0, 1):
                    i2 = np.floor(q) + di
                    ti = (j + .6 + .3 * np.mod(i2, 2) + .30 * (rnd(i2, i2 * 0 + j, i2 * 0 + seed) - .5)) / (rows + .4)
                    rad = rr * (.75 + .7 * rnd(i2 + 9, i2 * 0 + j))
                    dd = np.hypot((q - i2) * gap * .85, (T_ - ti) * r) / np.maximum(rad, .3) + .12 * rng
                    m = np.maximum(m, (1 - step(dd, .55, 1.25)) * (.65 + .35 * rnd(i2, i2 * 0 + j + 40)))
            c = blend(c, rgb(col2), m * .85); al = np.maximum(al, m * .88 * min(1, a + .1))
        if spot:
            sq, sh, sr, sk = spot
            dd = np.hypot((S - sq) * gap * (n - 1), (T_ - sh) * r) / (sr * self.long) + .10 * rng
            m = 1 - step(dd, .7, 1.2)
            c = blend(c, rgb(sk), m * .9); al = np.maximum(al, m * .93)
        if edge:
            m = step((end - T_) * r, 9, 2.5) if False else 1 - step((end - T_) * np.maximum(r, 1) + rng * 1.2, 3.5, 9.5)
            c = blend(c, rgb(edge), m * .85); al = np.maximum(al, m * .8)
        root = 1 - step(T_ * np.maximum(r, 1), 2, 6 + .16 * float(r.max()))
        if base is not None:
            c = blend(c, base, root * .72); al = np.maximum(al, root * .97)
        nrm = sheet_slope(x, y, z)
        ao = 1 - .30 * bump(d - half * 1.35, half * .7) * (1 - ray)
        col_ = shade(nrm, np.clip(c, 0, 1), Mat(.24, 30, 0, .85, .10), ao)
        lim = np.clip((end - T_) * r * SS * .9, 0, 1)
        if spines:  # the tips stand out of the skin
            lim = np.maximum(lim, ray * np.clip((1.0 - T_) * r * SS * .8, 0, 1))
        al = al * lim * np.clip((S * (n - 1) * gap + half * .8) * SS, 0, 1) * np.clip(((1 - S) * (n - 1) * gap + half * .8) * SS, 0, 1)
        b, out, al = splat(self.cv, x, y, col_, al)
        if shadow:
            self.cv.shadow(b, al, 3, 6, 4.5, shadow)
        self.cv.over(b, out, al)

    def _grid(self, wide, tall):
        return sheet_grid(int(np.clip(wide * SS * 1.7, 60, 3600)), int(np.clip(tall * SS * 1.7, 30, 2000)))

    def _fin(self, side, u0, u1, hs, col="8A949A", a=.8, spines=0, lean=.5, n=16, edge=None, dots=None, spot=None, gap=0.):
        s = -1 if side == "top" else 1
        L = self.long
        f = pchip(np.linspace(0, 1, len(hs)), hs)
        n = spines or max(3, int(n * 1.15))
        S, T_ = self._grid((u1 - u0) * L * 1.25, max(hs) * L * (1 + lean * .5))
        h = f(S).astype(F) * L
        if spines:
            h = h * (1 + .05 * (rnd(np.round(S * (n - 1))) - .5))
        uu = u0 + (u1 - u0) * S
        us = np.linspace(0, 1, 800)
        yb = np.interp(uu, us, self.y(us, s * .90)).astype(F)
        bend = T_ ** (1.25 if spines else 1.45)
        x = self.x0 + uu * L + lean * h * bend + (0 if spines else .05 * h * np.sin(T_ * pi) * (S - .5))
        y = yb + s * h * (T_ - (.0 if spines else .05) * T_ ** 3)
        ks = sorted(self.back)
        base = rgb(self.back[ks[0] if s < 0 else ks[-1]])
        self._skin(x.astype(F), y.astype(F), h, S, T_, n, col, a, edge, dots, spot, bool(spines), base * .92, seed=int(u0 * 100) + (3 if s > 0 else 0), veil=.60 if n > 3 else 1)

    def _pelvic(self, side, u0, u1, hs, col, a, spines, lean, n, edge=None, dots=None, spot=None, gap=0., back=False):
        L = self.long
        h0 = max(hs) * L
        w = max(u1 - u0, .022)
        S, T_ = self._grid(h0 * .75, h0 * 1.2)
        h = h0 * (1.06 - .42 * S ** 1.5).astype(F)
        ang = np.radians(kit.mix(47., 14., S) + (9 if back else 0) if self.thick > .2 else kit.mix(70., 30., S))
        d = -.004 * L if back else 0
        uu = u0 + w * S * .62
        us = np.linspace(0, 1, 800)
        yb = np.interp(uu, us, self.y(us, .86 if not back else .93)).astype(F)
        x = self.x0 + uu * L + h * np.cos(ang) * T_ + d
        y = yb + h * np.sin(ang) * T_ + h * .10 * np.sin(T_ * pi) - (2 if back else 0)
        ks = sorted(self.back)
        base = rgb(self.back[ks[-1]])
        k = col
        if back:
            q = [int(col[i:i + 2], 16) for i in (0, 2, 4)]
            k = "".join(f"{int(z * .72):02X}" for z in q); base = base * .5
        self._skin(x.astype(F), y.astype(F), h, S, T_, 7, k, min(1, a * 1.05), edge, dots, spot, False, base * .9, seed=5 + back, thick=1.25, veil=.72, shadow=0 if back else .22)

    def _tail(self):
        kind, long, high, fork, *more = self.tail
        col, edge, dots, a = (list(more) + ["8A949A", None, None, .9][len(more):])
        if kind == "none":
            return
        L = long * self.long
        x0 = self.x0 + self.long * .975
        yt, yb = float(self.y(.985, -.90)), float(self.y(.985, .90))
        ym, hh = (yt + yb) / 2, high * self.long / 2
        L += self.long * .01
        S, T_ = self._grid(hh * 2.3, L * 1.15)
        q = S * 2 - 1
        z = np.abs(q)
        if kind == "round":
            w = np.cos(np.clip(z, 0, 1) * 1.57079) ** .45
            X1, Y1 = x0 + L * (.50 + .50 * w), ym + hh * q * (1 - .06 * z ** 8)
        elif kind == "cut":
            X1, Y1 = x0 + L * (1 - fork * (1 - z ** 2) - .06 * z ** 6), ym + hh * q
        elif kind == "moon":
            X1, Y1 = x0 + L * (1 - fork * (1 - z ** 1.7)), ym + hh * z ** .95 * np.sign(q)
        else:
            X1, Y1 = x0 + L * (1 - fork * (1 - np.sqrt(z * z + .012)) * 1.02), ym + hh * q * (1 + .03 * (q > 0))
        Y0 = ym + (yb - yt) / 2 * np.sign(q) * z ** .85
        g = {"fork": 1.20, "moon": .92, "round": .85}.get(kind, .95)
        x = x0 + (X1 - x0) * T_
        y = Y0 + (Y1 - Y0) * T_ ** g
        # the outer rays bow outwards, their tips a little back
        x = x + (.02 * L * np.sin(T_ * pi) * z ** 3)
        r = np.hypot(X1 - x0, Y1 - Y0).astype(F)
        n = {"round": 17, "cut": 21, "moon": 27}.get(kind, 23)
        ks = sorted(self.back)
        g2 = np.array([rgb(self.back[w]) for w in ks]) ** .5
        base = (np.stack([np.interp(np.clip(q, -1, 1), ks, g2[:, i]) for i in range(3)], -1) ** 2).astype(F) * .9
        outer = 1 + 1.1 * step(z, .80, .97)
        self._skin(x.astype(F), y.astype(F), r, S, T_, n, col, a, edge, dots, None, False, base, seed=11, thick=outer.astype(F), veil=.70 if kind != "moon" else .86)

    def _pec(self, u, v, long, wide, angle, col, a, rays, edge, dots, bars):
        x, y = self.p(u, v)
        L, wd = long * self.long, wide * self.long
        ca, sa = cos(angle * pi / 180), sin(angle * pi / 180)
        S, T_ = self._grid(wd * 1.5, L * 1.1)
        q = S * 2 - 1
        ex = L * (.42 + .58 * np.clip(np.cos((np.clip(q, -.999, .999) + .25) * pi / 2.6), 0, 1) ** .7)
        ey = wd * q * .5
        rx, ry = np.zeros_like(q) + 1.5 * q ** 2, wd * .17 * q
        lx = rx + (ex - rx) * T_
        ly = ry + (ey - ry) * T_ ** .92 + wd * .05 * np.sin(T_ * pi)
        px, py = x + lx * ca - ly * sa, y + lx * sa + ly * ca
        r = np.hypot(ex - rx, ey - ry).astype(F)
        # the fleshy root
        d, t, s = away(*self.cv.at(self.cv.cut(x - 24, y - wd * .3 - 16, x + 26, y + wd * .3 + 16)), [(x - wd * .17 * -sa * 1, y - wd * .17 * ca), (x - wd * .17 * sa, y + wd * .17 * ca)])
        b = self.cv.cut(x - 24, y - wd * .3 - 16, x + 26, y + wd * .3 + 16)
        self.cv.c[b] *= (1 - .38 * bump(d, 5 + wd * .03))[..., None]
        near_ = self.cv.cut(x - 5, y - 1, x + 1, y + 1)
        base = np.clip(self.cv.c[near_].reshape(-1, 3).mean(0) * 1.15, 0, 1) if self.cv.c[near_].size else None
        self._skin(px.astype(F), py.astype(F), r, S, T_, max(7, int(rays * 1.1)), col, min(1, a * 1.05), edge, dots, None, bars == "free", base, seed=23, veil=.66, shadow=.34)

    def _eye(self, u, v, r, iris, pupil, ring):
        x, y = self.p(u, v)
        ball(self.cv, x, y, r * self.long, iris, pupil, rgb(self.back[sorted(self.back)[0]]))

    def _teeth(self, n):
        P = self.gape
        J = float(np.clip((P[-1][0] - P[0][0]) / 60, .5, 1.8))
        for i in range(int(n * 1.3)):
            r = [float(rnd(i, j)) for j in (3, 8, 12)]
            q = P[int(39 * (i + .8 + .5 * (r[0] - .5)) / (n * 1.3 + 1.6))]
            up = i % 2 == 0
            h, w = (2.4 + 2.8 * r[1]) * J ** .7 * (1.25 if i < 4 else 1), (1.25 + .5 * r[2]) * J ** .5
            s = 1 if up else -1
            pts = [(q[0] - w, q[1] - s * .9), (q[0] - w * .4 + .4, q[1] + s * h * .6), (q[0] + .9, q[1] + s * h), (q[0] + w * .7 + .3, q[1] + s * h * .5), (q[0] + w, q[1] - s * .9)]
            kit.solid(self.cv, pts, kit.plain("F2ECDA", .02), Mat(.6, 60, 0, .4, .1), 1., shadow=.25, soft=1.2, pad=3)

    def _beak(self, col):
        x, y = self.p(.0, .0)
        for s in (-1, 1):
            h = self.long * .021
            pts = kit.curve([(x + 15, y + s * 1.2), (x + 3, y + s * 1.0), (x - 6.5, y + s * 1.6), (x - 6, y + s * h * .55), (x + 1, y + s * h), (x + 13, y + s * h * .95)], 40)

            def skin(X, Y, z, y=y, s=s):
                q = noise(X.shape, 5 * SS, 3, 3)
                return rgb(col) * (1 + .07 * q - .22 * step(np.abs(Y - y), h * .55, h))[..., None], -1.0 * bump(X - x + 1.5, 1.2) * .5 + .05 * q
            kit.solid(self.cv, pts, skin, Mat(.75, 60, 0, .45, .15), .9, shadow=.35, soft=1.5)

    def beak(self, col="F1EAD6"):
        self.over.append(("beak", col))
        return self

    def _barbel(self, u, v, dx, dy, w, col):
        x, y = self.p(u, v)
        X, Y = x + dx * self.long, y + dy * self.long
        t = np.linspace(0, 1, 60)[:, None]
        a, b, c, d = np.array([x, y]), np.array([x + (X - x) * .2, y + (Y - y) * .7]), np.array([x + (X - x) * .6, Y]), np.array([X, Y])
        P = a * (1 - t) ** 3 + 3 * b * t * (1 - t) ** 2 + 3 * c * t * t * (1 - t) + d * t ** 3
        L = float(np.hypot(*(d - a)))
        P[:, 1] += np.sin(t[:, 0] * 7) * L * .012
        k = rgb(col)

        def skin(S, A, L_, R):
            q = noise(S.shape, 12, 4)
            return k * (1 + .10 * q + .12 * np.sin(S * L_ * 1.3))[..., None] * (1 - .25 * S)[..., None], .10 * np.sin(S * L_ * 1.3)
        kit.tube(self.cv, P, lambda q: (w * .82) * (1 - .72 * q), skin, Mat(.4, 40, 0, .5, .1), .3, soft=2)

    def _tab(self, u, v, size, col):
        x, y = self.p(u, v)
        s = size * self.long
        d = -1 if v < 0 else 1
        S, T_ = self._grid(s * .7, s * 1.1)
        q = S - .5
        w = s * (.42 - .16 * T_ + .10 * np.sin(T_ * 9 + u * 90))
        px, py = x + q * w + s * .28 * T_ ** 1.4 + s * .05 * np.sin(T_ * 6), y - d * 3 + d * s * T_ * (1 - .5 * np.abs(q) ** 1.5)
        end = 1 - .28 * np.abs(np.sin(S * 11 + u * 50)) ** 1.5
        self._skin(px.astype(F), py.astype(F), np.full_like(S, s), S, T_, 4, col, .97, end=end.astype(F), seed=int(u * 1000), veil=.95, shadow=.25)
