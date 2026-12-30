"""Songs on this computer (the Music folder), and saving new ones. Folder rules follow music/README.md and youtube/Naming.kt."""
import os
from pathlib import Path
import re
import threading

from . import tags
from .model import Track
from .store import DATA, read, write

EXT = {".m4a", ".mp3", ".ogg", ".opus", ".flac", ".wav", ".aac", ".mp4a", ".oga", ".wma", ".m4b", ".aiff", ".aif", ".mka"}
VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi"}
VERSION = 2  # of what tags.read() returns: files are read again when it grows
SAVED = "PlainDownload"  # the Android app's folder name, so a copied phone folder and this one look the same
GENERIC = {"music", "müzik", "download", "downloads", "plaindownload", "localmusic", "audio", "sounds", "recordings", "unknown", "cached", "telefon"}


def sanitize(s, limit=120):
    """A name safe on every file system: port of Naming.sanitize."""
    s = s.replace(": ", " - ").translate(str.maketrans({":": "-", "/": "-", "\\": "-", "|": "-", '"': "'", "<": "(", ">": ")", "*": None, "?": None,
                                                        "\u200b": None, "\u200e": None, "\u200f": None, "\ufeff": None}))
    s = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", s)).strip(". ")
    return s.encode()[:limit].decode("utf-8", "ignore").rstrip(". ")


def channel(artist):
    """The first artist names the folder, without YouTube's " - Topic"."""
    return sanitize(artist.split(", ")[0].removesuffix(" - Topic")) or "Unknown"


def target(root, track, ext="m4a", album=True):
    """<Music>/PlainDownload/<Artist>/[<Album>/]<Title>.m4a, numbered when another song has the name."""
    d = Path(root) / SAVED / channel(track.artist)
    album = album and sanitize(track.album)
    if album:
        d /= album
    base, n = sanitize(track.title) or "Untitled", 1
    while True:
        p = d / (f"{base}.{ext}" if n == 1 else f"{base} ({n}).{ext}")
        if not p.exists():
            return p
        n += 1


def from_folders(path, root):
    """Artist and album of an untagged file, from its folders."""
    try:
        parts = [p for p in Path(path).relative_to(root).parts[:-1] if p.lower() not in GENERIC]
    except ValueError:
        parts = []
    return (parts[0].removesuffix(" - Topic") if parts else ""), (parts[1] if len(parts) > 1 else "")


class Library:
    def __init__(self, root, downloads):
        self.root, self.downloads = Path(root), downloads
        self.index_path = DATA / "library.json"
        self.index = read(self.index_path, {})  # path -> {m: mtime, s: size, v: version, t: track or None}
        self.lock = threading.Lock()
        self.names = None  # lead.Names: YouTube's artist and album names for the user's own files

    def videos(self, root):
        """The Videos folder as rows, the newest first. A downloaded one keeps its YouTube id."""
        from .web import Item
        saved, out = {e["path"]: e["t"] for k, e in list(self.downloads.d.items()) if k.endswith(":V")}, []
        for d, dirs, names in os.walk(root):
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            for n in names:
                p = os.path.join(d, n)
                if n.startswith(".") or os.path.splitext(n)[1].lower() not in VIDEO:
                    continue
                try:
                    at = os.stat(p).st_mtime
                except OSError:
                    continue
                t = saved.get(p)
                i = Item.of(Track.from_dict(t)) if t else Item("video", p, Path(n).stem, os.path.basename(d) if d != str(root) else "")
                i.published = int(at)
                out.append(i)
        return sorted(out, key=lambda i: -i.published)

    def files(self):
        """Everything scan() found, for the tools of tidy.py. Worker threads only."""
        from .tidy import File
        out = []
        for t, _ in self.scan():
            path = t.key if t.local else self.downloads.file(t.key)
            try:
                out.append(File(path, os.path.relpath(path, self.root), os.path.getsize(path), t, not t.local))
            except (OSError, TypeError):
                pass
        return out

    def _files(self):
        for d, dirs, names in os.walk(self.root):
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            for n in names:
                if not n.startswith(".") and os.path.splitext(n)[1].lower() in EXT:
                    yield os.path.join(d, n)

    def scan(self, own=False):
        """-> [(Track, added time)]. Only new and changed files are opened. Runs off the main thread. [own]: with the files' own tags."""
        with self.lock:
            saved, out, index, changed = self.downloads.by_path(), [], {}, False
            for path in self._files():
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if path in saved:  # keeps its YouTube id: the same song in lists, history and search
                    out.append(saved[path])
                    continue
                e = self.index.get(path)
                if not e or e["m"] != st.st_mtime or e["s"] != st.st_size or e.get("v") != VERSION:
                    changed = True
                    try:
                        info = tags.read(path)
                    except Exception:  # one odd file must not end the scan
                        info = None
                    t = None
                    if info is not None:
                        artist, album = from_folders(path, self.root)
                        t = Track(path, info.get("title") or Path(path).stem, info.get("artist") or artist, info.get("album") or album,
                                  info.get("dur", 0), info.get("thumb", ""), genre=info.get("genre", ""),
                                  no=max(info.get("disc", 1) - 1, 0) * 1000 + info.get("no", 0)).to_dict()
                    e = {"m": st.st_mtime, "s": st.st_size, "v": VERSION, "t": t}
                index[path] = e
                if e["t"]:
                    t = Track.from_dict(e["t"])
                    out.append((t if own or not self.names else self.names.on(t), st.st_mtime))
            if changed or len(index) != len(self.index):
                self.index = index
                write(self.index_path, index)
            return out
