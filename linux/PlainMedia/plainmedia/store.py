"""Everything kept on disk, as small JSON files written atomically: settings, playlists, history, downloads, session."""
import json
import os
from pathlib import Path
import threading
import time
import uuid

from .model import Track


def _dir(env, default):
    return Path(os.environ.get(env) or Path.home() / default) / "plainmedia"


DATA = _dir("XDG_DATA_HOME", ".local/share")
CACHE = _dir("XDG_CACHE_HOME", ".cache")

DEFAULTS = {"lang": "system", "theme": "dark", "accent": "", "background_color": "",
            "volume": 0.8, "speed": 1.0, "cache_mb": 1024, "background": True,
            "discord": False, "discord_id": "", "region": "US", "width": 1120, "height": 720, "panel": True, "sort": "title", "search_source": "music",
            "dl_kind": "audio", "dl_fmt": "m4a", "dl_low": False, "dl_p": 720, "parallel": 3, "cover": "high", "find_album": True,
            "video_p": 720, "video_volume": 0.8, "yt_click": "watch", "search_filters": {}, "feed_filters": {},
            "sp_download": True, "sync_covers": False, "sync_names": False, "yt_auto": True,
            "phone": False, "output": "auto", "output_title": "", "output_use": {}}


def read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        try:  # unreadable: kept aside instead of being overwritten by the next save
            os.replace(path, f"{path}.bad")
        except OSError:
            pass
        return default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


class Settings:
    def __init__(self):
        self.path = DATA / "settings.json"
        self.d = {**DEFAULTS, **read(self.path, {})}

    def __getitem__(self, k):
        return self.d[k]

    def __setitem__(self, k, v):
        if self.d.get(k) != v:
            self.d[k] = v
            write(self.path, self.d)


class Playlists:
    """[{id, name, source, tracks: [track dicts]}]. source: "spotify:…" / "yt:…" for imported and synced ones, else ""."""

    def __init__(self):
        self.path = DATA / "playlists.json"
        self.all = [p for p in read(self.path, []) if isinstance(p, dict) and p.get("id")]
        self.listeners = []

    def _changed(self):
        write(self.path, self.all)
        for f in list(self.listeners):
            f()

    def get(self, pid):
        return next((p for p in self.all if p["id"] == pid), None)

    def tracks(self, pid):
        p = self.get(pid)
        return [t for t in map(Track.from_dict, p["tracks"]) if t] if p else []

    def create(self, name, tracks=(), source=""):
        p = {"id": uuid.uuid4().hex[:12], "name": name, "source": source, "tracks": [t.to_dict() for t in tracks]}
        self.all.append(p)
        self._changed()
        return p["id"]

    def rename(self, pid, name):
        self.get(pid)["name"] = name
        self._changed()

    def moved(self, paths):
        """{old path: new path, or None when the file is gone}."""
        hit = False
        for p in self.all:
            for t in p["tracks"]:
                if t["key"] in paths:
                    hit, t["key"] = True, paths[t["key"]]
            if hit:
                p["tracks"] = list({t["key"]: t for t in p["tracks"] if t["key"]}.values())
        if hit:
            self._changed()

    def delete(self, pid):
        self.all = [p for p in self.all if p["id"] != pid]
        self._changed()

    def add(self, pid, tracks):
        """Songs already in the list are left alone. Returns how many were added."""
        p = self.get(pid)
        if not p:
            return 0
        have = {t["key"] for t in p["tracks"]}
        new = [t.to_dict() for t in tracks if t.key not in have]
        p["tracks"] += new
        if new:
            self._changed()
        return len(new)

    def by_source(self, source):
        return next((p for p in self.all if p.get("source") == source), None)

    def mirror(self, source, name, tracks):
        """Bring the playlist that follows [source] up to date: songs new there are put in at their place, songs gone from there are taken
        out. What the user added, removed or moved here stays that way ("src": the source's songs last time, "got": all ever seen)."""
        p = self.by_source(source)
        if not p:
            p = {"id": uuid.uuid4().hex[:12], "name": name, "source": source, "tracks": [], "src": [], "got": []}
            self.all.append(p)
        ts, new = p["tracks"], [t.key for t in tracks]
        now = [t["key"] for t in ts]
        got, src, place = set(p.get("got", now)), set(p.get("src", now)), {k: i for i, k in enumerate(new)}
        out = [t for t in ts if t["key"] in place or t["key"] not in src]
        for t in tracks:
            if t.key in got or any(x["key"] == t.key for x in out):
                continue
            at = place[t.key]
            before = [i for i, x in enumerate(out) if place.get(x["key"], 1 << 30) < at]
            after = [i for i, x in enumerate(out) if place.get(x["key"], -1) > at]
            out.insert(before[-1] + 1 if before else after[0] if after else len(out), t.to_dict())
        changed = out != ts or new != p.get("src")
        p.update(tracks=out, src=new, got=sorted(got | set(new)))
        if changed:
            self._changed()
        return p["id"]

    def toggle(self, source, name, track):
        """Favourites: put [track] first or take it out. -> True when it is in now."""
        p = self.by_source(source) or self.get(self.create(name, (), source))
        if any(t["key"] == track.key for t in p["tracks"]):
            self.remove(p["id"], track.key)
            return False
        p["tracks"].insert(0, track.to_dict())
        self._changed()
        return True

    def has(self, source, key):
        p = self.by_source(source)
        return bool(p) and any(t["key"] == key for t in p["tracks"])

    def remove_many(self, pid, keys):
        p = self.get(pid)
        p["tracks"] = [t for t in p["tracks"] if t["key"] not in keys]
        self._changed()

    def remove(self, pid, key):
        p = self.get(pid)
        if p:
            p["tracks"] = [t for t in p["tracks"] if t["key"] != key]
            self._changed()

    def move(self, pid, a, b):
        ts = self.get(pid)["tracks"]
        if 0 <= a < len(ts) and 0 <= b < len(ts) and a != b:
            ts.insert(b, ts.pop(a))
            self._changed()


