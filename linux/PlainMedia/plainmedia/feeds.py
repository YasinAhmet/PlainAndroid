"""Followed channels, the feed, custom feeds, filters, watched marks and positions: Feed.kt, CustomFeed.kt, Filters.kt, Resume.kt.

Pure logic plus small JSON files. Channels are read only while a feed is open (at most every 30 minutes) or when Refresh is pressed.
"""
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import re
import threading
import time
import urllib.error
import zipfile

from . import web
from .lang import tr
from .model import fold, sort_key
from .store import DATA, read, write

UC = re.compile(r"UC[A-Za-z0-9_-]{22}")


def ago(then, now=None):
    if not then:
        return ""
    s = max(0, int((now or time.time()) - then))
    if s < 60:
        return tr("just now", "az önce")
    for size, en, tr_ in ((365 * 86400, "year", "yıl"), (30 * 86400, "month", "ay"), (7 * 86400, "week", "hafta"), (86400, "day", "gün"), (3600, "hour", "saat"), (60, "min", "dk")):
        if s >= size:
            n = s // size
            return tr(f"{n} {en}{'s' if n > 1 and en != 'min' else ''} ago", f"{n} {tr_} önce")


_AGO = re.compile(r"(\d+)\s+(second|minute|min|hour|day|week|month|year)s?\s+ago", re.I)
_UNIT = {"second": 1, "minute": 60, "min": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2592000, "year": 31536000}


def ago_seconds(s):
    """"3 days ago" -> seconds, None if unreadable."""
    m = _AGO.search(s)
    return int(m[1][:7]) * _UNIT[m[2].lower()] if m else 0 if "just now" in s.lower() else None


_AGE_TR = {"second": "saniye", "minute": "dakika", "min": "dk", "hour": "saat", "day": "gün", "week": "hafta", "month": "ay", "year": "yıl"}


def local_info(s):
    """YouTube's English "1.2M views", "3 days ago", "12 videos" in the app's language."""
    s = _AGO.sub(lambda m: tr(m[0], f"{m[1]} {_AGE_TR[m[2].lower()]} önce"), s).replace("Streamed ", tr("Streamed ", "Yayınlandı: "))
    s = re.sub(r"([\d.,]+)([KMB]?) (views?|subscribers?|videos?|watching)$", lambda m: m[0] if tr("e", "") else
               f"{m[1]}{dict(K=' B', M=' Mn', B=' Mr').get(m[2], '')} " + dict(v="görüntüleme", s="abone", w="izliyor").get(m[3][0] if not m[3].startswith("video") else "", "video"), s)
    return s.replace("No views", tr("No views", "Görüntülenmemiş"))


# ---- follows ----

class Follows:
    """[{id, title, added}] sorted by title, kept only on this computer."""

    def __init__(self):
        self.path = DATA / "follows.json"
        self.all = [f for f in read(self.path, []) if isinstance(f, dict) and UC.fullmatch(f.get("id") or "")]

    def has(self, id_):
        return any(f["id"] == id_ for f in self.all)

    def add(self, new):
        """[new]: [(channel id, title)] -> how many weren't followed yet."""
        have, n = {f["id"] for f in self.all}, 0
        for id_, title in new:
            if UC.fullmatch(id_ or "") and id_ not in have:
                have.add(id_)
                self.all.append({"id": id_, "title": title or id_, "added": int(time.time())})
                n += 1
        self._save()
        return n

    def remove(self, ids):
        """-> the removed entries, for Undo."""
        gone = [f for f in self.all if f["id"] in ids]
        self.all = [f for f in self.all if f["id"] not in ids]
        self._save()
        return gone

    def restore(self, gone):
        have = {f["id"] for f in self.all}
        self.all += [f for f in gone if f["id"] not in have]
        self._save()

    def _save(self):
        self.all.sort(key=lambda f: sort_key(f["title"]))
        write(self.path, self.all)


