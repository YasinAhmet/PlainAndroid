"""Keeping the music folder tidy: duplicates, the organiser, synced albums and the trash.

Rules from music/Plan.kt (Classify, Dedupe, Plan), Duplicates.kt, Organizer.kt, AlbumSync.kt and Trash.kt. The first half is pure logic.
"""
from collections import Counter
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re

from .lang import tr
from .library import SAVED, sanitize
from .model import Track, fold, sort_key
from .store import DATA, read, write

ROOT = "LocalMusic"  # the organised library, as on the phone: Music/LocalMusic/<Artist>/<Album>/


@dataclass
class File:
    """[rel]: path below the Music folder. [saved]: a download of this app."""
    path: str
    rel: str
    size: int
    t: Track
    saved: bool = False
    hash: str = ""

    @property
    def ext(self):
        return os.path.splitext(self.path)[1].lower()

    @property
    def lossless(self):
        return self.ext in (".flac", ".wav", ".aiff", ".aif", ".ape", ".wv")

    @property
    def guessed(self):
        """Its title is only the file's name."""
        return self.t.title == Path(self.path).stem


# ---- names ----

_JUNK = re.compile(r"[(\[{][^)\]}]*\b(official|video|audio|lyrics?|visuali[sz]er|hd|hq|4k|mv|clip|explicit|clean)\b[^)\]}]*[)\]}]", re.I)
_FEAT = re.compile(r"\s+[(\[]?\s*(feat\.?|ft\.?|featuring)\s+.*$", re.I)
_TRACK = re.compile(r"^\d{1,3}\s*[-._)]\s*|^\d{1,3}\s+(?=\D)")
_EDITION = re.compile(r"[(\[{][^)\]}]*\b(re-?master(ed)?|deluxe|expanded|edition|bonus|anniversary|special|collector'?s?)\b[^)\]}]*[)\]}]", re.I)
_GENERIC = {"singles", "single", "unknownalbum", "unknown", "greatesthits", "bestof", "thebestof", "hits", "live", "demo", "demos", "untitled", "music", "songs"}


def title_key(s):
    return fold(_TRACK.sub("", _FEAT.sub("", _JUNK.sub(" ", s)).strip()))


def artist_key(s):
    return fold(re.sub(r"(\s*-\s*topic|vevo|\s+official)$", "", _FEAT.sub("", s.strip()), flags=re.I)).removeprefix("the")


def album_key(s):
    return fold(re.sub(r"\s+(19|20)\d{2}$", "", _EDITION.sub(" ", s).strip())) or fold(s)


def lead(artist):
    """"A, B feat. C" -> "A"."""
    p = _FEAT.sub("", artist.strip()).strip() or artist.strip()
    return next((x.strip() for x in re.split(r"\s*(?:,|;|\s/\s)\s*", p) if x.strip()), p)


_NOT_DIR = re.compile(r"^(recordings?|call ?rec.*|.*recorder.*|voice ?(notes?|recorder|memos?)?|whatsapp.*|telegram.*|signal|notifications|ringtones|alarms|podcasts|audiobooks|android|backups?|.* backup)$", re.I)
_NOT_NAME = re.compile(r"^(audio from |ptt-|aud-\d|voice[ _-]|recording[ _(-]|record_|call_)", re.I)


def not_music(f):
    """Why a file is left alone, or None."""
    parts = Path(f.rel).parts
    bad = next((d for d in parts[:-1] if _NOT_DIR.match(d)), None)
    if bad:
        return tr(f"in “{bad}” folder", f"klasör: “{bad}”")
    if _NOT_NAME.match(parts[-1]):
        return tr("looks like a voice recording", "ses kaydına benziyor")
    if 0 < f.t.dur < 20 and not f.t.no:
        return tr("shorter than 20 s", "20 sn'den kısa")
    return None


# ---- duplicates ----

