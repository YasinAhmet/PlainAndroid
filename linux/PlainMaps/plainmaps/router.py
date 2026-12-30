"""Journeys from A to B by line contacts: fewest changes first, then the shortest ride. Port of Router.kt.
No street routing: only the lines and where their stops lie within 250 m of each other. Several cities form one network."""
from array import array
from math import cos, floor, radians, sqrt
import time

from . import codec, geo
from .db import DOLMUS_STOP0, DOLMUS_VAR0, Mode, Times

TRANSFER, KLAT = 250.0, 111_320.0
INF = float("inf")


# Where there is no timetable: km/h between stops and the seconds until one comes. Rough, and shown as such.
SPEED = {Mode.BUS: 16, Mode.METRO: 33, Mode.TRAM: 17, Mode.CABLE: 14, Mode.FERRY: 18, Mode.TRAIN: 42, Mode.METROBUS: 34, Mode.DOLMUS: 19}
WAIT = {Mode.BUS: 600, Mode.METRO: 240, Mode.TRAM: 300, Mode.CABLE: 300, Mode.FERRY: 900, Mode.TRAIN: 480, Mode.METROBUS: 120, Mode.DOLMUS: 420}


def walk_time(m):
    """Seconds on foot: 80 m a minute, the way 1.3 times as long as the straight line."""
    return int(m * 1.3 / 80 * 60)


class Network:
    """[dolmus]: with the dolmuş lines."""

    def __init__(self, stores, dolmus=True):
        self.stop, self.lat, self.lon = [], [], []  # (store, id)
        self.var, self.line, self.stops, self.dists = [], [], [], []
        at = {}
        for s in stores:
            for id, la, lo in s.q("SELECT id,lat,lon FROM stop" + ("" if dolmus else f" WHERE id<{DOLMUS_STOP0}")):
                at[s, id] = len(self.stop)
                self.stop.append((s, id))
                self.lat.append(la)
                self.lon.append(lo)
        self.serves = [[] for _ in self.stop]
        for s in stores:
            for id, line, st, d in s.q("SELECT id,line,stops,dists FROM variant" + ("" if dolmus else f" WHERE id<{DOLMUS_VAR0}")):
                ix = [at.get((s, i), -1) for i in codec.numbers(st)]
                d = codec.numbers(d)
                if len(ix) < 2 or -1 in ix or len(d) != len(ix):
                    continue
                v = len(self.var)
                self.var.append((s, id))
                self.line.append((s, line))
                self.stops.append(ix)
                self.dists.append(d)
                for pos, i in enumerate(ix):
                    self.serves[i].append((v, pos))
        self.klon = KLAT * cos(radians(sum(self.lat) / len(self.lat) if self.lat else 40))
        self.grid = {}
        for i in range(len(self.stop)):
            self.grid.setdefault((floor(self.lat[i] * KLAT / TRANSFER), floor(self.lon[i] * self.klon / TRANSFER)), []).append(i)
        self._near = {}

    def dist(self, i, la, lo):
        return sqrt(((self.lat[i] - la) * KLAT) ** 2 + ((self.lon[i] - lo) * self.klon) ** 2)

    def within(self, la, lo, r):
        """(stop, metres) around a place."""
        k = int(r / TRANSFER) + 1
        if k > 60:
            return [(i, d) for i in range(len(self.stop)) if (d := self.dist(i, la, lo)) <= r]
        cy, cx = floor(la * KLAT / TRANSFER), floor(lo * self.klon / TRANSFER)
        return [(i, d) for y in range(cy - k, cy + k + 1) for x in range(cx - k, cx + k + 1) for i in self.grid.get((y, x), ()) if (d := self.dist(i, la, lo)) <= r]

    def near(self, i):
        n = self._near.get(i)
        if n is None:
            n = self._near[i] = [(j, int(d)) for j, d in self.within(self.lat[i], self.lon[i], TRANSFER)]
        return n

    def nearest(self, la, lo):
        return min((self.dist(i, la, lo) for i in range(len(self.stop))), default=None)


class Journey:
    def __init__(self, legs, start, end, ride, walk):
        self.legs, self.start, self.end, self.ride, self.walk = legs, start, end, ride, walk  # legs: (variant, from, to)

    @property
    def changes(self):
        return len(self.legs) - 1

    @property
    def score(self):
        return self.ride + 4 * self.walk


