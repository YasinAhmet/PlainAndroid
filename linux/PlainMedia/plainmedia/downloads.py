"""Saving songs and videos: a queue with parallel jobs, batches, progress and a history that survives a restart.

After youtube/DownloadService.kt, Pipeline.kt and AlbumLookup.kt. Songs go to Music/PlainDownload/<Artist>/[<Album>/], videos to
Videos/PlainDownload/<Channel>/; YouTube's streams are copied, never re-encoded.
"""
from dataclasses import asdict, dataclass, field, fields
import os
import re
import threading
import time
import urllib.request

from . import remix, spotify, tags, yt
from .lang import tr
from .library import target
from .model import Track, fold
from .store import DATA, read, write

ACTIVE = ("queued", "running")


@dataclass
class Job:
    id: int
    t: dict                 # the track
    kind: str = "audio"     # "audio" / "video"
    fmt: str = "m4a"        # audio: "m4a" / "opus"
    low: bool = False       # audio: the smallest instead of the best
    p: int = 720            # video: lines
    lang: str = ""          # a dub instead of the original sound
    batch: str = ""
    batch_id: int = 0
    state: str = "queued"   # "queued" / "running" / "done" / "failed" / "canceled"
    err: str = ""
    path: str = ""
    size: int = 0
    at: int = 0
    note: str = ""          # what was really saved, "1080p60"
    got: int = field(default=0, compare=False)
    total: int = field(default=0, compare=False)
    stop: bool = field(default=False, compare=False)

    @property
    def track(self):
        return Track.from_dict(self.t)

    @property
    def key(self):
        return self.t["key"] + (":V" if self.kind == "video" else "")

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v and k not in ("got", "total", "stop")}

    @staticmethod
    def from_dict(d):
        names = {f.name for f in fields(Job)}
        if not isinstance(d, dict) or not d.get("id") or not Track.from_dict(d.get("t") or {}):
            return None
        j = Job(**{k: v for k, v in d.items() if k in names})
        if j.state == "running":
            j.state = "queued"
        return j


# ---- the real album of a song ----

_DECOR = re.compile(r"\s*[(\[][^)\]]*(official|video|audio|lyric|visuali[sz]er|clip|hd|hq|4k|remaster|music|mv|explicit|live|from|ft\.?|feat)[^)\]]*[)\]]", re.I)


def artist_of(channel):
    """"Rammstein Official" / "RammsteinVEVO" / "Rammstein - Topic" -> "Rammstein"."""
    s = re.sub(r"\s*-\s*Topic$|vevo$", "", channel.strip(), flags=re.I)
    s = re.sub(r"\s+(official|officiel|oficial|music|band|tv|channel)$", "", s, flags=re.I)
    return re.sub(r"\s+(official|officiel|oficial)$", "", s, flags=re.I).strip()


def song_title(title, artist):
    """"Rammstein - Du Hast (Official Video)" -> "Du Hast"."""
    t, a = _DECOR.sub(" ", title).strip(), fold(artist)
    parts = [p.strip() for p in re.split(r"\s+[-–—|]\s+|\s*:\s+", t) if p.strip()]
    if len(parts) >= 2 and a:
        rest = [p for p in parts if not (f := fold(p)) or not (f == a or a in f and len(f) <= len(a) + 8)]
        if 0 < len(rest) < len(parts):
            t = " - ".join(rest)
    return spotify.core(re.sub(r"\s+(official\s+)?(music\s+)?video$", "", t, flags=re.I)).strip("\"'“” ")


def pick_album(song, artist, found):
    t = spotify.pick(spotify.SpTrack(song, [artist], 0), [x for x in found if isinstance(x, Track) and x.album])
    return t.album if t and spotify.title_sim(song, t.title) >= 0.6 else ""


def find_album(t):
    """YouTube Music's own answer, else the album of the same song in a search; "" when unknown."""
    try:
        a = remix.album_of(t.key)
        if a:
            return a
        artist = artist_of(t.artist.split(", ")[0])
        song = song_title(t.title, artist)
        return pick_album(song, artist, remix.search(f"{artist} {song}", "songs")) if artist and song else ""
    except yt.YtError:
        return ""


