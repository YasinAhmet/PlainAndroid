"""One index for the songs of this computer and the phone: which files are the same song, and which artist and album name a song goes by.

YouTube leads: a song's artist and album are YouTube Music's when it knows the song. The user's own files are never changed for that, never
replaced by a YouTube copy and never downloaded again: only the names they are listed under are kept here (song_meta.json).
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import re
import threading
import time

from . import downloads, remix, spotify, yt
from .model import Track, fold
from .store import DATA, read, write
from .tidy import File, album_key, artist_key, lead, not_music, title_key

ASK_AGAIN = 30 * 86400  # a song YouTube Music did not know is looked up again after this long
SAME_LENGTH = 2  # seconds


# ---- the same song ----

def song_key(title, artist):
    """Artist and title in one word, so that "Du Hast" by Rammstein and an untagged "Rammstein - Du Hast" are the same."""
    a, t = artist_key(lead(artist)) if artist else "", title_key(title)
    return t if a and t.startswith(a) and len(t) > len(a) else a + t


def _comparable(title, artist, dur):
    return dur > 0 and len(song_key(title, artist)) >= 3 and any(c.isalpha() for c in title)


class Finder:
    """Finds a song among [songs]: [(id, video id or "", title, artist, seconds)]."""

    def __init__(self, songs):
        self.vids, self.names = {}, {}
        for id_, vid, title, artist, dur in songs:
            if vid:
                self.vids.setdefault(vid, id_)
            if _comparable(title, artist, dur):
                self.names.setdefault(song_key(title, artist), []).append((dur, id_))

    def find(self, vid, title, artist, dur):
        """The id of the same song, or None: the same video, or the same artist and title at the same length."""
        if vid and vid in self.vids:
            return self.vids[vid]
        if not _comparable(title, artist, dur):
            return None
        near = [(abs(d - dur), i) for d, i in self.names.get(song_key(title, artist), ()) if abs(d - dur) <= SAME_LENGTH]
        return min(near, key=lambda x: x[0])[1] if near else None


# ---- names from YouTube ----

_LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ", "a b v g d e e zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya i i e g".replace("-", "").split(" ")))


def artists(s):
    """Everyone a song names as its artist, spelled one way: "A, B feat. C" and "Б - B" -> {a, b, ...}."""
    return {k for k in (latin(artist_key(p)) for p in re.split(r"\s*(?:,|;|&|\s/\s|\s[-–]\s|\bfeat\.?|\bft\.?)\s*", s, flags=re.I)) if len(k) >= 3}


def twins(ones, others):
    """Songs with one title and length whose artists are written differently -> [(id of one, id of other, True when they share an artist)],
    the nearest length first, each song once. A phone often names the channel that uploaded a song, or one artist of several.
    Both lists: [(id, title, artist, seconds)]."""
    by, found = {}, []
    for id_, title, artist, dur in others:
        if _comparable(title, artist, dur):
            by.setdefault(title_key(title), []).append((id_, artists(artist), dur))
    for id_, title, artist, dur in ones:
        if _comparable(title, artist, dur):
            mine = artists(artist)
            for i, theirs, d in by.get(title_key(title), ()):
                if abs(d - dur) <= SAME_LENGTH + 1:
                    found.append((not mine & theirs, abs(d - dur), id_, i))
    out, used = [], (set(), set())
    for alien, _, a, b in sorted(found, key=lambda x: x[:2]):
        if a not in used[0] and b not in used[1]:
            used[0].add(a)
            used[1].add(b)
            out.append((a, b, not alien))
    return out


def latin(s):
    """Cyrillic in Latin letters: a channel calls itself "Peremotka", YouTube Music calls the band "Перемотка"."""
    return "".join(_LATIN.get(c, c) for c in s)


def respell(artist, main):
    """[artist] with its main artist written as YouTube writes it; guests stay."""
    old = lead(artist)
    return main + artist[len(old):] if old and artist.startswith(old) else main


def ask(t):
    """What YouTube Music says about a song -> (artist, album), "" where it knows nothing. Raises yt.YtError without a connection."""
    if not t.local:
        a = remix.album_of(t.key)
        if a:
            return "", a  # the artist came from YouTube already
    title, artist = t.title, t.artist
    if not artist:  # "Artist - Title" is all an untagged file has
        parts = re.split(r"\s+[-–—]\s+", title, maxsplit=1)
        if len(parts) < 2:
            return "", ""
        artist, title = parts
    main = downloads.artist_of(lead(artist))
    song = downloads.song_title(title, main)
    if not main or not song:
        return "", ""
    found = [x for x in remix.search(f"{main} {song}", "songs") if isinstance(x, Track) and x.album]
    y = spotify.pick(spotify.SpTrack(song, [main], t.dur * 1000), found) or next((
        x for x in found if t.dur and abs(x.dur - t.dur) <= SAME_LENGTH and title_key(x.title) == title_key(song) and latin(artist_key(lead(x.artist))) == latin(artist_key(main))), None)
    if not y or spotify.title_sim(song, y.title) < 0.6 or t.dur and y.dur and abs(t.dur - y.dur) > 7:
        return "", ""
    return respell(artist, lead(y.artist)), y.album


def by_cover(t, h, known):
    """The album of a YouTube song by the same artist with the same cover -> (artist, album) or None. [known]: [(hash, artist key, artist, album)]."""
    a = artist_key(lead(t.artist))
    if not h or not a:
        return None
    near = Counter()
    for h2, a2, artist, album in known:
        d = (h ^ h2).bit_count()
        if a2 == a and d <= 6:
            near[artist, album] += 100 - 10 * d  # the closest cover, then the album with the most songs
    return near.most_common(1)[0][0] if near else None


class Names:
    """song_meta.json: "songs" {path: [artist, album]} for the user's own files, "asked" {song: [artist, album, when]} for YouTube's answers."""

    def __init__(self):
        self.path = DATA / "song_meta.json"
        d = read(self.path, {})
        self.songs, self.asked = dict(d.get("songs") or {}), dict(d.get("asked") or {})
        self.lock = threading.Lock()

    def save(self):
        with self.lock:
            write(self.path, {"songs": self.songs, "asked": self.asked})

    def on(self, t):
        """[t], listed under YouTube's names."""
        artist, album = self.songs.get(t.key, ("", ""))
        t.artist, t.album = artist or t.artist, album or t.album
        return t

    def moved(self, paths):
        """{old: new path, or something else when the file is gone}."""
        for old, new in paths.items():
            if old in self.songs:
                v = self.songs.pop(old)
                if new and new.startswith("/"):
                    self.songs[new] = v
        self.save()

    def _ask(self, t):
        k = t.key if not t.local else f"{song_key(t.title, t.artist)}|{t.dur}"
        old = self.asked.get(k)
        if old and (old[1] or time.time() - old[2] < ASK_AGAIN):
            return old[0], old[1]
        got = ask(t)
        self.asked[k] = [*got, int(time.time())]
        return got

    def work_out(self, tracks, hashes, progress=lambda n, of: None, stop=lambda: False):
        """-> {key: (artist, album)} of the songs that should be listed differently. [tracks] carry their own tags. [hashes]: tidy.cover_hashes().
        In this order: an album YouTube named already; the same cover and artist as such a song; YouTube Music's search."""
        out, known, spelled = {}, [], {}

        def learn(t, artist, album):
            main = lead(artist)
            a = artist_key(main)
            spelled.setdefault((a, album_key(album)), (main, album))
            if hashes.get(t.key):
                known.append((hashes[t.key], a, main, album))

        def put(t, artist, album):
            if (artist, album) != (t.artist, t.album):
                out[t.key] = (artist, album)
        todo = []
        for t in tracks:
            if t.local:
                if not not_music(File(t.key, t.key.rsplit("/", 1)[-1], 0, t)):
                    todo.append(t)
            elif t.album:
                learn(t, t.artist, t.album)
            else:
                todo.append(t)

        def local_answer(t):
            """What the songs known so far say."""
            same = t.album and spelled.get((artist_key(lead(t.artist)), album_key(t.album)))
            return same or by_cover(t, hashes.get(t.key), known)
        rest = []
        for t in todo:
            got = local_answer(t)
            if got:
                put(t, respell(t.artist, got[0]), got[1])
            else:
                rest.append(t)
        done, failed = 0, 0

        def one(t):
            if stop() or failed >= 5:  # no connection: what is known already has to do
                return None
            try:
                return self._ask(t)
            except (yt.YtError, OSError):
                return False
        left = []
        with ThreadPoolExecutor(4) as pool:
            for t, got in zip(rest, pool.map(one, rest)):
                done += 1
                progress(done, len(rest))
                failed += got is False
                if got and got[1]:
                    artist = got[0] or t.artist
                    put(t, artist, got[1])
                    learn(t, artist, got[1])
                else:
                    left.append(t)
        for t in left:  # songs found just now may share their cover
            got = local_answer(t)
            if got:
                put(t, respell(t.artist, got[0]), got[1])
        writes = {}  # one artist in two alphabets stays one artist: all its songs follow
        for t in tracks:
            new = lead(out[t.key][0]) if t.key in out else ""
            if new and t.artist and artist_key(new) != artist_key(lead(t.artist)) and latin(artist_key(new)) == latin(artist_key(lead(t.artist))):
                writes[artist_key(lead(t.artist))] = new
        for t in tracks:
            artist, album = out.get(t.key, (t.artist, t.album))
            if artist and artist_key(lead(artist)) in writes:
                out[t.key] = (respell(artist, writes[artist_key(lead(artist))]), album)
        self.save()
        return out