# a label is (cost, ride, walk, start, previous label, leg, line)

def _keep(at, s, lab, most):
    """Up to [most] labels per stop, one per line (the cheapest)."""
    l = at.get(s)
    if l is None:
        at[s] = [lab]
        return
    for i, o in enumerate(l):
        if o[6] == lab[6]:
            if lab[0] < o[0]:
                l[i] = lab
            return
    if len(l) < most:
        l.append(lab)
        return
    w = max(range(len(l)), key=lambda i: l[i][0])
    if lab[0] < l[w][0]:
        l[w] = lab


def find(net, a, b, ra=500.0, rb=500.0, max_changes=2, k=3, per_stop=4, by_score=False):
    """Up to [k] journeys with different line sequences, best first. In each round every line reachable so far is ridden
    to all of its later stops; changes are allowed between stops within TRANSFER of each other."""
    board = {s: [(4 * int(d), 0, int(d), int(d), None, None, None)] for s, d in net.within(*a, ra)}
    goal = {s: int(d) for s, d in net.within(*b, rb)}
    if not board or not goal:
        return []
    found, first = [], None
    for round_ in range(max_changes + 1):
        if first is not None and round_ > first + 1:
            break
        on = {}  # variant → (cost less the way so far, label, boarding position)
        for s, ls in board.items():
            for v, pos in net.serves[s]:
                if pos >= len(net.stops[v]) - 1:
                    continue
                line, d = net.line[v], net.dists[v][pos]
                cur = on.get(v)
                for l in ls:
                    if l[6] != line and (cur is None or l[0] - d < cur[0]):
                        cur = on[v] = l[0] - d, l, pos
        arrive = {}
        for v, (_, l, pos) in on.items():
            stops, dists, line = net.stops[v], net.dists[v], net.line[v]
            base = dists[pos]
            for j in range(pos + 1, len(stops)):
                ride = dists[j] - base
                _keep(arrive, stops[j], (l[0] + ride, l[1] + ride, l[2], l[3], l, (v, pos, j), line), per_stop)
        for s, d in goal.items():
            for l in arrive.get(s, ()):
                legs, x = [], l
                while x and x[5]:
                    legs.insert(0, x[5])
                    x = x[4]
                found.append(Journey(legs, l[3], d, l[1], l[2] + d))
                if first is None:
                    first = round_
        if round_ == max_changes:
            break
        board = {}
        for s, ls in arrive.items():
            for q, walk in net.near(s):
                for l in ls:
                    _keep(board, q, (l[0] + 4 * walk + 300, l[1], l[2] + walk, l[3], l[4], l[5], l[6]), per_stop)
    found.sort(key=(lambda j: j.score + 1500 * j.changes) if by_score else lambda j: (j.changes, j.score))
    seen, out = set(), []
    for j in found:
        key = tuple(net.line[l[0]] for l in j.legs)
        if key not in seen:
            seen.add(key)
            out.append(j)
    return out[:k]


def find_always(net, a, b, k=3):
    """(journeys, widened). When no journey ends within 500 m, the start may be the stop nearest to it and the journey ends at
    the nearest stop the lines reach; the rest is on foot, and little walking counts more than few changes."""
    if j := find(net, a, b, k=k):
        return j, False
    na, nb = net.nearest(*a), net.nearest(*b)
    if na is None:
        return [], False
    ra = max(500.0, na + 300)
    for rb in (500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0, 32000.0, 1e7):
        if rb < nb or ra == rb == 500:
            continue
        if j := find(net, a, b, ra, rb, 3, k, by_score=True):
            return j, True
    return [], True