class History:
    """{key: {t: track, n: plays, at: last played}}, the newest 2000 songs."""
    MAX = 2000

    def __init__(self):
        self.path = DATA / "history.json"
        self.d = read(self.path, {})
        self.d = {k: e for k, e in self.d.items() if isinstance(e, dict) and e.get("t")}

    def plays(self, key):
        return self.d.get(key, {}).get("n", 0)

    def moved(self, paths):
        for old, new in paths.items():
            if new and old in self.d:
                e = self.d.pop(old)
                e["t"]["key"] = new
                self.d[new] = e
        write(self.path, self.d)

    def played(self, track):
        e = self.d.pop(track.key, {"n": 0})
        self.d[track.key] = {"t": track.to_dict(), "n": e["n"] + 1, "at": int(time.time())}
        while len(self.d) > self.MAX:
            del self.d[next(iter(self.d))]
        write(self.path, self.d)

    def _tracks(self, es):
        return [t for t in (Track.from_dict(e["t"]) for e in es) if t]

    def recent(self, n=200):
        return self._tracks(sorted(self.d.values(), key=lambda e: -e["at"])[:n])

    def most(self, n=100):
        return self._tracks(sorted((e for e in self.d.values() if e["n"] >= 2), key=lambda e: (-e["n"], -e["at"]))[:n])

    def clear(self):
        self.d = {}
        write(self.path, self.d)


class Downloads:
    """{video id: {t: track, path, at}}: saved songs, and videos under "<id>:V". Files that vanished are forgotten, so they can be saved again."""

    def __init__(self):
        self.path = DATA / "downloads.json"
        self.d = read(self.path, {})
        self.lock = threading.Lock()

    def file(self, key):
        e = self.d.get(key)
        return e["path"] if e and os.path.exists(e["path"]) else None

    def video(self, key):
        return self.file(key + ":V")

    def any(self, key):
        return self.file(key) or self.video(key)

    def add(self, track, path, video=False, at=None):
        with self.lock:
            self.d[track.key + (":V" if video else "")] = {"t": track.to_dict(), "path": str(path), "at": at or int(time.time())}
            write(self.path, self.d)

    def rename(self, names):
        """{key: (artist, album)}: how saved songs are listed; the files stay as they are."""
        with self.lock:
            for k, (artist, album) in names.items():
                if k in self.d:
                    self.d[k]["t"].update(artist=artist, album=album)
                    self.d[k].pop("guess", None)
            write(self.path, self.d)

    def forget(self, key, video=False):
        with self.lock:
            if self.d.pop(key + (":V" if video else ""), None):
                write(self.path, self.d)

    def forget_paths(self, paths):
        with self.lock:
            self.d = {k: e for k, e in self.d.items() if e["path"] not in paths}
            write(self.path, self.d)

    def moved(self, paths):
        """{old: new}: files the app itself moved."""
        with self.lock:
            for e in self.d.values():
                e["path"] = paths.get(e["path"], e["path"])
            write(self.path, self.d)

    def songs(self):
        """[(Track, when)]"""
        return [(Track.from_dict(e["t"]), e["at"]) for k, e in list(self.d.items()) if not k.endswith(":V")]

    def by_path(self):
        return {e["path"]: (Track.from_dict(e["t"]), e["at"]) for e in list(self.d.values())}
