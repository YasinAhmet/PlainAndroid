"""Reads the frame times hook.c writes, and works out the numbers. No GTK in here."""
import glob
import mmap
import os
import struct
import time

HEAD = struct.Struct("<8sQII8s32s")
DIR = os.environ.get("PLAINFPS_DIR") or os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "plainfps")
KEEP = 600  # seconds of frames held in memory
OLD = 6 * 3600


def _text(b):
    return b.split(b"\0")[0].decode(errors="replace")


class Source:
    """One running game (and graphics API)."""

    def __init__(self, path):
        self.path, self.seen, self.times = path, 0, []
        with open(path, "rb") as f:
            self.map = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        magic, _, self.pid, self.slots, api, name = HEAD.unpack_from(self.map)
        if magic != b"PLFPS01\0" or len(self.map) < HEAD.size + 8 * self.slots:
            raise ValueError(path)
        self.api, self.name = _text(api), _text(name) or "?"
        self.label = f"{self.name} ({self.api})"

    def poll(self):
        """Take in the new frames. Times are seconds of the monotonic clock."""
        count = struct.unpack_from("<Q", self.map, 8)[0]
        # The oldest slots may be overwritten while they are read, so stay a little away from them.
        for i in range(max(self.seen, count - self.slots + 256), count):
            self.times.append(struct.unpack_from("<Q", self.map, HEAD.size + 8 * (i % self.slots))[0] / 1e9)
        self.seen = count
        if self.times and self.times[0] < self.times[-1] - KEEP - 30:
            self.times = since(self.times, self.times[-1] - KEEP)

    @property
    def last(self):
        return self.times[-1] if self.times else 0


def since(times, t):
    from bisect import bisect_left
    return times[bisect_left(times, t):]


def scan(known):
    """Add new games to [known] (path -> Source); files of games long gone are deleted."""
    now = time.monotonic()
    for p in glob.glob(os.path.join(DIR, "*.ring")):
        if p in known and os.stat(p).st_ino == known[p].ino:
            continue
        try:
            s = Source(p)
            s.ino = os.stat(p).st_ino
        except (OSError, ValueError):
            continue  # just being made
        s.poll()
        if s.last and not now - OLD < s.last <= now + 1:  # in the future: from before a restart of the computer
            os.unlink(p)
            continue
        known[p] = s
    for p in [p for p in known if not os.path.exists(p)]:
        del known[p]


def gaps(times):
    """[(time, milliseconds since the frame before)]"""
    return [(b, (b - a) * 1000) for a, b in zip(times, times[1:])]


def low(ms, part):
    """FPS of the slowest [part] of the frames (0.01 = "1% low"): from their average frame time."""
    worst = sorted(ms, reverse=True)[:max(1, int(len(ms) * part))]
    return 1000 * len(worst) / sum(worst)


def stats(times, now):
    """now, average, 1% low, 0.1% low, worst frame time; None where there are too few frames to say."""
    ms = [m for _, m in gaps(times)]
    recent = since(times, now - 1)
    return {
        "now": float(len(recent)) if times else None,
        "avg": 1000 * len(ms) / sum(ms) if ms and sum(ms) else None,
        "low1": low(ms, 0.01) if len(ms) >= 100 else None,
        "low01": low(ms, 0.001) if len(ms) >= 1000 else None,
        "worst": max(ms) if ms else None,
    }


def per_second(times, start, end, step):
    """[(time, FPS)] in steps of [step] seconds on fixed clock marks, so the line doesn't wobble while it scrolls."""
    import math
    if not times:
        return []
    counts, first = {}, math.ceil(start / step)
    for t in times:
        counts[math.floor(t / step)] = counts.get(math.floor(t / step), 0) + 1
    first = max(first, math.floor(times[0] / step) + 1)
    return [((i + 1) * step, counts.get(i, 0) / step) for i in range(first, math.floor(end / step))]