def parallels(net, j, b, most=60):
    """For each leg, the other lines that do the same job: "take whichever comes first". They stop within 150 m of its
    boarding stop and later near the next one (or, on the last leg, about where it ends), and not the long way round."""
    out = []
    for n, (v, frm, to) in enumerate(j.legs):
        stops, last = net.stops[v], n == len(j.legs) - 1
        start, end = stops[frm], stops[to]
        ride = net.dists[v][to] - net.dists[v][frm]
        if last:
            target, reach = b, max(500.0, j.end + TRANSFER)
        else:
            nv, nf, _ = j.legs[n + 1]
            t = net.stops[nv][nf]
            target, reach = (net.lat[t], net.lon[t]), TRANSFER
        best = {}
        for q, _ in net.within(net.lat[start], net.lon[start], 150.0):
            for w, pos in net.serves[q]:
                if net.line[w] == net.line[v]:
                    continue
                bj, bd = -1, INF
                for x in range(pos + 1, len(net.stops[w])):
                    s = net.stops[w][x]
                    d = net.dist(s, *target)
                    if d <= reach and d < bd - 1 and (not last or net.dist(s, net.lat[end], net.lon[end]) <= 1000):
                        bj, bd = x, d
                if bj < 0:
                    continue
                r = net.dists[w][bj] - net.dists[w][pos]
                if r <= ride * 1.5 + 1500 and (net.line[w] not in best or r < best[net.line[w]][1]):
                    best[net.line[w]] = (w, pos, bj), r
        out.append([l for l, _ in sorted(best.values(), key=lambda x: x[1])[:most]])
    return out


class Leg:
    """One ride of a route option, ready to be shown."""

    def __init__(self, net, leg):
        v, frm, to = leg
        self.store, id = net.var[v]
        self.v = self.store.variant(id)
        self.i, self.j = frm, to
        st = self.store.stops([self.v.stops[frm], self.v.stops[to]])
        self.board, self.alight = st[self.v.stops[frm]], st[self.v.stops[to]]
        for x in (self.board, self.alight):
            x.name = self.store.where(x)
        self.next = []  # the departures after one can be there
        self.meters = self.v.dists[to] - self.v.dists[frm]
        self.line = net.line[v]

    def _ride(self, dur):
        d = self.v.dists
        return int(dur * self.meters / (d[-1] or 1)) if dur else int(self.meters / 1000 / SPEED[self.v.mode] * 3600)

    def after(self, t, day):
        """(departure, arrival, from a timetable) of the first ride from [t] on, or None."""
        if not self.v.ntrips:
            return t + WAIT[self.v.mode], t + WAIT[self.v.mode] + self._ride(0), False
        l = Times.around(self.store.trips(self.v.id), self.v.dists, self.i, t, day, 4)
        self.next = [at for at, _ in l]
        return min(((at, at + self._ride(dur), True) for at, dur in l), key=lambda x: x[1], default=None)

    def before(self, t, day):
        """The latest time to be at the stop for being at the other end by [t], or None."""
        if not self.v.ntrips:
            return t - self._ride(0) - WAIT[self.v.mode]
        # one that leaves before [t] arrives later than it by at most the ride: the first of them that is in time
        l = Times.around(self.store.trips(self.v.id), self.v.dists, self.i, t, day, 60, True)
        return next((at for at, dur in l if at + self._ride(dur) <= t), None)

    def shape(self):
        return slice_(self.store, self.v, self.i, self.j)


class Option:
    """[plan]: [(leg taken, at the stop, departure, arrival, from a timetable)], one for each leg; None when nothing goes any more.
    [leave] and [arrive] are the whole journey's, door to door. All times are seconds from midnight of the day asked for."""
    plan = leave = arrive = None

    def __init__(self, j, legs, alts, widened):
        self.j, self.legs, self.alts, self.widened = j, legs, alts, widened
        self.gaps = [walk_time(geo.dist(x.alight.lat, x.alight.lon, y.board.lat, y.board.lon)) + 60 for x, y in zip(legs, legs[1:])] + [walk_time(j.end)]

    def forward(self, t, day):
        """Plans the rides from [t] on: at each stop the line that is there first at the other end."""
        self.plan, t = [], t + walk_time(self.j.start)
        for i in range(len(self.legs)):
            rides = [(r[1], r[0], n, l, r[2]) for n, l in enumerate(self.choices(i)) if (r := l.after(t, day))]
            if not rides:
                self.plan = None
                return
            arr, dep, _, l, sure = min(rides)
            self.plan.append((l, t, dep, arr, sure))
            t = arr + self.gaps[i]
        # no waiting at the first stop for what has a timetable
        self.leave, self.arrive = self.plan[0][2] - walk_time(self.j.start) - (0 if self.plan[0][4] else WAIT[self.plan[0][0].v.mode]), t

    def backward(self, t, day):
        """Plans them to be there by [t], leaving as late as possible."""
        for i in reversed(range(len(self.legs))):
            t -= self.gaps[i]
            t = max((x for l in self.choices(i) if (x := l.before(t, day)) is not None), default=None)
            if t is None:
                return
        self.forward(t - walk_time(self.j.start), day)

    @property
    def sure(self):
        """Every ride is from a timetable."""
        return bool(self.plan) and all(p[4] for p in self.plan)

    def choices(self, i):
        return [self.legs[i], *self.alts[i]]

    def next_any(self, i):
        """(time, leg) of the next departures of any line that does leg [i]."""
        return sorted(((t, l) for l in self.choices(i) for t in l.next), key=lambda x: x[0])

    @property
    def key(self):
        return ">".join(l.v.ref for l in self.legs)

    def matches(self, key):
        refs = key.split(">")
        return len(refs) == len(self.legs) and all(any(l.v.ref == r for l in self.choices(i)) for i, r in enumerate(refs))


