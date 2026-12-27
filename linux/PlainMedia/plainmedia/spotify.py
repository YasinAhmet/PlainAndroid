"""Public Spotify profiles, playlists and artists converted to YouTube Music songs, and kept in sync.

A port of SpotifyModel.kt (SpotifyPublic, SpMatcher), Spotify.kt (SpotifySync) and SpotifyArtist.kt. No account and no token: only
public pages are read, a playlist's embed page over plain HTTP and the rest by helper.py. Nothing of Spotify's audio is used.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse

from . import helper, remix, spotify_js, yt
from .lang import tr
from .model import Track, fold, parse_duration
from .store import DATA, read as read_json, write

EMBED_MAX = 100
_LINK = re.compile(r"(?:open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?(?:embed/)?|spotify:)(playlist|album|artist|user)[/:]([^/?#&\s]+)")


@dataclass
class SpTrack:
    title: str
    artists: list
    ms: int
    id: str = ""
    album: str = ""

    @property
    def query(self):
        return " ".join(self.artists[:2] + [core(self.title)])


def target(s, bare=False):
    """A Spotify link / uri -> (kind, id): "playlist", "album", "artist" or "user" (a profile), or None.
    [bare]: a lone word is a username."""
    s = (s or "").strip()
    m = _LINK.search(s)
    if m:
        id_ = urllib.parse.unquote(m[2])
        return (m[1], id_) if m[1] == "user" or re.fullmatch(r"[A-Za-z0-9]+", id_) else None
    return ("user", s) if bare and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", s) else None


def parse_embed(page):
    """-> (name, [SpTrack]), or None when it isn't a list page."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    try:
        e = json.loads(m[1])["props"]["pageProps"]["state"]["data"]["entity"]
        rows = e["trackList"]
    except (TypeError, KeyError, ValueError):
        return None
    # artists are joined with a comma + no-break space; "Tyler, The Creator" keeps a plain space
    ts = [SpTrack(t.get("title", ""), [a.strip() for a in t.get("subtitle", "").split(",\u00a0") if a.strip()], int(t.get("duration") or 0),
                  (t.get("uri") or "").removeprefix("spotify:track:"))
          for t in rows if t.get("entityType", "track") == "track"]
    return html.unescape(e.get("name") or e.get("title") or "Spotify"), ts


def parse_page(s):
    """The full playlist page (PLAYLIST_JS) -> (name, [SpTrack])."""
    o = json.loads(s)
    ts = {t["id"]: SpTrack(t.get("t", ""), [a for a in t.get("a") or [] if a.strip()], parse_duration(t.get("d")) * 1000, t["id"], t.get("al") or "")
          for t in o.get("tracks") or [] if t.get("id")}
    return o.get("name") or "", list(ts.values())