def parse_takeout_csv(s):
    """[(channel id, title)] of a Google Takeout subscriptions.csv, whatever its language."""
    out = {}
    for r in csv.reader(io.StringIO(s.removeprefix("\ufeff"))):
        id_ = next((m[0] for c in r if (m := UC.search(c)) and (c.strip() == m[0] or "/channel/" + m[0] in c)), None)
        if id_:
            out.setdefault(id_, next((c.strip() for c in r if c.strip() and not UC.fullmatch(c.strip()) and "://" not in c), id_))
    return list(out.items())


def read_takeout(path):
    """The csv itself or the whole Takeout .zip: a file named *subscription* wins, else the csv with the most channels."""
    if not zipfile.is_zipfile(path):
        with open(path, "rb") as f:
            return parse_takeout_csv(f.read(4 << 20).decode("utf-8", "replace"))
    best, named = [], False
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            name = i.filename.rsplit("/", 1)[-1].lower()
            if not name.endswith(".csv") or i.file_size > 4 << 20:
                continue
            got, n = parse_takeout_csv(z.read(i).decode("utf-8", "replace")), "subscription" in name
            if n and not named or n == named and len(got) > len(best):
                best, named = got, n
    return best


# ---- the feed ----

class Feed:
    """The merged uploads of [channels], newest first, cached in a file so they show at once and offline."""
    MAX_AGE, MAX_ITEMS, MEMBERS_AGAIN = 30 * 60, 1500, 7 * 86400

    def __init__(self, name):
        self.path = DATA / name
        d = read(self.path, {})
        self.items = [i for i in map(web.Item.from_dict, d.get("items", [])) if i]
        self.fetched = d.get("fetched", {})       # channel id -> when its RSS was last read
        self.no_members = d.get("no_members", {})  # channel id -> when it was found to have no members-only uploads
        self.lock = threading.Lock()
        self.stop_ = False
        self.running = False

    def due(self, ids, force, now=None):
        now = now or time.time()
        return [c for c in ids if force or not 0 <= now - self.fetched.get(c, 0) < self.MAX_AGE]

    def put(self, id_, fresh, now, members=None):
        """Replace one channel's items. [members] None = not asked this time: the ones found earlier stay."""
        with self.lock:
            m = members if members is not None else [i for i in self.items if i.channel_id == id_ and i.members]
            ids = {i.id for i in m}
            by = {i.id: i for i in [x for x in self.items if x.channel_id != id_] + m + [i for i in fresh if i.id not in ids]}
            self.items = sorted(by.values(), key=lambda i: -i.published)[:self.MAX_ITEMS]
            self.fetched[id_] = now

    def only(self, ids):
        ids = set(ids)
        self.items = [i for i in self.items if i.channel_id in ids]
        self.fetched = {k: v for k, v in self.fetched.items() if k in ids}
        self.save()

    def empty_channels(self, follows):
        """Followed channels that were read but have nothing here: usually a look-alike channel."""
        if len(self.items) >= self.MAX_ITEMS:
            return []
        have = {i.channel_id for i in self.items}
        return [f for f in follows if self.fetched.get(f["id"]) and f["id"] not in have]

    @property
    def updated(self):
        return max(self.fetched.values(), default=0)

    def save(self):
        with self.lock:
            write(self.path, {"items": [i.to_dict() for i in self.items], "fetched": self.fetched, "no_members": self.no_members})

    def _one(self, id_, now):
        if self.stop_:
            return None
        try:
            fresh = web.rss(id_)
        except Exception:
            self.fetched[id_] = now  # "tried now": deleted channels don't get hammered
            return False
        members = None
        if now - self.no_members.get(id_, 0) > self.MEMBERS_AGAIN:
            try:
                members = web.rss(id_, True)
                self.no_members.pop(id_, None)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    self.no_members[id_] = now
            except Exception:
                pass
        self.put(id_, fresh, now, members)
        return True

    def refresh(self, ids, force=True, progress=lambda done, total: None):
        """Worker thread. Reads the channels' RSS, 4 at a time -> how many failed."""
        self.stop_, self.running = False, True
        try:
            todo, now, failed, n = self.due(ids, force), int(time.time()), 0, 0
            with ThreadPoolExecutor(4, "rss") as x:
                for ok in x.map(lambda c: self._one(c, now), todo):
                    n += 1
                    failed += ok is False
                    progress(n, len(todo))
            self.save()
            return failed
        finally:
            self.running = False