def options(net, a, b, prefer=None, clock=None, arrive=False):
    """The route options to show, at most three, plus a saved route's own ([prefer]: "14B>429A"). [clock]: when to leave (now), or with
    [arrive] when to be there."""
    t = clock or time.localtime()
    now, day = t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec, t.tm_wday
    found, widened = find_always(net, a, b, 16 if prefer else 12)
    opts = [Option(j, [Leg(net, l) for l in j.legs], [[Leg(net, l) for l in ls] for ls in parallels(net, j, b)], widened) for j in found]
    for o in opts:
        (o.backward if arrive else o.forward)(now, day)

    def not_now(o):
        """None of a leg's lines leaves within two hours of being at its stop; or one would be there two hours early."""
        return not o.plan or any(dep - t > 7200 for _, t, dep, _, _ in o.plan) or o.leave - now > 7200 or arrive and now - o.arrive > 7200

    opts.sort(key=lambda o: (not_now(o), o.j.score + 1500 * o.j.changes) if widened else (not_now(o), o.j.changes, o.j.score))
    kept = []
    for o in opts:
        mine = [l.line for l in o.legs]
        sets = [{l.line for l in o.choices(i)} for i in range(len(o.legs))]
        # a change onto a line an earlier leg could already be taken on is pointless
        if any(mine[i] in sets[k] for i in range(1, len(mine)) for k in range(i)):
            continue
        # an option another one covers with its parallel lines
        if any(len(k.legs) == len(mine) and all(m in {l.line for l in k.choices(i)} for i, m in enumerate(mine)) for k in kept):
            continue
        kept.append(o)
    kept = kept or opts
    top = kept[:3]
    if prefer and not any(o.matches(prefer) for o in top):
        top += [o for o in kept if o.matches(prefer)][:1]
    return top


def slice_(store, v, i, j):
    """The part of a line between two of its stops, as flat lon, lat arrays."""
    st = store.stops(v.stops[i:j + 1])
    seq = [st[s] for s in v.stops[i:j + 1] if s in st]
    straight = [array("d", (c for s in seq for c in (s.lon, s.lat)))]
    if not v.shape:
        return straight
    parts = store.geometry(v)
    if len(parts) > 1:  # rail routes are drawn in pieces: join what touches
        from .osm import join
        rings, chains = join(parts, False)
        parts = chains + rings
    a, b = seq[0], seq[-1]

    def nearest(p, s, after=0):
        return min(range(after, len(p) // 2), key=lambda k: ((p[2 * k] - s.lon) * 0.76) ** 2 + (p[2 * k + 1] - s.lat) ** 2, default=0)

    best = None
    for p in parts:
        x, y = nearest(p, a), nearest(p, b)
        if y <= x and p[:2] == p[-2:]:  # a loop: go on past its start
            p = p + p[2:]
            y = nearest(p, b, x)
        d = geo.dist(a.lat, a.lon, p[2 * x + 1], p[2 * x]) + geo.dist(b.lat, b.lon, p[2 * y + 1], p[2 * y])
        if x != y and (best is None or d < best[0]):
            best = d, p[2 * x:2 * y + 2] if x < y else array("d", (c for k in range(x, y - 1, -1) for c in (p[2 * k], p[2 * k + 1])))
    if not best or best[0] > 800:
        return straight
    # a line that visits a street twice can give a far too long piece: the stops say how long it should be
    p = best[1]
    length = sum(geo.dist(p[k + 1], p[k], p[k + 3], p[k + 2]) for k in range(0, len(p) - 3, 2))
    return [p] if length < 2.2 * (v.dists[j] - v.dists[i]) + 1500 else straight
