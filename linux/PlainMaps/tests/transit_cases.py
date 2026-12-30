"""Writes networks, questions and this app's answers for the Android app's TransitPlanTest: both planners must agree.
transit_cases.py                       small random ones, kept in the repository (again after every change of transit.c)
transit_cases.py real FILE CITY...     downloaded cities, for TRANSIT_REAL=FILE
"""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
from plainmaps import codec, db, journeys as J  # noqa: E402
from plainmaps.native import lib  # noqa: E402

OUT = ROOT / "src/PlainMaps/citymap/src/test/resources/transit_cases.txt"


def line(*x):
    return " ".join(repr(v) if isinstance(v, float) else str(int(v)) if isinstance(v, bool) else str(v) for v in x)


def journeys(l):
    out = []
    for j in l:
        out += [j[k] for k in ("leave", "arrive", "walk", "end", "chance", "score")] + [len(j["legs"])]
        for x in j["legs"]:
            out += [x[k] for k in ("p", "i", "j", "at", "dep", "arr", "walk", "every", "wait", "kind", "sure")] + [len(x["also"])] + [v for a in x["also"] for v in a]
    return [len(l), *out]


def arrays(n):
    """What pt_net is given, as lines."""
    po, trips, bands = [0], [], []
    for i, (p, tr) in enumerate(zip(n.patterns, n.kept)):
        po.append(po[-1] + len(p.stops))
        trips += [v for t in tr for v in (i, *t)]
        bands += [v for b in p.bands for v in (i, *b)]
    lines = {}
    yield line(*n.lat)
    yield line(*n.lon)
    yield line(*n.hub)
    yield line(*po)
    yield line(*(s for p in n.patterns for s in p.stops))
    yield line(*(s for p in n.patterns for s in p.far))
    yield line(*(lines.setdefault(p.line, len(lines)) for p in n.patterns))
    yield line(*(p.mode for p in n.patterns))
    yield line(*trips)
    yield line(*bands)


def answer(n, a, b, t, day, r, arrive, tail, rides, modes, margin):
    q = lib.pt_plan(n.h, day, *a, *b, r, r, t, arrive, tail, rides, modes, margin)
    yield line(day, *map(float, (*a, *b, r)), t, arrive, tail, rides, modes, margin)
    if not q:
        yield "none"
        return
    x = J._text(lib.pt_journeys(q, 8))
    yield line(x["t0"], x["until"], x["first"], x["last"], *journeys(x["journeys"]))
    boards = []
    for j in x["journeys"][:3]:
        for k, l in enumerate(j["legs"]):
            boards += [n.patterns[l["p"]].stops[l["i"]], k, l["at"] - 900, l["dep"] + 5400, l["p"]]
            boards += journeys(J._text(lib.pt_board(q, *boards[-5:])))
    lib.pt_plan_free(q)
    yield line(*boards)


def keeping(make):
    """A network that still has its trips: the build leaves only their number."""
    build = J.Network._build

    def kept(self):
        self.kept = [list(p.trips) for p in self.patterns]
        build(self)
    J.Network._build = kept
    try:
        return make()
    finally:
        J.Network._build = build


def small():
    from test_transit import network, place
    rnd = random.Random(3)
    for _ in range(14):
        stops = [(rnd.randrange(0, 4000), rnd.randrange(0, 3000)) for _ in range(45)]
        patterns = []
        for l in range(rnd.randrange(8, 18)):
            st, far = rnd.sample(range(45), rnd.randrange(2, 10)), [0]
            for _ in st[1:]:
                far.append(far[-1] + rnd.randrange(100, 900))
            m = rnd.randrange(8)
            tr = [(rnd.choice((127, 31, 96, 4)), rnd.randrange(5 * 3600, 26 * 3600), rnd.randrange(300, 4000)) for _ in range(rnd.randrange(1, 25))] if rnd.random() < .7 else []
            bands = [] if tr else [(127, 6 * 3600, 23 * 3600, rnd.randrange(3, 30) * 60, rnd.randrange(300, 4000), rnd.choice((1, 2)))]
            patterns.append((f"L{l if rnd.random() < .8 else 0}", m, st, far, tr, bands))
        n = keeping(lambda: network(stops, patterns))
        yield n, [(place(*rnd.choice(stops)), place(*rnd.choice(stops)), rnd.randrange(5 * 3600, 24 * 3600), rnd.randrange(7), 500, arrive := rnd.random() < .4, arrive and rnd.choice((0, 4500)), rnd.randrange(1, 6),
                   rnd.choice((255, 255, 127)), rnd.choice((0, 60, 180))) for _ in range(6)]


def real(ids):
    stores = [s for s in db.open_all() if s.city.id in ids]
    n = keeping(lambda: J.Network(stores))
    rnd = random.Random(5)
    at = [i for i, x in enumerate(n.name) if n.hub[i]]
    spot = lambda: (lambda i: (n.lat[i] + rnd.uniform(-.004, .004), n.lon[i] + rnd.uniform(-.004, .004)))(rnd.choice(at if rnd.random() < .5 else range(len(n.name))))
    yield n, [(spot(), spot(), rnd.randrange(0, 86400), rnd.randrange(7), 600, arrive := rnd.random() < .3, arrive and rnd.choice((0, 4500)), 4, 255, 60) for _ in range(60)]
    if len(stores) == 1:
        source(stores[0])


def source(s):
    """The rows a city is made of, to compare how they become a network."""
    with open(sys.argv[2] + ".rows", "w", encoding="utf-8") as f:
        for r in s.q("SELECT id,name,lat,lon,mode FROM stop ORDER BY id"):
            print("S", *(repr(v) if isinstance(v, float) else v for v in r), sep="\t", file=f)
        for r in s.q("SELECT v.id,v.line,l.ref,l.name,l.mode,l.color,v.stops,v.dists FROM variant v JOIN line l ON l.id=v.line ORDER BY v.id"):
            print("V", *r[:6], *(" ".join(map(str, codec.numbers(b))) for b in r[6:]), sep="\t", file=f)
        for r in s.q("SELECT variant,days,start,dur FROM trip ORDER BY variant,start,days,dur"):
            print("T", *r, sep="\t", file=f)


if __name__ == "__main__":
    out = Path(sys.argv[2]) if sys.argv[1:2] == ["real"] else OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        for n, asked in real(sys.argv[3:]) if sys.argv[1:2] == ["real"] else small():
            for x in arrays(n):
                print(x, file=f)
            print(len(asked), file=f)
            for q in asked:
                for x in answer(n, *q):
                    print(x, file=f)
    print(out, out.stat().st_size // 1024, "KB")
