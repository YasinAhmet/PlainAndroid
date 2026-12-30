"""What lives where, when it may be caught and with what, and how likely it is found (shared/maps/fishing.json); no window needed."""
from functools import lru_cache
import json
from math import floor
import re
import time

from . import geo
from .lang import tr
from .store import shared
from .text import norm

MONTHS = (("January", "Ocak"), ("February", "Şubat"), ("March", "Mart"), ("April", "Nisan"), ("May", "Mayıs"), ("June", "Haziran"), ("July", "Temmuz"),
          ("August", "Ağustos"), ("September", "Eylül"), ("October", "Ekim"), ("November", "Kasım"), ("December", "Aralık"))


def both(pair):
    """An (English, Turkish) pair in the chosen language."""
    return tr(*pair) if pair else ""


LINK = re.compile(r"\[\[(\w+)\|(.*?)\]\]")  # a link in a text: [[id of a fish or an article|words]]


def plain(text):
    return LINK.sub(r"\2", text)


def soft(word):
    """A typed word with its last letter as Turkish softens it before an ending: "kurt" finds "kurdu"."""
    return word[:-1] + {"k": "g", "t": "d", "p": "b"}.get(word[-1], word[-1]) if len(word) > 2 else word


def links(text):
    return [m[1] for m in LINK.finditer(text)]


class Fish:
    def __init__(self, id, d):
        self.id, self.names, self.latin, self.sea = id, (d["en"], d["tr"]), d["la"], d["sea"]
        self.size, self.most, self.closed, self.best, self.deep = d["size"], d["most"], d["closed"], d["best"], d["deep"]
        self.bait, self.gear, self.how = d["bait"], d["gear"], d["how"]
        self.life, self.why, self.tips = d.get("life"), d.get("why"), d.get("tips")
        self.hook = d.get("hook")
        # how good each month is, "0" (hardly found) … "9" (its best time), and where that differs: {a sea's or lake's id: months}
        self.months, self.months_at, self.bottom, self.swing = d.get("months", "5" * 12), d.get("months_at", {}), d.get("bottom", False), d.get("swing", 0)
        # when it feeds: "d"awn and dusk, "n"ight, "g" daytime, "a"ny time; and "~" if it likes a moving sea, "-" a calm one
        self.time, self.waves = (d.get("when", "a") + " ")[:2]

    @property
    def name(self):
        return tr(*self.names)

    @property
    def both(self):
        """Both names side by side, the app's language first."""
        return " · ".join(dict.fromkeys((self.name, tr(*self.names[::-1]))))

    @property
    def forbidden(self):
        return self.closed == "X"

    def season(self, lat=None, lon=None):
        """((day, month), (day, month)) of the closed season, or None. The carps' depends on where: earlier in the warm south-west."""
        c = self.closed
        if c == "cyp":
            c = "15.3-15.6" if lat is None else carps(lat, lon)
        if not c or c == "X":
            return None
        return tuple(tuple(map(int, e.split("."))) for e in c.split("-"))

    def closed_now(self, lat=None, lon=None, day=None):
        """[day]: (day, month), today by default."""
        if self.forbidden:
            return True
        s = self.season(lat, lon)
        if not s:
            return False
        t = time.localtime()
        now = (day or (t.tm_mday, t.tm_mon))[::-1]
        a, b = s[0][::-1], s[1][::-1]
        return a <= now <= b if a <= b else now >= a or now <= b

    @property
    def range(self):
        """(shallowest, deepest) metres it is found at, or None."""
        l = self.deep.split("-")
        return (float(l[0]), float(l[1])) if len(l) == 2 else None

    def chance(self, day=None, around=()):
        """How likely it is to be found on a (day, month), 0 … 100 of its own best time, in the first of these waters with numbers of its own."""
        m = next((self.months_at[i] for i in around if i in self.months_at), self.months)
        t = time.localtime()
        d, month = day or (t.tm_mday, t.tm_mon)
        x = month - 1 + (d - 15.5) / 30.5 + 12  # the numbers are for the middle of each month
        i = floor(x)
        t = x - i
        return min(100, max(0, int((int(m[i % 12]) * (1 - t) + int(m[(i + 1) % 12]) * t) * 100 / 9)))

    def fits(self, depth):
        """1 where the water is as deep as the fish likes it, towards 0 where it is much too shallow or (near the bottom) too deep."""
        if not depth or not self.range:
            return 1
        lo, hi = self.range
        return max(.15, depth / lo) if depth < lo else (hi / depth) ** 2 if self.bottom and depth > hi else 1

    def now(self, around=(), depth=None, day=None):
        """How likely it is now and here, 0 … 100 in steps of five; the depth counts if it is known."""
        return floor(self.chance(day, around) * self.fits(depth) / 5 + .5) * 5

    def in_season(self, month=None):
        """Whether this is one of its best months."""
        if not self.best:
            return False
        a, b = map(int, self.best.split("-"))
        m = month or time.localtime().tm_mon
        return a <= m <= b if a <= b else m >= a or m <= b

    # ---- as text
    def season_text(self, lat=None, lon=None):
        if self.forbidden:
            return tr("Forbidden all year", "Tüm yıl yasak")
        s = self.season(lat, lon)
        return " – ".join(f"{d} {tr(*MONTHS[m - 1])}" for d, m in s) if s else tr("None", "Yok")

    def best_text(self):
        if not self.best:
            return ""
        a, b = map(int, self.best.split("-"))
        return tr("All year", "Tüm yıl") if (a, b) == (1, 12) else f"{tr(*MONTHS[a - 1])} – {tr(*MONTHS[b - 1])}"

    def most_text(self):
        return tr(f"{self.most} a day", f"günde {self.most}") if not self.most.isdigit() else tr(f"{self.most} fish a day", f"günde {self.most} adet") if self.most else ""


