# Pitch (F0) tracking + per-syllable contour features: the prototype of what the app does in Kotlin (Pitch.kt).
# Keep the maths simple and identical on both sides.
import numpy as np

SR = 16000
HOP = 160          # 10 ms
WIN = 640          # 40 ms
FMIN, FMAX = 70.0, 480.0


def track(x):
    """Returns f0 per 10 ms frame (0 = unvoiced). Normalised autocorrelation with parabolic peak + octave guard."""
    x = np.asarray(x, dtype=np.float32)
    n = max(0, (len(x) - WIN) // HOP + 1)
    lo, hi = int(SR / FMAX), int(SR / FMIN)
    f0 = np.zeros(n, dtype=np.float32)
    peak = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
    for i in range(n):
        w = x[i * HOP:i * HOP + WIN]
        w = w - w.mean()
        e = float(np.dot(w, w))
        if e / WIN < (0.1 * peak) ** 2 or e <= 1e-9:
            continue
        best, bl = 0.0, 0
        r = np.zeros(hi + 2, dtype=np.float32)
        for lag in range(lo - 1, hi + 2):
            a, b = w[:WIN - lag], w[lag:]
            d = float(np.dot(a, a) * np.dot(b, b))
            r[lag] = float(np.dot(a, b)) / np.sqrt(d) if d > 0 else 0.0
        for lag in range(lo, hi + 1):
            if r[lag] > r[lag - 1] and r[lag] >= r[lag + 1] and r[lag] > best + 0.03:   # prefer the shortest strong lag
                best, bl = r[lag], lag
                if best > 0.9: break
        if best < 0.5 or bl == 0:
            continue
        a, b, c = r[bl - 1], r[bl], r[bl + 1]
        den = a - 2 * b + c
        off = 0.5 * (a - c) / den if abs(den) > 1e-9 else 0.0
        f0[i] = SR / (bl + off)
    return smooth(f0)


def smooth(f0):
    """Fix octave jumps against the running median and drop isolated voiced frames."""
    f = f0.copy()
    v = f[f > 0]
    if len(v) < 3:
        return f
    med = float(np.median(v))
    for i in range(len(f)):
        if f[i] <= 0: continue
        while f[i] > med * 1.9: f[i] /= 2
        while f[i] < med / 1.9: f[i] *= 2
    for i in range(len(f)):
        if f[i] > 0 and (i == 0 or f[i - 1] == 0) and (i == len(f) - 1 or f[i + 1] == 0):
            f[i] = 0
    g = f.copy()
    for i in range(1, len(f) - 1):
        if f[i - 1] > 0 and f[i] > 0 and f[i + 1] > 0:
            g[i] = sorted((f[i - 1], f[i], f[i + 1]))[1]
    return g


def semis(f):
    return 12.0 * np.log2(f / 100.0)


POINTS = 5


def contour(f0, t0, t1):
    """POINTS evenly spaced semitone values over the voiced frames in [t0, t1) seconds, or None if too little voice."""
    a, b = max(0, int(t0 * 100)), min(len(f0), int(t1 * 100))
    seg = f0[a:b]
    idx = np.nonzero(seg > 0)[0]
    if len(idx) < 4:
        return None, 0
    # the longest voiced run (allowing 2-frame gaps): the rime
    runs, s, p = [], idx[0], idx[0]
    for k in idx[1:]:
        if k - p > 3:
            runs.append((s, p)); s = k
        p = k
    runs.append((s, p))
    s, p = max(runs, key=lambda r: r[1] - r[0])
    vals = semis(seg[s:p + 1][seg[s:p + 1] > 0])
    if len(vals) < 4:
        return None, 0
    # skip the first 15 %: the pitch there still belongs to the consonant / previous tone
    k = int(len(vals) * 0.15)
    vals = vals[k:]
    xs = np.linspace(0, len(vals) - 1, POINTS)
    return np.interp(xs, np.arange(len(vals)), vals), len(vals)
