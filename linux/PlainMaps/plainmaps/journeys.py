"""Journeys by public transport and by the clock: what is asked of transit.c and what its answers mean. Port of Journeys.kt.
Every line is a pattern: stops in order, how far along in time each is, and when its vehicles start. That comes from the city's
timetable (buses), from shared/maps/times_*.json (rail, ferries, dolmuş), or, where nobody publishes any, is a guess and shown as one."""
from array import array
from math import floor
import copy
import ctypes as C
import json
import threading

from . import codec, geo
from .db import HAIL, Mode, mode_color
from .lang import tr
from .native import lib
from .store import shared
from .text import norm

DAY = 86_400
TIMETABLE, HEADWAY, GUESS = range(3)
SPEED = {Mode.BUS: 16, Mode.METRO: 33, Mode.TRAM: 17, Mode.CABLE: 14, Mode.FERRY: 18, Mode.TRAIN: 42, Mode.METROBUS: 34, Mode.DOLMUS: 19}  # km/h with the stops
# without any published time: from, to, every (minutes)
USUAL = {Mode.BUS: (390, 1350, 20), Mode.METRO: (360, 1440, 6), Mode.TRAM: (360, 1440, 8), Mode.CABLE: (480, 1200, 10), Mode.FERRY: (420, 1260, 40),
         Mode.TRAIN: (360, 1410, 15), Mode.METROBUS: (0, 1440, 5), Mode.DOLMUS: (360, 1380, 10)}
RAIL = Mode.METRO, Mode.TRAM, Mode.CABLE, Mode.TRAIN
ALL_MODES = 0xFF
MARGIN = {"hasty": 0, "normal": 60, "careful": 180}  # seconds to spare at a change, besides the walk


def walk_time(m):
    """Seconds on foot: 80 m a minute, the way 1.3 times as long as the straight line."""
    return int(m * 0.975)


class Pattern:
    """One way a line runs. [stops]: indexes into the network's stops; [far]: how far along, in time."""
    __slots__ = "store", "variant", "line", "ref", "name", "mode", "color", "stops", "far", "trips", "bands", "source", "start", "fits"

    def __init__(self, store, variant, line, ref, name, mode, color, stops, far, trips, bands, source=""):
        self.store, self.variant, self.line, self.ref, self.name, self.mode, self.color = store, variant, line, ref, name, mode, color
        self.stops, self.far, self.trips, self.bands, self.source = stops, far, trips, bands, source
        self.fits = False  # [variant] is this very way of the line, not a longer one it is drawn along