def color(chance):
    """Green, yellow, orange, grey."""
    return 0x69F0AE if chance >= 70 else 0xDCE775 if chance >= 45 else 0xFFB74D if chance >= 20 else 0x8A939D


def word(chance):
    return tr("very good", "çok iyi") if chance >= 70 else tr("good", "iyi") if chance >= 45 else tr("poor", "zayıf") if chance >= 20 else tr("hardly any", "yok gibi")


def percent(n):
    return tr(f"{n}%", f"%{n}")


class Article:
    """A page of the guide on a bait, lure, rig or skill. [pic]: it has a drawing (fish/b_<id>.webp); [fish]: caught with it; [see]: articles it speaks of."""

    def __init__(self, id, d):
        self.id, self.kind, self.names, self.about, self.steps, self.keep = id, d["kind"], (d["en"], d["tr"]), d["about"], d["steps"], d["keep"]
        self.pic, self.fish, self.see = d.get("pic", False), d["fish"], d["see"]

    @property
    def name(self):
        return tr(*self.names)

    @property
    def both(self):
        return " · ".join(dict.fromkeys((self.name, tr(*self.names[::-1]))))


def carps(lat, lon):
    """The carps' closed season by province, roughly (communiqué 6/2, table 6, as changed in 2026)."""
    if lon > 40.9 and lat > 37.9:  # Van, Kars, Ardahan …
        return "15.5-15.8"
    if lon > 37.2 and lat > 37.25 or lon > 34.9 and lat > 38.6:  # Elazığ, Sivas, Samsun …
        return "15.4-15.7"
    if lat < 37.25 or lat < 39.3 and lon < 29.3 or lat < 38 and 34.7 <= lon <= 36.5 or 37.75 <= lat <= 38.4 and lon < 29.97:  # the south and west
        return "1.3-31.5"
    return "15.3-15.6"


class Water:
    def __init__(self, d):
        self.id, self.kind, self.names, self.about, self.rules, self.lat, self.lon = d["id"], d["kind"], (d["en"], d["tr"]), d["about"], d["rules"], d["lat"], d["lon"]
        self.ids, self.box, r, self.deep = d["fish"], d.get("box"), d.get("ring"), d.get("deep", "")
        self.ring = [(r[i], r[i + 1]) for i in range(0, len(r) - 1, 2)] if r else []
        self.bounds = geo.bbox((la, lo) for lo, la in self.ring)

    @property
    def name(self):
        return tr(*self.names)

    @property
    def deepest(self):
        """In words: "deepest ~50 m", or what else is known about it."""
        if "/" in self.deep:
            return tr(*self.deep.split("/")[::-1])
        return tr(f"deepest {self.deep}", f"en derin {self.deep}") if self.deep else ""

    @property
    def sort(self):
        return {"sea": tr("Sea", "Deniz"), "lake": tr("Lake", "Göl")}.get(self.kind) or tr("Fishing spot", "Balık merası")

    def holds(self, lat, lon):
        """A lake: whether this is on its water."""
        if not self.ring or not geo.inside(self.bounds, lat, lon):
            return False
        on, (x0, y0) = False, self.ring[-1]
        for x1, y1 in self.ring:
            if (y0 > lat) != (y1 > lat) and lon < (x1 - x0) * (lat - y0) / (y1 - y0) + x0:
                on = not on
            x0, y0 = x1, y1
        return on