def _best(f):
    rate = f.size * 8 // f.t.dur if f.t.dur else 0
    return (not f.saved, not f.lossless, 0 if f.lossless else -((rate + 16000) // 32000), f.ext != ".flac", f.guessed, not f.rel.startswith(ROOT + "/"), -f.size, len(f.path), f.path)


def _groups(n, pairs):
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a, b in pairs:
        parent[root(a)] = root(b)
    out = {}
    for i in range(n):
        out.setdefault(root(i), []).append(i)
    return list(out.values())


def add_hashes(files):
    """Only files whose size occurs twice can be identical: only those are read."""
    sizes = Counter(f.size for f in files)
    for f in files:
        if sizes[f.size] > 1:
            try:
                with open(f.path, "rb") as h:
                    f.hash = hashlib.file_digest(h, "md5").hexdigest()
            except OSError:
                pass


def duplicates(files):
    """-> [(file to remove, file to keep, identical content)]: the same content, or title + artist + length within 2 s.
    A download of this app is never removed: it is how the app knows the song is saved."""
    files = [f for f in files if not not_music(f)]
    pairs, by = [], {}
    for i, f in enumerate(files):
        if f.hash:
            by.setdefault((f.hash, f.size), []).append(i)
        t = title_key(f.t.title)
        if len(t) >= 2 and not (f.guessed and not any(c.isalpha() for c in t)):  # "01.mp3" is no title
            by.setdefault((t, artist_key(f.t.artist)), []).append(i)
    for k, g in by.items():
        for x in range(len(g)):
            for y in range(x + 1, len(g)):
                a, b = files[g[x]], files[g[y]]
                p, q = album_key(a.t.album), album_key(b.t.album)
                if a.hash and (a.hash, a.size) == k or a.t.dur and b.t.dur and abs(a.t.dur - b.t.dur) <= 2 and (not p or not q or p == q):
                    pairs.append((g[x], g[y]))
    out = []
    for g in _groups(len(files), pairs):
        keep, *rest = sorted((files[i] for i in g), key=_best)
        out += [(f, keep, bool(f.hash) and f.hash == keep.hash) for f in rest if not f.saved]
    return sorted(out, key=lambda x: (sort_key(x[1].t.title), x[0].path))


def plain_name(keep, removed):
    """"Song (2).m4a" stays and "Song.m4a" goes: the kept one takes the plain name. None = nothing to rename."""
    a, b = Path(keep), Path(removed)
    return str(b) if a.parent == b.parent and a.suffix == b.suffix and re.fullmatch(re.escape(b.stem) + r" \(\d+\)", a.stem) else None


# ---- the organiser ----

def organise(files):
    """-> ([(file, new rel path)], [(file, why it is left alone)]). Downloads of this app are sorted already."""
    left, music = [], []
    for f in files:
        why = tr("already sorted by this app", "zaten bu uygulama sıraladı") if f.saved or f.rel.startswith(SAVED + "/") else not_music(f)
        (left.append((f, why)) if why else music.append(f))

    def artist(f):
        return sanitize(lead(f.t.artist).removesuffix(" - Topic"), 80) or "Unknown Artist"

    def album(f):
        return sanitize(f.t.album, 80) or "Singles"
    merged = {}  # one tagged album stays together under its main artist, whoever sings the single songs
    for f in music:
        k = album_key(f.t.album)
        if k and k not in _GENERIC:
            merged.setdefault(k, []).append(f)
    merged = {k: (Counter(map(artist, fs)).most_common(1)[0][0], Counter(map(album, fs)).most_common(1)[0][0]) for k, fs in merged.items()}
    spelled, taken, moves = {}, {f.rel.lower() for f, _ in left}, []
    for f in sorted(music, key=_best):  # the best file claims its name first
        a, b = merged.get(album_key(f.t.album)) or (artist(f), album(f))
        a = spelled.setdefault(a.lower(), a)
        b = spelled.setdefault((a + "/" + b).lower(), b)
        no = f"{f.t.no // 1000 + 1}-{f.t.no % 1000:02d} " if f.t.no > 1000 else f"{f.t.no:02d} " if f.t.no else ""
        base, n = no + (sanitize(f.t.title, 110) or "Untitled"), 1
        while True:
            rel = f"{ROOT}/{a}/{b}/{base}{f' ({n})' if n > 1 else ''}{f.ext}"
            if rel.lower() not in taken:
                break
            n += 1
        taken.add(rel.lower())
        if rel != f.rel:
            moves.append((f, rel))
    return sorted(moves, key=lambda m: m[1].lower()), left


UNDO = DATA / "organized.json"  # [[[from, to], …], …]: every run, the newest last


def _move(pairs):
    """Rename files, never over an existing one -> {old: new} of those that moved. Folders left empty are removed."""
    done = {}
    for a, b in pairs:
        try:
            if os.path.exists(b) and not (a.lower() == b.lower() and os.path.samefile(a, b)):
                continue
            os.makedirs(os.path.dirname(b), exist_ok=True)
            os.rename(a, b)
            done[a] = b
        except OSError:
            continue
    for d in {os.path.dirname(a) for a in done}:
        try:
            while not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)
        except OSError:
            pass
    return done


def apply_moves(root, moves):
    todo = {f.path: str(Path(root) / rel) for f, rel in moves}
    done, last = {}, -1
    while len(done) != last:  # a name may be free only after another file has left it
        last = len(done)
        done.update(_move([(a, b) for a, b in todo.items() if a not in done]))
    if done:
        write(UNDO, [*read(UNDO, [])[-9:], [[a, b] for a, b in done.items()]])
    return done


def undo_moves():
    """Take the last run back -> {from: to}."""
    log = read(UNDO, [])
    if not log:
        return {}
    done = _move([(b, a) for a, b in reversed(log[-1])])
    left = [[a, b] for a, b in log[-1] if b not in done and os.path.exists(b)]
    write(UNDO, log[:-1] + ([left] if left else []))
    return done


# ---- synced albums: extra albums made of songs with the same cover, or with words their titles share ----

FILLER = set("""the a an of in on at to for and or my your me you i it is be by with from we us our no not all ve bir bu su o da de ile mi mu ne ki ben sen biz siz icin
gibi ama cok her official video audio music lyric lyrics lyrical hd hq 4k mv clip visualizer visualiser live version remaster remastered remix mix edit radio extended
original feat ft featuring prod explicit clean full album single ep cover acoustic instrumental karaoke sped up slowed reverb nightcore bass boosted ost resmi klip sarki
sozleri canli akustik vol part pt""".split())
_WORD = re.compile(r"[^\W_]+(?:['’][^\W\d_]+)?")


def _meaningful(run):
    return run[0] not in FILLER and run[-1] not in FILLER and any(w not in FILLER and (len(w) >= 3 or w.isdigit()) for w in run)


def shared_words(titles):
    """The longest run of 2–6 words all [titles] share, or None."""
    if len(titles) < 2:
        return None
    words = _WORD.findall(titles[0])
    rest = [" " + " ".join(map(fold, _WORD.findall(t))) + " " for t in titles[1:]]
    for n in range(min(6, len(words)), 1, -1):
        for i in range(len(words) - n + 1):
            run = [fold(w) for w in words[i:i + n]]
            if _meaningful(run) and all(" " + " ".join(run) + " " in r for r in rest):
                return " ".join(words[i:i + n])
    return None


def by_names(tracks):
    """[(name, [Track])]: every run of 2–6 words two or more titles share, unless it is an artist or exactly a tagged album."""
    hits, by = {}, {t.key: t for t in tracks}
    artists, albums = {fold(lead(t.artist)) for t in tracks}, {}
    for t in tracks:
        if t.album:
            albums.setdefault(fold(t.album), set()).add(t.key)
        words = _WORD.findall(t.title)
        low = [fold(w) for w in words]
        for i in range(len(low)):
            for n in range(2, 7):
                if i + n <= len(low) and _meaningful(low[i:i + n]):
                    hits.setdefault(" ".join(low[i:i + n]), (words[i:i + n], {}))[1][t.key] = 1
    taken, out = {frozenset(a) for a in albums.values()}, []
    for k, (words, songs) in sorted(hits.items(), key=lambda x: (-len(x[1][0]), x[0])):
        s = frozenset(songs)
        if len(s) >= 2 and s not in taken and k.replace(" ", "") not in artists:
            taken.add(s)
            out.append((" ".join(words), [by[i] for i in songs]))
    return out


def dhash(gray):
    """9×8 grey pixels, row by row -> 64 bits: is each brighter than its right-hand neighbour."""
    h = 0
    for y in range(8):
        for x in range(8):
            h = h << 1 | (gray[y * 9 + x] > gray[y * 9 + x + 1])
    return h


def by_covers(tracks, hashes):
    """[(name, [Track])]: songs whose covers are at most 6 of 64 bits apart; not those that are exactly one tagged album."""
    nodes, albums = {}, {}
    for t in tracks:
        if hashes.get(t.key):
            nodes.setdefault(hashes[t.key], []).append(t)
        if t.album:
            albums.setdefault(fold(t.album), []).append(t)
    keys = list(nodes)
    pairs = [(i, j) for i in range(len(keys)) for j in range(i + 1, len(keys)) if (keys[i] ^ keys[j]).bit_count() <= 6]
    tagged, out, seen = {frozenset(t.key for t in a) for a in albums.values()}, [], Counter()
    for g in _groups(len(keys), pairs):
        ts = [t for i in g for t in nodes[keys[i]]]
        if len(ts) < 2 or frozenset(t.key for t in ts) in tagged:
            continue
        name = shared_words([t.title for t in ts])
        if not name:
            top, n = Counter(fold(t.album) for t in ts).most_common(1)[0]
            name = next(t.album for t in ts if fold(t.album) == top) if top and n * 2 >= len(ts) and n * 2 > len(albums[top]) else ts[0].title
        seen[fold(name)] += 1
        out.append((name if seen[fold(name)] == 1 else f"{name} ({seen[fold(name)]})", ts))
    return out


def cover_hashes(tracks, picture):
    """{key: hash}, remembered in a file. [picture](track) -> a file with its cover, or None. Slow the first time: worker threads only."""
    from PIL import Image
    path = DATA / "art_hash.json"
    old, new = read(path, {}), {}
    for t in tracks:
        p = t.thumb if t.thumb.startswith("/") else ""
        k = t.key + "|" + (p or t.thumb)
        if k not in old:
            h = 0
            try:
                p = p or picture(t)
                if p:
                    with Image.open(p) as im:
                        h = dhash(list(im.convert("L").resize((9, 8), Image.Resampling.BILINEAR).tobytes()))
            except OSError:
                pass
            old[k] = h
        new[k] = old[k]
    write(path, new)
    return {k.split("|", 1)[0]: h for k, h in new.items() if h}


# ---- the trash of the desktop, only what came from our folders ----

def trash(paths):
    """-> (paths now in the trash, error text)."""
    from gi.repository import Gio, GLib
    done, err = [], ""
    for p in paths:
        try:
            Gio.File.new_for_path(p).trash(None)
            done.append(p)
        except GLib.Error as e:
            err = e.message
    return done, err


def trashed(roots):
    """[(uri, original path, when, size)], the newest first."""
    from gi.repository import Gio, GLib
    out = []
    try:
        e = Gio.File.new_for_uri("trash:///").enumerate_children("standard::name,standard::size,trash::orig-path,trash::deletion-date", Gio.FileQueryInfoFlags.NONE, None)
        for i in e:
            orig = i.get_attribute_byte_string("trash::orig-path") or ""
            if any(orig.startswith(str(r) + "/") for r in roots):
                out.append((e.get_child(i).get_uri(), orig, i.get_attribute_as_string("trash::deletion-date") or "", i.get_size()))
    except GLib.Error:
        pass  # no trash on this system
    return sorted(out, key=lambda x: x[2], reverse=True)


def restore(entries):
    """-> how many are back. An existing file is never replaced."""
    from gi.repository import Gio, GLib
    n = 0
    for uri, orig, _, _ in entries:
        try:
            os.makedirs(os.path.dirname(orig), exist_ok=True)
            Gio.File.new_for_uri(uri).move(Gio.File.new_for_path(orig), Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, None, None, None)
            n += 1
        except GLib.Error:
            pass
    return n


def erase(entries):
    """Delete for good."""
    from gi.repository import Gio, GLib
    n = 0
    for uri, *_ in entries:
        try:
            Gio.File.new_for_uri(uri).delete(None)
            n += 1
        except GLib.Error:
            pass
    return n