class Downloader:
    """[on_change]() is called from worker threads whenever a state changes; progress is read from the jobs."""
    KEEP = 1000

    def __init__(self, streams, downloads, settings, music, videos, on_change):
        self.streams, self.downloads, self.settings, self.on_change = streams, downloads, settings, on_change
        self.roots = {"audio": music, "video": videos}
        self.path = DATA / "jobs.json"
        self.jobs = [j for j in map(Job.from_dict, read(self.path, [])) if j]
        self.lock = threading.RLock()
        self.names = threading.Lock()
        self.stopping = False
        self.index()

    def index(self):
        self.live = {j.key: j for j in self.jobs if j.state in ACTIVE}
        self.failed = {j.key: j for j in self.jobs if j.state == "failed"}

    def _save_list(self):
        with self.lock:
            old = [j for j in self.jobs if j.state not in ACTIVE]
            if len(old) > self.KEEP:
                drop = {id(j) for j in old[:-self.KEEP]}
                self.jobs = [j for j in self.jobs if id(j) not in drop]
            write(self.path, [j.to_dict() for j in self.jobs])

    def state(self, key):
        """For the mark in a song list: "saved" / "queued" / "running" / an error text / None."""
        j = self.live.get(key)
        if j:
            return j.state
        if self.downloads.file(key):
            return "saved"
        j = self.failed.get(key)
        return j.err if j else None

    @property
    def busy(self):
        return len(self.live)

    def stats(self, jobs):
        n = {s: 0 for s in ("queued", "running", "done", "failed", "canceled")}
        for j in jobs:
            n[j.state] += 1
        return n

    def resume(self):
        """Continue what the last session left in the queue."""
        self._pump()

    def add(self, tracks, batch="", opts=None):
        """Queue what isn't saved or queued yet -> how many. [opts]: kind / fmt / low / p / lang; the settings fill in the rest."""
        s = self.settings
        o = {"kind": s["dl_kind"], "fmt": s["dl_fmt"], "low": s["dl_low"], "p": s["dl_p"], **(opts or {})}
        video = o["kind"] == "video"
        with self.lock:
            new, first = [], max([int(time.time() * 1000)] + [j.id + 1 for j in self.jobs])
            for t in {t.key: t for t in tracks}.values():
                k = t.key + (":V" if video else "")
                if t.local or k in self.live or (self.downloads.video(t.key) if video else self.downloads.file(t.key)):
                    continue
                new.append(Job(first + len(new), t.to_dict(), batch=batch, at=int(time.time()), **o))
            if len(new) > 1:
                for j in new:
                    j.batch_id = first
            keys = {j.key for j in new}
            self.jobs = [j for j in self.jobs if j.key not in keys or j.state == "done"] + new
            self.index()
        if new:
            self._save_list()
            self._pump()
            self.on_change()
        return len(new)

    def _pump(self):
        """Songs in parallel, videos one at a time."""
        with self.lock:
            if self.stopping:
                return
            run = [j for j in self.live.values() if j.state == "running"]
            free = {"audio": max(1, min(self.settings["parallel"], 4)) - sum(j.kind == "audio" for j in run), "video": 1 - sum(j.kind == "video" for j in run)}
            for j in list(self.live.values()):
                if j.state == "queued" and free[j.kind] > 0:
                    free[j.kind] -= 1
                    j.state, j.stop = "running", False
                    threading.Thread(target=self._work, args=(j,), daemon=True, name=f"save-{j.t['key']}").start()

    def _work(self, j):
        j.got = j.total = 0
        try:
            j.path = str(self._song(j) if j.kind == "audio" else self._video(j))
            j.size, j.state, j.err = os.path.getsize(j.path), "done", ""
        except InterruptedError:
            j.state = "queued" if self.stopping else "canceled"
        except Exception as e:  # any error belongs to this job, not to the queue
            j.state, j.err = "failed", str(e) or type(e).__name__
        if self.stopping:
            return
        j.at = int(time.time())
        with self.lock:
            self.index()
        self._save_list()
        self._pump()
        self.on_change()

    def _fetch(self, j, want, base=0):
        """[base]: bytes of this job that are here already."""
        def progress(have, total):
            j.got, j.total = base + have, max(j.total, base + max(total, 0))
        return self.streams.file(j.t["key"], lambda: self.stopping or j.stop, progress, want)

    def _cover(self, t):
        size = {"low": 226, "high": 544}.get(self.settings["cover"])
        if not size or not t.thumb.startswith("https://"):
            return None
        try:
            with urllib.request.urlopen(remix.sized(t.thumb, size), timeout=15) as r:
                b = r.read(4 << 20)
            return b if b[:2] == b"\xff\xd8" or b[:4] == b"\x89PNG" else None
        except OSError:
            return None  # a song without a cover is better than no song

    def _place(self, t, ext, make, kind="audio"):
        """[make](temporary path) writes the file, which then gets its name."""
        with self.names:  # two songs with the same title must not pick the same name
            dest = target(self.roots[kind], t, ext, kind == "audio")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.touch()
        part = dest.with_name(f".{t.key}.{ext}.part")
        try:
            make(part)
            os.replace(part, dest)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        finally:
            part.unlink(missing_ok=True)
        return dest

    def _song(self, j):
        t, want = j.track, None
        if j.fmt != "m4a" or j.low or j.lang:
            want = {"fmt": j.fmt, "low": j.low, **({"lang": j.lang} if j.lang else {})}
        try:
            src = self._fetch(j, want)
        except yt.YtError:
            if j.fmt != "opus":
                raise
            j.fmt, want = "m4a", None  # not offered as Opus
            src = self._fetch(j, None)
        try:
            if not t.album and self.settings["find_album"]:
                t.album = find_album(t)
                j.t = t.to_dict()
            cover = self._cover(t)
            save = tags.save_opus if j.fmt == "opus" else tags.save_m4a
            dest = self._place(t, "ogg" if j.fmt == "opus" else "m4a", lambda p: save(src, p, t, cover))
        finally:
            if want:
                src.unlink(missing_ok=True)
        self.downloads.add(t, dest)
        return dest

    def _video(self, j):
        t = j.track
        got = yt.closest(yt.video_choices(yt.info(t.key, alt_region=self.settings["region"]).formats), j.p)
        if not got:
            raise yt.YtError(tr("YouTube offers no picture for this video", "YouTube bu video için görüntü sunmuyor"))
        p, codec, fps, j.total = got
        j.note = f"{p}p{fps if fps > 30 else ''}{' AV1' if codec == 'av1' else ''}"
        pic = snd = None
        try:
            pic = self._fetch(j, {"p": p, "codec": codec})
            snd = self._fetch(j, {"fmt": "m4a", "lang": j.lang or None}, pic.stat().st_size)
            dest = self._place(t, "mp4", lambda part: tags.save_mp4(pic, snd, part, t, codec), "video")
        finally:
            for f in (pic, snd):
                if f:
                    f.unlink(missing_ok=True)
        self.downloads.add(t, dest, video=True)
        return dest

    # ---- the history ----

    def cancel(self, jobs):
        with self.lock:
            for j in jobs:
                j.stop = True
                if j.state == "queued":
                    j.state = "canceled"
            self.index()
        self._save_list()
        self.on_change()

    def retry(self, jobs):
        with self.lock:
            for j in jobs:
                if j.state in ("failed", "canceled"):
                    j.state, j.err = "queued", ""
            self.index()
        self._save_list()
        self._pump()
        self.on_change()

    def remove(self, jobs):
        """From the history; the files stay."""
        ids = {j.id for j in jobs if j.state not in ACTIVE}
        with self.lock:
            self.jobs = [j for j in self.jobs if j.id not in ids]
            self.index()
        self._save_list()
        self.on_change()

    # ---- mending saved songs ----

    def rewrite(self, key, track, progress=None):
        """Write a saved song's tags again, and move it when its album changed. -> the new path."""
        old = self.downloads.d[key]
        path = old["path"]
        if not path.endswith(".m4a"):
            return path
        cover, was = self._cover(track), Track.from_dict(old["t"])
        if was.album == track.album:
            part = path + ".part"
            try:
                tags.save_m4a(path, part, track, cover)
                os.replace(part, path)
            finally:
                if os.path.exists(part):
                    os.unlink(part)
            new = path
        else:
            new = str(self._place(track, "m4a", lambda p: tags.save_m4a(path, p, track, cover)))
            os.unlink(path)
        self.downloads.add(track, new, at=old["at"])
        for j in self.jobs:
            if j.path == path:
                j.path = new
        return new

    def without_cover(self):
        """Saved .m4a songs whose file has no picture."""
        out = []
        for k, e in list(self.downloads.d.items()):
            if not k.endswith(":V") and e["path"].endswith(".m4a") and os.path.exists(e["path"]) and "thumb" not in (tags.read(e["path"]) or {"thumb": 1}):
                out.append(k)
        return out

    def without_album(self):
        return [k for k, e in list(self.downloads.d.items()) if not k.endswith(":V") and not e["t"].get("album") and os.path.exists(e["path"])]

    def stop(self):
        self.stopping = True
        self._save_list()