class Network:
    """All lines of [stores] as the engine wants them."""

    def __init__(self, stores):
        self.lat, self.lon, self.name, self.of, self.hub = array("d"), array("d"), [], [], bytearray()  # of: (store, id), or None for a stop of a times file
        self.patterns = []
        files = [self._times(s) for s in stores]
        near = self._services(files)
        for s, f in zip(stores, files):
            self._city(s, f, near)
        self.labels, self.lock = {}, threading.Lock()
        self._build()

    def _stop(self, lat, lon, name, of, hub):
        self.lat.append(lat)
        self.lon.append(lon)
        self.name.append(name)
        self.of.append(of)
        self.hub.append(hub)
        return len(self.name) - 1

    @staticmethod
    def _times(store):
        try:
            with open(shared(f"times_{store.city.id}.json"), encoding="utf-8") as f:
                d = json.load(f)
            return d if d.get("v") == 1 else {}
        except (OSError, ValueError):
            return {}

    def _services(self, files):
        """The lines of the times files. Returns their stops in a grid of 0.005°, to find what they stand for on the map."""
        at, grid = {}, {}
        for f in files:
            for r in f.get("lines", ()):
                st = []
                for name, la, lo, _ in r["stops"]:
                    key = r["mode"], name, round(la * 1e4), round(lo * 1e4)
                    if key not in at:
                        i = at[key] = self._stop(la, lo, name, None, 1)
                        grid.setdefault((floor(la / 0.005), floor(lo / 0.005)), []).append(i)
                    st.append(at[key])
                far = [x[3] for x in r["stops"]]
                kind = GUESS if r.get("guess") else HEADWAY
                self.patterns.append(Pattern(None, 0, ("t", r["mode"], norm(r["ref"] or r["name"])), r["ref"], r["name"], r["mode"], mode_color(r["mode"]), st, far,
                                             [(days, t, far[-1]) for days, l in r.get("trips", ()) for t in l], [(*b, far[-1], kind) for b in r.get("every", ())], r["src"]))
        return grid

    def _city(self, s, times, grid):
        at, services = {}, len([p for p in self.patterns if p.store is None])
        rows = s.q("SELECT id,name,lat,lon,mode FROM stop ORDER BY id")
        own = {}
        for id, name, la, lo, m in rows:
            own[id] = name, la, lo, m
        trips = {}
        for v, days, start, dur in s.q("SELECT variant,days,start,dur FROM trip ORDER BY variant,start,days,dur"):
            trips.setdefault(v, []).append((days, start, dur))
        dolmus = {v: b for ids, b in times.get("dolmus", ()) for v in ids}
        close = {}  # stop → the stops of times files within 350 m

        def around(id):
            if id not in close:
                _, la, lo, _ = own[id]
                cy, cx = floor(la / 0.005), floor(lo / 0.005)
                close[id] = {i for y in (-1, 0, 1) for x in (-1, 0, 1) for i in grid.get((cy + y, cx + x), ()) if geo.dist(la, lo, self.lat[i], self.lon[i]) <= 350}
            return close[id]

        for id, line, ref, name, mode, color, st, d in s.q("SELECT v.id,v.line,l.ref,l.name,l.mode,l.color,v.stops,v.dists FROM variant v JOIN line l ON l.id=v.line ORDER BY v.id"):
            st, d = codec.numbers(st), codec.numbers(d)
            if len(st) < 2 or len(d) != len(st) or any(i not in own for i in st):
                continue
            if mode in RAIL or mode == Mode.FERRY:
                if self._covered([around(i) for i in st], mode, services, s, id, color):
                    continue
            for i in range(1, len(d)):
                d[i] = max(d[i], d[i - 1])
            usual = max(60, int(d[-1] / 1000 / SPEED[mode] * 3600))
            t = [(days, start, dur if usual / 5 < dur < usual * 4 + 1800 else usual) for days, start, dur in trips.get(id, ()) if start < 129_600]
            if t:
                bands = []
            elif id in dolmus:
                bands = [(*b, usual, HEADWAY) for b in dolmus[id]]
            else:
                a, b, every = USUAL[mode]
                bands = [(127, a * 60, b * 60, every * 60, usual, GUESS)]
            for i in st:
                if i not in at:
                    n, la, lo, m = own[i]
                    at[i] = self._stop(la, lo, n, (s, i), m not in (Mode.BUS, Mode.DOLMUS))
            self.patterns.append(Pattern(s, id, (s.city.id, line), ref, name, mode, color, [at[i] for i in st], d, t, bands))

    def _covered(self, near, mode, services, store, id, color):
        """A line of the map that a times file has: that one is used, drawn along this one."""
        hit, all_ = False, set().union(*near)
        for p in self.patterns[:services]:
            if p.mode != mode and not (p.mode in RAIL and mode in RAIL) or not (near[0] or near[-1]):
                continue
            place = {i: n for n, i in enumerate(p.stops)}
            if mode == Mode.FERRY:
                a, b = (min((place[i] for i in l if i in place), default=-1) for l in (near[0], near[-1]))
                fits = -1 < a < b
            else:
                last, got = -1, 0
                for l in near:
                    n = min((place[i] for i in l if i in place and place[i] >= last), default=-1)
                    if n >= 0:
                        last, got = n, got + 1
                fits = got >= 2 and got * 5 >= len(near) * 4
            if fits:
                hit = True
            if not p.fits and (fits or p.variant == 0 and mode != Mode.FERRY and sum(i in all_ for i in p.stops) * 5 >= len(p.stops) * 4):
                p.variant, p.fits = (store, id), fits
                if mode != Mode.FERRY:
                    p.color = color
        return hit

    def _build(self):
        po, ps, pw, pline, pmode, trips, bands = array("i", [0]), array("i"), array("i"), array("i"), array("i"), array("i"), array("i")
        lines = {}
        for n, p in enumerate(self.patterns):
            p.start = len(ps)
            ps.extend(p.stops)
            pw.extend(p.far)
            po.append(len(ps))
            pline.append(lines.setdefault(p.line, len(lines)))
            pmode.append(p.mode)
            for t in p.trips:
                trips.extend((n, *t))
            for b in p.bands:
                bands.extend((n, *b))
            p.trips = len(p.trips)
        a = [x.buffer_info()[0] for x in (self.lat, self.lon, po, ps, pw, pline, pmode, trips, bands)]
        self.h = lib.pt_net(len(self.name), a[0], a[1], bytes(self.hub), len(self.patterns), *a[2:7], len(trips) // 4, a[7], len(bands) // 7, a[8])

    def label(self, i):
        """A stop's name; for a dolmuş stop without one, what it is near to."""
        if i not in self.labels:
            of = self.of[i]
            self.labels[i] = of[0].where(of[0].stop(of[1])) if of and self.name[i] in (HAIL, "Minibüs Durağı") else self.name[i]
        return self.labels[i]

    def shape(self, p, i, j):
        """The part of a line between two of its stops, as flat lon, lat arrays."""
        seq = [(self.lat[s], self.lon[s]) for s in p.stops[i:j + 1]]
        store, v = (p.store, p.variant) if p.store else p.variant or (None, 0)
        parts = store.geometry(store.variant(v)) if store else []
        return cut(parts, seq)

    def __del__(self):
        if h := getattr(self, "h", None):
            lib.pt_free(h)
            self.h = None


def cut(parts, seq, whole=True):
    """The piece of a drawn line from the first to the last of [seq] (lat, lon); those joined when it does not fit them."""
    straight = [array("d", (c for la, lo in seq for c in (lo, la)))]
    if whole and len(parts) > 1:  # rail routes are drawn in pieces: join what touches
        from .osm import join
        rings, chains = join(parts, False)
        parts = chains + rings
    a, b = seq[0], seq[-1]

    def nearest(p, s, after=0):
        return min(range(after, len(p) // 2), key=lambda k: ((p[2 * k] - s[1]) * 0.76) ** 2 + (p[2 * k + 1] - s[0]) ** 2, default=0)

    best = None
    for p in parts:
        x, y = nearest(p, a), nearest(p, b)
        if y <= x and p[:2] == p[-2:]:  # a loop: go on past its start
            p = p + p[2:]
            y = nearest(p, b, x)
        d = geo.dist(*a, p[2 * x + 1], p[2 * x]) + geo.dist(*b, p[2 * y + 1], p[2 * y])
        if x != y and (best is None or d < best[0]):
            best = d, p[2 * x:2 * y + 2] if x < y else array("d", (c for k in range(x, y - 1, -1) for c in (p[2 * k], p[2 * k + 1])))
    if not best or best[0] > 800:
        if len(seq) > 2:  # drawn with gaps: stop by stop
            return [x for s in zip(seq, seq[1:]) for x in cut(parts, s, False)]
        return straight
    # a line that visits a street twice can give a far too long piece: the stops say how long it should be
    p = best[1]
    length = sum(geo.dist(p[k + 1], p[k], p[k + 3], p[k + 2]) for k in range(0, len(p) - 3, 2))
    return [p] if length < 2.2 * sum(geo.dist(*x, *y) for x, y in zip(seq, seq[1:])) + 1500 else straight


def _text(p):
    try:
        return json.loads(C.string_at(p))
    finally:
        lib.pt_text_free(p)


class Way:
    """One departure at a stop and what it leads to: a fork of a journey."""

    def __init__(self, j, same, back=None):
        self.j, self.dep, self.arrive, self.legs = j, j.legs[0].dep, j.arrive, j.legs  # j: the journey from this stop on
        self.by = self.dep - self.legs[0].wait  # when one has to be at the stop
        self.same = same  # the planned line again
        self.back = back  # the ref of the planned vehicle one is back on later: nothing is lost


class Leg:
    """One ride. All times are seconds from midnight of the day asked for."""

    def __init__(self, net, d):
        self.net, self.n, self.p, self.i, self.j = net, d["p"], net.patterns[d["p"]], d["i"], d["j"]
        self.at, self.dep, self.arr, self.walk = d["at"], d["dep"], d["arr"], d["walk"]  # at: when one is at its stop as planned; walk: seconds to it
        self.every, self.wait, self.kind, self.sure = d["every"], d["wait"], d["kind"], d["sure"]  # sure: how often of 100 times it is caught; "every 10 minutes": the wait counted for it
        self.also = [(net.patterns[p], i, j) for p, i, j in d["also"]]  # lines that do the same: whichever comes first
        self.ways, self.missed, self.early, self.last = [], [], [], False

    @property
    def ref(self):
        return self.p.ref or self.p.name

    @property
    def color(self):
        return self.p.color

    @property
    def board(self):
        return self.net.label(self.p.stops[self.i])

    @property
    def alight(self):
        return self.net.label(self.p.stops[self.j])

    @property
    def head(self):
        """Where it goes."""
        return self.net.label(self.p.stops[-1])

    @property
    def about(self):
        """Its times are not to the minute: it goes every so often, or nobody publishes when."""
        return self.every > 0

    @property
    def spare(self):
        """Seconds between being there and the departure."""
        return self.dep - self.at

    def place(self, j):
        s = self.p.stops[j]
        return self.net.lat[s], self.net.lon[s]

    def calls(self):
        """[(stop's name, time)] from boarding to getting off."""
        f, t = self.p.far, self.arr - self.dep
        a, all_ = f[self.i], f[self.j] - f[self.i] or 1
        return [(self.net.label(self.p.stops[k]), self.dep + t * (f[k] - a) // all_) for k in range(self.i, self.j + 1)]

    def shape(self):
        return self.net.shape(self.p, self.i, self.j)

    def best(self, t):
        """What to take when one is at the stop at [t]: the way that is there first; of equal ones the planned one, else the next to come."""
        return min((w for w in self.ways if w.by >= t), key=lambda w: (w.arrive, w.dep != self.dep, w.dep), default=None)


class Journey:
    def __init__(self, net, leave, arrive, walk, end, chance, legs):
        self.net, self.leave, self.arrive, self.walk, self.end, self.chance, self.legs, self.tags = net, leave, arrive, walk, end, chance, legs, []

    @classmethod
    def read(cls, net, d):
        return cls(net, d["leave"], d["arrive"], d["walk"], d["end"], d["chance"], [Leg(net, l) for l in d["legs"]])

    def rest(self, n):
        """The same from its ride [n] on."""
        l = self.legs[n:]
        return Journey(self.net, l[0].dep, self.arrive, sum(x.walk for x in l[1:]) + self.end, self.end, self.chance, l)

    @property
    def key(self):
        return ">".join(l.ref for l in self.legs)

    def matches(self, key):
        refs = key.split(">")
        return len(refs) == len(self.legs) and all(r in [(p.ref or p.name) for p in (l.p, *(x[0] for x in l.also))] for l, r in zip(self.legs, refs))

    @property
    def sure(self):
        """Every ride is from a timetable."""
        return not any(l.about for l in self.legs)

    @property
    def guessed(self):
        return any(l.kind == GUESS for l in self.legs)

    @property
    def late(self):
        """When one is there if the tightest change fails: the plan B that costs most."""
        return max((l.missed[0].arrive for l in self.legs[1:] if l.missed), default=self.arrive)

    @property
    def risk(self):
        """0: whatever fails costs little or hardly fails; 1: that hardly fails, but costs an hour or the night; 2: a change is tight; 3: one is likely missed."""
        if len(self.legs) < 2 or self.late <= self.arrive + 600 and all(l.missed for l in self.legs[1:]):
            return 0
        return 3 if self.chance < 60 else 2 if self.chance < 85 else int(any(l.last for l in self.legs[1:]))


class Answer:
    """What a search found. [journeys]: best first; [last]: the latest one can leave to be there before the night's end, or None."""

    def __init__(self, t0, until, last, far):
        self.t0, self.until, self.last, self.far, self.journeys = t0, until, last, far, []  # far: metres to the first and from the last stop, when they are no longer near


TAGS = "fastest", "changes", "walking", "surest", "latest"


def tag_name(t):
    return {"fastest": tr("Fastest", "En hızlı"), "changes": tr("Fewest changes", "En az aktarma"), "walking": tr("Least walking", "En az yürüme"),
            "surest": tr("Safest", "En güvenli"), "latest": tr("Leaves latest", "En geç çıkış")}[t]


def _tag(js, arrive):
    if len(js) < 2:
        return
    for name, key, gap in (("fastest", (lambda j: j.arrive - j.leave) if arrive else (lambda j: j.arrive), 60), ("changes", lambda j: len(j.legs), 1), ("walking", lambda j: j.walk, 120),
                           ("surest", lambda j: -j.chance, 5), ("latest", lambda j: -j.leave, 60)):
        l = sorted(js, key=key)
        if key(l[1]) - key(l[0]) >= gap:
            l[0].tags.append(name)


def plan(net, *args, **kw):
    """See [_plan]. One at a time: the engine keeps one day's trips."""
    with net.lock:
        return _plan(net, *args, **kw)


def _plan(net, a, b, t, day, arrive=False, modes=ALL_MODES, margin=60, rides=4, most=8, forks=True):
    """The [Answer] for going from a to b (lat, lon), leaving at [t] (seconds from midnight of [day], 0 = Monday) or being there by then.
    None when nothing goes there."""
    na, nb = lib.pt_nearest(net.h, *a, modes), lib.pt_nearest(net.h, *b, modes)
    if na < 0:
        return None
    q = None
    for more in (0, 700, 2000, 4500):  # only as far on foot as it takes for something to go
        ra, rb = max(600, na + 200) + more, max(600, nb + 200) + more
        if q := lib.pt_plan(net.h, day, *a, *b, ra, rb, t, arrive, 0, rides, modes, margin):
            break
    if not q:
        return None
    boards = q
    try:
        r = _text(lib.pt_journeys(q, most))
        far = tuple(x if x > 600 else 0 for x in (na, nb))
        out = Answer(r["t0"], r["until"], r["last"] if r["last"] >= 0 else None, far)
        out.journeys = [Journey.read(net, j) for j in r["journeys"]]
        if not (arrive and forks):
            _tag(out.journeys, arrive)
        if forks and out.journeys:
            if arrive:
                boards = lib.pt_plan(net.h, day, *a, *b, ra, rb, t, 1, 4500, rides, modes, margin)
            for j in out.journeys:
                for n, l in enumerate(j.legs):
                    _forks(net, boards, j, n, l)
    finally:
        if boards != q:
            lib.pt_plan_free(boards)
        lib.pt_plan_free(q)
    if forks:
        # where nothing is left in the time looked at: what goes later, if anything does
        again = {}
        for j in out.journeys:
            for n, l in enumerate(j.legs):
                _later(net, again, j, n, l, b, day, modes, margin, rides)
    if arrive and forks:  # those have time to spare in case something fails: also the last one that is there in time when nothing does
        js, best = out.journeys, None
        for j in js:
            for w in j.legs[0].ways:
                leave = w.by - w.legs[0].walk - j.legs[0].walk
                if w.arrive <= t and w.j.chance >= 40 and (not best or (leave, -w.arrive) > best[0]):
                    best = (leave, -w.arrive), j, w
        if best and best[0][0] >= max(j.leave for j in js) + 240:
            js.insert(1, _switch(net, best[1], 0, best[2], b, day, modes, margin, rides))
        _tag(js, arrive)
    return out


def _later(net, again, j, n, l, b, day, modes, margin, rides):
    """What goes much later, when nothing else does; and whether missing this ride costs much."""
    if not l.missed:
        key = l.p.stops[l.i], l.dep // 300, n
        if key not in again:
            again[key] = _plan(net, l.place(l.i), b, l.dep + 60, day, False, modes, margin, max(1, rides - n), 3, False)
        l.missed = [Way(x, x.legs[0].p.line == l.p.line) for x in (again[key].journeys if again[key] else ())]
    l.last = not l.missed or l.missed[0].arrive - j.arrive > 5400


def _forks(net, q, j, n, l, taken=None):
    """What else leaves at a leg's stop, before it and after it. [taken]: the rides before it in the plan [q], when not all."""
    rows = _text(lib.pt_board(q, l.p.stops[l.i], n if taken is None else taken, l.at - (1200 if n else 0), l.dep + 5400, l.n))
    ways = []
    for r in rows:
        w = Journey.read(net, r)
        if w.legs[0].p.line == l.p.line and w.legs[0].dep == l.dep:  # the plan itself
            ways.append(Way(j.rest(n), True))
            continue
        # the planned vehicle, boarded later on: the same way from there
        back = next((x.ref for y in w.legs[1:] for x in j.legs[n + 1:] if y.p is x.p and y.arr == x.arr), None) if w.arrive <= j.arrive + 60 else None
        ways.append(Way(w, w.legs[0].p.line == l.p.line, back))
    best, l.ways = 1 << 60, []
    for w in reversed(ways):  # by departure: worth taking only when nothing later is there as early
        if w.arrive < best or w.same and w.dep == l.dep:
            best = min(best, w.arrive)
            l.ways.insert(0, w)
    after = [w for w in ways if w.dep > l.dep]
    if l.every:  # it comes again in a while, whenever that is
        after = [w for w in after if not w.same or w.dep >= l.dep + l.every // 2]
    # first the best plan B, then the next one of the same line, then the other good ones
    good = sorted(after, key=lambda w: (w.arrive, w.dep))
    good = [w for w in good if w.arrive <= good[0].arrive + 2700]
    l.missed = _firsts(good[:1] + [w for w in after if w.same][:1] + good, 4)
    l.early = _firsts(sorted((w for w in ways if w.by < l.dep - l.wait and w.arrive < j.arrive - 90 and not (w.same and l.every)), key=lambda w: (-w.dep, w.arrive)), 2)


def switch(net, *args, **kw):
    """See [_switch]. One at a time."""
    with net.lock:
        return _switch(net, *args, **kw)


def _switch(net, j, n, way, b, day, modes=ALL_MODES, margin=60, rides=4):
    """The journey [j] when [way] is taken at its leg [n] instead: with its own forks from there on."""
    rest, old = way.j, j.legs[n]
    l = copy.copy(rest.legs[0])  # as it is seen from the ride before, or from the start
    l.walk += old.walk
    l.at = min(l.dep, old.at + rest.legs[0].walk)
    before, by = [copy.copy(x) for x in j.legs[:n]], l.dep - l.wait - l.walk
    for x in reversed(before):  # one is early only when the rides before were
        if x.arr <= by:
            break
        x.arr, x.dep, x.at = by, min(x.dep, by), min(x.at, x.dep, by)
        by = x.dep - x.wait - x.walk
    legs = before + [l] + rest.legs[1:]
    chance = rest.chance
    for x in legs[1:n]:
        chance = chance * x.sure // 100
    out = Journey(net, j.leave if n else l.dep - l.wait - l.walk, rest.arrive, sum(x.walk for x in legs) + rest.end, rest.end, chance, legs)
    nb = lib.pt_nearest(net.h, *b, modes)
    q = lib.pt_plan(net.h, day, *l.place(l.i), *b, 400, max(600, nb + 200, walk_reach(rest.end)), l.dep - 900, 0, 0, max(1, rides - n), modes, margin)
    if q:
        try:
            for k, x in enumerate(legs[n:]):
                _forks(net, q, out, k + n, x, k)
        finally:
            lib.pt_plan_free(q)
    for k, x in enumerate(before):
        x.ways = [Way(out.rest(k), True) if w.same and w.dep == j.legs[k].dep else w for w in x.ways]
    again = {}
    for k, x in enumerate(legs):
        _later(net, again, out, k, x, b, day, modes, margin, rides)
    return out


def walk_reach(sec):
    """How far one gets on foot, with a little to spare."""
    return int(sec / 0.975) + 50


def _firsts(ways, most):
    """The first of each line."""
    out = {}
    for w in ways:
        out.setdefault(w.legs[0].p.line, w)
    return list(out.values())[:most]