# ---- filters ----

def is_music(i):
    return (i.title if i.kind == "channel" else i.channel).strip().endswith(" - Topic")


DATES = [(0, "Any time", "Her zaman"), (2, "Today", "Bugün"), (3, "This week", "Bu hafta"), (4, "This month", "Bu ay"), (5, "This year", "Bu yıl")]
LENGTHS = [(0, "Any length", "Her süre"), (1, "Under 4 min", "4 dk'dan kısa"), (3, "4–20 min", "4–20 dk"), (2, "Over 20 min", "20 dk'dan uzun")]
SORTS = [("", "Relevance", "Alaka düzeyi"), ("new", "Upload date", "Yükleme tarihi"), ("views", "View count", "İzlenme sayısı")]
TYPES = {"video": 1, "channel": 2, "playlist": 3}
SEARCH = {"date": 0, "dur": 0, "sort": "", "no_shorts": False, "no_live": False, "members": False, "music": False, "no_saved": False}
AGES = [(0, "Any age", "Tüm zamanlar"), (86400, "24 hours", "24 saat"), (7 * 86400, "Week", "Hafta"), (30 * 86400, "Month", "Ay")]
FEED = {"members": False, "no_shorts": False, "no_saved": False, "music": False, "channels": [], "age": 0, "by_channel": False, "unwatched": False}


def search_sp(type_, f):
    """Date and length only exist for videos; "Upload date" is ignored by YouTube now, so it is sorted here instead."""
    v = type_ == "video"
    return web.search_params(3 if f["sort"] == "views" else 0, f["date"] if v else 0, TYPES[type_], f["dur"] if v else 0)


def keep(i, f, saved):
    if f["members"] and not i.members or f["music"] and not is_music(i):
        return False
    return not i.is_video or not (f["no_shorts"] and i.kind == "short" or f.get("no_live") and i.live or f["no_saved"] and saved(i.id))


def filter_search(items, f, saved):
    out = [i for i in items if keep(i, f, saved)]
    if f["sort"] == "new":
        out.sort(key=lambda i: s if (s := ago_seconds(i.age)) is not None else 1 << 60)
    return out


def filter_feed(items, f, saved, watched, now=None):
    now = now or time.time()
    out = [i for i in items if keep(i, f, saved) and (not f["channels"] or i.channel_id in f["channels"])
           and (not f["age"] or i.published and now - i.published <= f["age"]) and not (f["unwatched"] and watched(i.id))]
    return sorted(out, key=lambda i: (fold(i.channel), -i.published)) if f["by_channel"] else out


# ---- custom feeds ----