def read(kind, id_):
    """The embed page: at most 100 songs, and no album names."""
    try:
        got = parse_embed(yt.get(f"https://open.spotify.com/embed/{kind}/{urllib.parse.quote(id_)}", remix.UA).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError(tr("Spotify says it doesn't exist (or it's private)", "Spotify böyle bir şey olmadığını söylüyor (ya da gizli)")) from e
        raise RuntimeError(tr(f"Couldn't read Spotify: {e}", f"Spotify okunamadı: {e}")) from e
    except OSError as e:
        raise RuntimeError(tr(f"Couldn't read Spotify: {e}", f"Spotify okunamadı: {e}")) from e
    if not got:
        raise RuntimeError(tr("Couldn't read this list. Is it public?", "Bu liste okunamadı. Herkese açık mı?"))
    return got


def _page(path, script, stop, timeout=120, height=900):
    return helper.run({"do": "read", "url": "https://open.spotify.com/" + path, "script": script, "timeout": timeout, "height": height}, timeout + 20, stop)


def read_whole(kind, id_, stop=None):
    """Lists of 100 songs and more are read from their full page, which takes a while."""
    name, ts = read(kind, id_)
    if kind == "playlist" and len(ts) >= EMBED_MAX:
        try:
            n, full = parse_page(_page(f"playlist/{id_}", spotify_js.PLAYLIST_JS, stop, 300))
            if len(full) > len(ts):
                return name or n, full
        except (RuntimeError, ValueError):
            pass
    return name, ts


# ---- profiles and artists ----

@dataclass
class Found:
    """What Find found: a profile's public playlists, or the one list of a pasted link ([profile] empty)."""
    profile: str
    name: str
    lists: list  # [(kind, id, name)]


def parse_profile(s):
    """-> (found, name, there is a "Show all" page, [(kind, id, name)])."""
    o = json.loads(s)
    lists = {x["id"]: ("playlist", x["id"], x.get("name") or x["id"]) for x in o.get("lists") or [] if x.get("id")}
    return bool(o.get("found")), o.get("name") or "", bool(o.get("showAll")), list(lists.values())


@dataclass
class Release:
    id: str
    name: str
    kind: str  # "album" / "ep" / "single" / "compilation"
    year: int


KINDS = ("album", "ep", "single", "compilation")


def release_kind(s):
    s = s.strip().lower()
    return "ep" if s == "ep" else "album" if s.startswith(("album", "albüm")) else "compilation" if s.startswith(("compilation", "derleme")) else "single"


def parse_releases(s):
    """-> (artist, [Release]): albums, EPs, singles, compilations; the oldest first, so a song found twice goes to its first release."""
    o = json.loads(s)
    rs = {r["id"]: Release(r["id"], r["t"].strip(), release_kind(r.get("k") or ""), int(r.get("y") or 0)) for r in o.get("releases") or [] if r.get("id") and (r.get("t") or "").strip()}
    return o.get("name") or "", sorted(rs.values(), key=lambda r: (KINDS.index(r.kind), r.year or 9999, r.name.lower()))


# ---- matching ----

VARIANTS = ("slowed", "sped up", "speed up", "reverb", "nightcore", "8d", "karaoke", "instrumental", "cover", "remix", "live",
            "acoustic", "tribute", "lofi", "lo-fi", "bass boosted", "1 hour", "extended", "mashup")
_CORE = [
    (r"[(\[](feat\.?|ft\.?|featuring|with) [^)\]]*[)\]]", " "),
    (r"\s+(feat\.?|ft\.?|featuring)\s.*$", " "),
    (r"[(\[][^)\]]*(remaster|version|edit|mono|stereo|from |soundtrack|deluxe)[^)\]]*[)\]]", " "),
    (r"\s+-\s+[^-]*(remaster|version|edit|mono|stereo|from |soundtrack)[^-]*$", " "),
    (r"\s+", " "),
]


def core(title):
    """The title without "feat." parts and remaster / edit / version notes."""
    for p, r in _CORE:
        title = re.sub(p, r, title, flags=re.I)
    return title.strip()


def _words(s):
    return {w for w in (fold(x) for x in re.split(r"[\W_]+", s)) if w}


def title_sim(a, b):
    a, b = _words(core(a)), _words(core(b))
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def artist_match(artists, t):
    ys = [fold(x) for x in t.artist.split(", ")] + [fold(t.title)]
    return any(f and any(f in y or (y and y in f) for y in ys) for f in map(fold, artists))


def _dur_score(ms, sec):
    if ms <= 0 or sec <= 0:
        return 0.5
    d = abs(ms / 1000 - sec)
    return 1.0 if d <= 3 else 0.7 if d <= 7 else 0.3 if d <= 15 else 0.0


def score(s, t):
    a, b = s.title.lower(), t.title.lower()
    variant = 0.4 if any(v in b and v not in a for v in VARIANTS) else 0.0
    return 0.5 * title_sim(s.title, t.title) + 0.3 * artist_match(s.artists, t) + 0.2 * _dur_score(s.ms, t.dur) - variant


def pick(s, candidates):
    """The best acceptable song, or None. The artist must match, and the length within 20 s."""
    ok = [(score(s, t), t) for t in candidates if artist_match(s.artists, t)]
    ok = [(v, t) for v, t in ok if v >= 0.62 and (s.ms <= 0 or t.dur <= 0 or abs(s.ms // 1000 - t.dur) <= 20)]
    return max(ok, key=lambda x: x[0])[1] if ok else None


def match(s, rejected=()):
    """The YouTube Music song of a Spotify track: songs first, then videos. [rejected] videos never come back."""
    for kind in ("songs", "videos"):
        t = pick(s, [x for x in remix.search(s.query, kind) if isinstance(x, Track) and x.key not in rejected])
        if t:
            return t
    return None


# ---- sync ----

class Sync:
    """The converted profile: which playlists, their songs and the match of every song, in spotify.json.

    Works on one thread at a time, only after a click; [post](fn, *args) runs something on the main thread. Each playlist is mirrored into
    the user's own playlists (source "spotify:playlist:<id>") while its songs are being found."""

    def __init__(self, playlists, post, download):
        self.path = DATA / "spotify.json"
        d = read_json(self.path, {})
        self.d = {"profile": "", "user": "", "synced": 0, "playlists": [], "tracks": {}, "matches": {}, **d}
        self.playlists, self.post, self.download = playlists, post, download
        self.lock = threading.Lock()
        self.stop_ = threading.Event()
        self.running, self.progress, self.error, self.note = False, "", "", ""
        self.listeners = []

    def _tell(self):
        for f in list(self.listeners):
            f()

    def _say(self, text):
        self.progress = text
        self.post(self._tell)

    def _save(self):
        with self.lock:
            write(self.path, self.d)

    def stop(self):
        self.stop_.set()

    def _check(self):
        if self.stop_.is_set():
            raise helper.Cancelled

    def _run(self, work, done=None):
        if self.running:
            return
        self.running, self.error, self.note = True, "", ""
        self.stop_.clear()

        def go():
            r = None
            try:
                r = work()
            except helper.Cancelled:
                pass
            except Exception as e:
                self.error = str(e) or type(e).__name__
            finally:
                self._save()
                self.running = False
                self._say("")
            if r is not None and done:
                self.post(done, r)
        threading.Thread(target=go, daemon=True, name="spotify").start()

    # -- reading the data --

    def get(self, id_):
        return next((p for p in self.d["playlists"] if p["id"] == id_), None)

    def track(self, id_):
        t = self.d["tracks"].get(id_)
        return SpTrack(t["t"], t.get("a", []), t.get("d", 0), id_, t.get("al", "")) if t else None

    def songs(self, p):
        """The found songs under Spotify's own title, artists and album."""
        out = []
        for id_ in p["tracks"]:
            m, s = self.d["matches"].get(id_, {}).get("m"), self.track(id_)
            t = Track.from_dict(m) if m else None
            if t and s:
                t.title, t.artist, t.album = s.title, ", ".join(s.artists), s.album or t.album
                out.append(t)
        return list({t.key: t for t in out}.values())

    def missing(self, p):
        return [self.track(i) for i in p["tracks"] if i in self.d["matches"] and not self.d["matches"][i].get("m")]

    def pending(self, p):
        return sum(i not in self.d["matches"] for i in p["tracks"])

    def track_of(self, p, vid):
        """The Spotify track behind a found song."""
        return next((i for i in p["tracks"] if (self.d["matches"].get(i, {}).get("m") or {}).get("key") == vid), None)

    # -- what the user does --

    def find(self, text, done):
        t = target(text, bare=True)

        def work():
            if not t or t[0] == "artist":
                raise RuntimeError(tr("Paste a profile link (Profile → ⋯ → Share → Copy link), a username or a playlist link",
                                      "Bir profil bağlantısı (Profil → ⋯ → Paylaş → Bağlantıyı kopyala), kullanıcı adı ya da liste bağlantısı yaz"))
            kind, id_ = t
            if kind != "user":
                self._say(tr("Reading the playlist…", "Liste okunuyor…"))
                return Found("", "", [(kind, id_, read(kind, id_)[0])])
            self._say(tr(f"Opening the profile {id_}…", f"{id_} profili açılıyor…"))
            path = "user/" + urllib.parse.quote(id_, safe="")
            ok, name, more, lists = parse_profile(_page(path, spotify_js.PROFILE_JS, self.stop_))
            if not ok:
                raise RuntimeError(tr(f"No Spotify profile “{id_}”. Use the profile link: the name shown on a profile isn't always its username.",
                                      f"“{id_}” adında Spotify profili yok. Profil bağlantısını kullan: profilde görünen ad her zaman kullanıcı adı değildir."))
            if more:
                self._say(tr(f"Reading all public playlists of {name}…", f"{name} profilinin tüm herkese açık listeleri okunuyor…"))
                ok, _, _, all_ = parse_profile(_page(path + "/playlists", spotify_js.PROFILE_JS, self.stop_))
                if ok and len(all_) >= len(lists):
                    lists = all_
            return Found(id_, name or id_, lists)
        self._run(work, done)

    def choose(self, found, picked):
        """The user's pick. A profile's pick replaces the list; a pasted link adds that one. Songs known already stay."""
        have = {p["id"]: p for p in self.d["playlists"]}
        fresh = [{**have.get(i, {"id": i, "kind": k, "tracks": [], "read": False}), "name": n} for k, i, n in picked]
        if found.profile:
            self.d.update(profile=found.profile, user=found.name, playlists=fresh)
        else:
            self.d["playlists"] += [p for p in fresh if p["id"] not in have]
        self._save()
        self._tell()

    def remove(self, id_):
        self.d["playlists"] = [p for p in self.d["playlists"] if p["id"] != id_]
        self._save()
        self._tell()

    def forget(self):
        self.stop()
        self.d.update(profile="", user="", synced=0, playlists=[], tracks={}, matches={})
        self.error = self.note = ""
        self._save()
        self._tell()

    def start(self, only=None, read_=True, retry=False):
        """Read the playlists again and find the new songs. [only]: the id of one list. [retry]: look for the not-found ones again."""
        def work():
            if retry:
                self.d["matches"] = {k: m for k, m in self.d["matches"].items() if m.get("m") or m.get("x")}
            ps = [p for p in self.d["playlists"] if only in (None, p["id"])]
            failed = self._read(ps) if read_ else []
            lost = self._match(ps)
            n = sum(self.download(self.songs(p), p["name"]) for p in ps)
            notes = [tr(f"{n} new songs are being downloaded", f"{n} yeni şarkı indiriliyor")] if n else []
            if lost:
                notes.append(tr(f"{lost} songs couldn't be looked up (connection?): sync again", f"{lost} şarkı aranamadı (bağlantı?): yeniden eşitle"))
            self.note = " · ".join(notes)
            if failed:
                self.error = tr("Couldn't be read (private or removed?), kept as last synced: ", "Okunamadı (gizli ya da kaldırılmış olabilir), son hâli tutuldu: ") + ", ".join(failed)
        self._run(work)

    def _read(self, ps):
        failed = []
        for i, p in enumerate(ps):
            self._check()
            self._say(tr(f"Reading {i + 1}/{len(ps)}: {p['name']}", f"Okunuyor {i + 1}/{len(ps)}: {p['name']}"))
            try:
                name, ts = read_whole(p["kind"], p["id"], self.stop_)
            except RuntimeError:
                failed.append(p["name"])
                continue
            for t in ts:
                if t.id:
                    self.d["tracks"][t.id] = {"t": t.title, "a": t.artists, "al": t.album or (name if p["kind"] == "album" else ""), "d": t.ms}
            p.update(name=name or p["name"], tracks=[t.id for t in ts if t.id], read=True)
        used = {i for p in self.d["playlists"] for i in p["tracks"]}
        for k in ("tracks", "matches"):
            self.d[k] = {i: v for i, v in self.d[k].items() if i in used}
        self.d["synced"] = int(time.time())
        self._save()
        return failed

    def _match(self, ps):
        """Three songs at a time; saved and shown as it goes. -> how many couldn't be asked."""
        total = len({i for p in ps for i in p["tracks"] if i not in self.d["matches"]})
        n = [0, 0]

        def one(id_):
            if self.stop_.is_set():
                return
            try:
                m = match(self.track(id_))
                self.d["matches"][id_] = {"m": m.to_dict() if m else None}
            except yt.YtError:
                n[1] += 1  # stays open for the next sync: no answer isn't "not found"
            n[0] += 1
            self._say(tr(f"Finding songs on YouTube Music {n[0]}/{total}", f"Şarkılar YouTube Music'te aranıyor {n[0]}/{total}"))
        with ThreadPoolExecutor(3, "match") as x:
            for p in ps:
                todo = [i for i in dict.fromkeys(p["tracks"]) if i not in self.d["matches"]]
                for k in range(0, len(todo), 15):
                    list(x.map(one, todo[k:k + 15]))
                    self._save()
                    self._mirror(p)
                    self._check()
                self._mirror(p)
        return n[1]

    def _mirror(self, p):
        songs = self.songs(p)
        if songs:
            self.post(self.playlists.mirror, f"spotify:{p['kind']}:{p['id']}", p["name"], songs)

    def reject(self, p, vid):
        """"Wrong song": that video is never picked again for the track, and the next best one is looked up."""
        id_ = self.track_of(p, vid)
        if not id_ or self.running:
            return

        def work():
            self._say(tr("Looking for another version…", "Başka bir sürüm aranıyor…"))
            x = [*self.d["matches"][id_].get("x", []), vid]
            m = match(self.track(id_), x)
            self.d["matches"][id_] = {"m": m.to_dict() if m else None, "x": x}
            self._mirror(p)
            self.note = tr(f"Now: {m.artist} – {m.title}", f"Yeni sürüm: {m.artist} – {m.title}") if m else tr("No other version was found", "Başka sürüm bulunamadı")
            if m:
                self.download([t for t in self.songs(p) if t.key == m.key], p["name"])
        self._run(work)

    # -- artists: every release of one, found on YouTube Music --

    def find_artists(self, name, done):
        """-> [(id, name)], Spotify's first ten."""
        def work():
            self._say(tr("Searching Spotify artists…", "Spotify sanatçıları aranıyor…"))
            o = json.loads(_page(f"search/{urllib.parse.quote(name, safe='')}/artists", spotify_js.ARTIST_SEARCH_JS, self.stop_, 90))
            out = [(a["id"], a["name"]) for a in o.get("artists") or [] if a.get("id") and a.get("name")][:10]
            if not out:
                raise RuntimeError(tr(f"No artist found for “{name}”", f"“{name}” için sanatçı bulunamadı"))
            return out
        self._run(work, done)

    def read_artist(self, id_, name, done):
        """-> (name, [Release])."""
        def work():
            self._say(tr("Reading the releases…", "Yayınlar okunuyor…"))
            n, rs = parse_releases(_page(f"artist/{urllib.parse.quote(id_)}/discography/all", spotify_js.DISCOGRAPHY_JS, self.stop_, 240, 4000))
            if not rs:
                raise RuntimeError(tr("Couldn't read the releases", "Yayınlar okunamadı"))
            return name or n or "Spotify", rs
        self._run(work, done)

    def match_artist(self, name, picked, done):
        """-> ([(release, [Track])], found, total). Each song once: on the first release that has it."""
        def work():
            seen, per = set(), []
            for i, r in enumerate(picked):
                self._check()
                self._say(tr(f"Reading {r.name} ({i + 1}/{len(picked)})", f"{r.name} okunuyor ({i + 1}/{len(picked)})"))
                try:
                    ts = read("album", r.id)[1]
                except RuntimeError:
                    continue
                fresh = []
                for t in ts:
                    k = fold(core(t.title))
                    if k not in seen:
                        seen.add(k)
                        fresh.append(t)
                per.append((r, fresh))
            todo, n = [t for _, ts in per for t in ts], [0]

            def one(t):
                if self.stop_.is_set():
                    return None
                try:
                    m = Track.from_dict(self.d["matches"].get(t.id, {}).get("m") or {}) or match(t)
                except yt.YtError:
                    m = None
                n[0] += 1
                self._say(tr(f"Finding songs on YouTube Music {n[0]}/{len(todo)}", f"Şarkılar YouTube Music'te aranıyor {n[0]}/{len(todo)}"))
                return m
            with ThreadPoolExecutor(3, "match") as x:
                got = iter(list(x.map(one, todo)))
            self._check()
            lists = []
            for r, ts in per:
                songs = []
                for t in ts:
                    m = next(got)
                    if m:
                        m.title, m.artist, m.album = t.title, ", ".join(t.artists) or name, r.name
                        songs.append(m)
                if songs:
                    lists.append((r.name, songs))
            return lists, sum(len(s) for _, s in lists), len(todo)
        self._run(work, done)