class Guide:
    def __init__(self, path=None):
        with open(path or shared("fishing.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.fish = {k: Fish(k, v) for k, v in d["fish"].items()}
        self.wiki = {k: Article(k, v) for k, v in d.get("wiki", {}).items()}
        self.waters = [Water(w) for w in d["waters"]]
        self.by_id = {w.id: w for w in self.waters}

    def lake(self, lat, lon):
        return next((w for w in self.waters if w.kind == "lake" and w.holds(lat, lon)), None)

    def sea(self, lat, lon):
        """The sea a place on the water belongs to: the smallest box around it."""
        return min((w for w in self.waters if w.kind == "sea" and geo.inside(w.box, lat, lon)), key=lambda w: (w.box[2] - w.box[0]) * (w.box[3] - w.box[1]), default=None)

    def around(self, lat, lon):
        """The ids of the waters around a point: the lake, or the seas from the smallest."""
        if w := self.lake(lat, lon):
            return [w.id]
        return [w.id for w in sorted((w for w in self.waters if w.kind == "sea" and geo.inside(w.box, lat, lon)), key=lambda w: (w.box[2] - w.box[0]) * (w.box[3] - w.box[1]))]

    def counts(self, w, lat=None, lon=None):
        """The waters whose numbers count on a water's page: its own, then the seas around the clicked point."""
        if w.kind == "lake":
            return [w.id]
        lat, lon = (w.lat, w.lon) if lat is None else (lat, lon)
        return ([w.id] if w.kind == "sea" else []) + [i for i in self.around(lat, lon) if i != w.id and self.by_id[i].kind == "sea"]

    def listed(self, w, lat=None, lon=None, depth=None):
        """[(fish, how likely it is now)] of a water: what is found now first, what is closed now last."""
        lat, lon = (w.lat, w.lon) if lat is None else (lat, lon)
        near = self.counts(w, lat, lon)
        return sorted(((f, f.now(near, depth)) for f in (self.fish[i] for i in w.ids if i in self.fish)), key=lambda x: (x[0].closed_now(lat, lon), -x[1]))

    def ranked(self, ids, lat, lon):
        """[(fish, how likely)] for a place on the map, in the same order."""
        near = self.around(lat, lon)
        return sorted(((f, f.now(near)) for f in (self.fish[i] for i in ids)), key=lambda x: (x[0].closed_now(lat, lon), -x[1]))

    def where(self, fish, lat, lon):
        """The waters with this fish: seas, then the nearest."""
        return sorted((w for w in self.waters if fish.id in w.ids), key=lambda w: (w.kind != "sea", geo.dist(lat, lon, w.lat, w.lon)))

    def search(self, text):
        """(articles, fish) of the guide: names in which each word typed begins one, then articles that only speak of it."""
        words = norm(text).split()

        def hit(*names):
            n = " " + norm(" ".join(names))
            return bool(words) and all(f" {w}" in n or f" {soft(w)}" in n for w in words)
        named = [x for x in self.wiki.values() if hit(*x.names)]
        return named + [x for x in self.wiki.values() if x not in named and hit(plain(both(x.about) + " " + both(x.steps)))], [f for f in self.fish.values() if hit(*f.names, f.latin)]

    def find(self, text):
        """(waters, fish) with a name in which each word typed begins one."""
        words = norm(text).split()

        def hit(*names):
            n = " " + norm(" ".join(names))
            return bool(words) and all(f" {w}" in n for w in words)
        return [w for w in self.waters if hit(*w.names)], [f for f in self.fish.values() if hit(*f.names, f.latin)]


class Look:
    """[usual], [most]: length in cm. [note]: what it is mixed up with."""

    def __init__(self, d):
        self.usual, self.most, self._note = d["usual"], d["most"], d["note"]

    @property
    def note(self):
        return tr(*self._note)


@lru_cache(1)
def _looks():
    try:
        return {i: Look(d) for i, d in json.loads(shared("fish/looks.json").read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, KeyError):
        return {}


def look(id):
    return _looks().get(id)


@lru_cache(1)
def _marks():
    """{picture: [(x, y, English, Turkish)]}, parts of its width and height: what to look at in a fish, and in an article's drawing (b_<id>)."""
    out = {}
    try:
        for i, d in json.loads(shared("fish/looks.json").read_text(encoding="utf-8")).items():
            out[i] = d["marks"]
        for i, m in json.loads(shared("fish/baits.json").read_text(encoding="utf-8")).items():
            out["b_" + i] = m
    except (OSError, ValueError, KeyError):
        pass
    return out


def marks(picture):
    return [(x, y, tr(en, tu)) for x, y, en, tu in _marks().get(picture, ())]


@lru_cache(1)
def guide():
    """The guide, or None where the file is missing."""
    try:
        return Guide()
    except (OSError, ValueError, KeyError):
        return None