class CustomFeeds:
    """[{id, name, channels: [{id, title}], unwatched}]: the user's own groups of channels, followed or not."""
    STRIP, MAX, MAX_CHANNELS, MAX_NAME = 30, 200, 500, 80

    def __init__(self):
        self.path = DATA / "custom_feeds.json"
        self.all = self.clean(read(self.path, {}))
        self.feed = Feed("custom_feeds_cache.json")

    @classmethod
    def clean(cls, d):
        out, ids = [], set()
        for o in d.get("feeds") or []:
            if not isinstance(o, dict) or len(out) >= cls.MAX:
                continue
            id_ = o.get("id") if isinstance(o.get("id"), int) and o["id"] > 0 and o["id"] not in ids else max(ids, default=0) + 1
            ids.add(id_)
            chans = {c["id"]: {"id": c["id"], "title": c.get("title") or c["id"]} for c in o.get("channels") or [] if isinstance(c, dict) and UC.fullmatch(c.get("id") or "")}
            out.append({"id": id_, "name": cls.name(o.get("name")) or f"Feed {len(out) + 1}", "channels": list(chans.values())[:cls.MAX_CHANNELS], "unwatched": bool(o.get("unwatched"))})
        return out

    @classmethod
    def name(cls, s):
        return re.sub(r"\s+", " ", s or "").strip()[:cls.MAX_NAME].strip()

    def save(self):
        write(self.path, {"version": 1, "feeds": self.all})

    def get(self, id_):
        return next((f for f in self.all if f["id"] == id_), None)

    def add(self, name):
        id_ = max([int(time.time() * 1000)] + [f["id"] + 1 for f in self.all])
        self.all.append({"id": id_, "name": self.name(name) or f"Feed {len(self.all) + 1}", "channels": [], "unwatched": False})
        self.save()
        return self.all[-1]

    def add_channels(self, f, new):
        have = {c["id"] for c in f["channels"]}
        fresh = [{"id": i, "title": t} for i, t in dict(new).items() if i not in have][:self.MAX_CHANNELS - len(have)]
        f["channels"] += fresh
        self.save()
        return len(fresh)

    def move(self, id_, delta):
        i = next((i for i, f in enumerate(self.all) if f["id"] == id_), None)
        if i is not None:
            self.all.insert(min(max(i + delta, 0), len(self.all) - 1), self.all.pop(i))
            self.save()

    def channel_ids(self):
        return list(dict.fromkeys(c["id"] for f in self.all for c in f["channels"]))

    def strip(self, f, pool, watched, limit=STRIP):
        """Its channels' videos from [pool], newest first. Watched ones go before the limit, so the strip still fills up."""
        ids = {c["id"] for c in f["channels"]}
        by = {i.id: i for i in pool if i.is_video and i.channel_id in ids and not (f["unwatched"] and watched(i.id))}
        return sorted(by.values(), key=lambda i: (not i.published, -i.published))[:limit]


# ---- watched marks and positions ----

class Resume:
    """Where long songs and videos were left, and which videos were opened. Positions: {key: [position, duration, at]} in seconds."""
    MAX, MAX_SEEN, LONG = 800, 5000, 600

    def __init__(self):
        self.path = DATA / "resume.json"
        d = read(self.path, {})
        self.at, self.seen = d.get("at", {}), dict.fromkeys(d.get("seen", []))

    @staticmethod
    def worth(pos, dur):
        return pos >= 5 and (dur <= 0 or dur - pos >= 15)

    def get(self, key, long_only=False):
        e = self.at.get(key)
        return e[0] if e and self.worth(e[0], e[1]) and not (long_only and 0 < e[1] < self.LONG) else 0

    def put(self, key, pos, dur):
        self.at.pop(key, None)
        if self.worth(pos, dur):
            self.at[key] = [round(pos, 1), int(dur), int(time.time())]
            while len(self.at) > self.MAX:
                del self.at[next(iter(self.at))]
        self._save()

    def clear(self, key):
        if self.at.pop(key, None):
            self._save()

    def mark(self, id_, on=True):
        self.seen.pop(id_, None)
        if on:
            self.seen[id_] = None
            while len(self.seen) > self.MAX_SEEN:
                del self.seen[next(iter(self.seen))]
        else:
            self.at.pop(id_, None)
        self._save()

    def moved(self, paths):
        for a, b in paths.items():
            if a in self.at:
                self.at[b] = self.at.pop(a)
            if a in self.seen:
                self.seen.pop(a)
                self.seen[b] = None
        self._save()

    def watched(self, id_):
        return id_ in self.seen or self.get(id_) > 0

    def _save(self):
        write(self.path, {"at": self.at, "seen": list(self.seen)})
