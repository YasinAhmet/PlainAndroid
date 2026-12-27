"""Streams a YouTube song through a file in the cache.

A song is a few MB, so it is fetched whole, as fast as the network allows, into CACHE/audio/<id>.m4a. While that
file is still growing GStreamer reads it through a tiny HTTP server on 127.0.0.1 that waits for missing bytes; once complete
it is simply a local file (offline, instant). Replaces the Android app's caching proxy and Fetcher.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

from . import yt
from .lang import tr
from .store import CACHE

CHUNK = 10 << 20  # googlevideo throttles long single requests; same size as the Android app and yt-dlp
DIR = CACHE / "audio"
WORK = CACHE / "work"  # parts of downloads that aren't the cached song: pictures of videos, Opus, dubs


class Stream:
    """One stream being fetched. [have] of [total] bytes are in [path]. [want]: see yt.choose(); None = the song as it is cached."""

    def __init__(self, vid, region, want=None):
        self.vid, self.region, self.want = vid, region, want
        self.final = WORK / f"{vid}.{secrets.token_hex(4)}" if want else DIR / f"{vid}.m4a"
        self.path = self.final.with_suffix(".part")
        self.total = -1
        self.have = 0
        self.error = None
        self.done = self.cancelled = False
        self.cond = threading.Condition()

    def cancel(self):
        with self.cond:
            self.cancelled = True
            self.cond.notify_all()

    def wait(self, ready, timeout=60):
        """Until [ready]() or an end state. True when ready."""
        with self.cond:
            self.cond.wait_for(lambda: ready() or self.error or self.cancelled, timeout)
            return ready()

    def run(self):
        try:
            self._fetch()
        except Exception as e:  # anything here must reach the waiting reader, or it would hang until its timeout
            with self.cond:
                self.error = str(e) or type(e).__name__
                self.cond.notify_all()

    def _fetch(self):
        a, skip, tries = yt.audio(self.vid, alt_region=self.region, want=self.want), set(), 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "wb") as f:
            while not self.cancelled:
                if a.size > 0 and self.total < 0:
                    with self.cond:
                        self.total = a.size
                        self.cond.notify_all()
                if 0 < self.total <= self.have:
                    break
                try:
                    self._part(a, f)
                    tries = 0
                    continue
                except urllib.error.HTTPError as e:
                    if e.code in (403, 410) and len(skip) < len(yt.CLIENTS) - 1:
                        skip.add(a.client)  # link refused: another client's link for the same file
                        b = yt.audio(self.vid, skip, self.region, self.want)
                        if self.have and b.size != self.total:
                            raise yt.YtError(tr("The stream was cut off", "Akış yarıda kesildi")) from e
                        a = b
                        continue
                    err = e
                except OSError as e:
                    err = e
                tries += 1
                if tries > 8:
                    raise yt.YtError(tr(f"Network error: {err}", f"Ağ hatası: {err}"))
                time.sleep(min(0.3 * tries, 2))
        if self.cancelled:
            self.path.unlink(missing_ok=True)
            return
        with self.cond:
            os.replace(self.path, self.final)  # open readers keep reading the same file
            self.path = self.final
            self.done = True
            self.cond.notify_all()

    def _part(self, a, f):
        end = min(self.have + CHUNK, self.total) - 1 if self.total > 0 else self.have + CHUNK - 1
        req = urllib.request.Request(a.url, headers={"User-Agent": a.ua, "Range": f"bytes={self.have}-{end}", "Accept-Encoding": "identity"})
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status == 200 and self.have:
                raise OSError("range ignored")
            m = re.search(r"/(\d+)$", r.headers.get("Content-Range") or "")
            total = int(m[1]) if m else self.have + int(r.headers.get("Content-Length") or 0)
            with self.cond:
                if self.total < 0 < total:
                    self.total = total
                    self.cond.notify_all()
            while not self.cancelled:
                b = r.read(64 << 10)
                if not b:
                    break
                f.write(b)
                f.flush()
                with self.cond:
                    self.have += len(b)
                    self.cond.notify_all()


class Streams:
    def __init__(self, settings):
        self.settings = settings
        self.active = {}
        self.lock = threading.Lock()
        self.token = secrets.token_urlsafe(16)  # other local users can't guess the address
        self.server = None

    def cached(self, vid):
        p = DIR / f"{vid}.m4a"
        return p if p.exists() else None

    def fetch(self, vid):
        """The running fetch of [vid], started if there is none (or the last one failed)."""
        with self.lock:
            s = self.active.get(vid)
            if s is None or s.error or s.cancelled:
                s = self.active[vid] = Stream(vid, self.settings["region"])
                threading.Thread(target=self._run, args=(s,), daemon=True, name=f"fetch-{vid}").start()
            return s

    def _run(self, s):
        s.run()
        if s.done:
            with self.lock:
                if self.active.get(s.vid) is s:
                    del self.active[s.vid]
            self.trim(keep=s.vid)

    def error(self, vid):
        s = self.active.get(vid)
        return s.error if s else None

    def cancel_except(self, keep):
        with self.lock:
            drop = [s for v, s in self.active.items() if v not in keep]
            for s in drop:
                del self.active[s.vid]
        for s in drop:
            s.cancel()

    def file(self, vid, cancelled=lambda: False, progress=lambda have, total: None, want=None):
        """Blocks until the whole stream is here -> its path. For downloads (worker threads). With [want] the caller deletes the file."""
        p = None if want else self.cached(vid)
        if p:
            return p
        if want:
            s = Stream(vid, self.settings["region"], want)
            threading.Thread(target=s.run, daemon=True, name=f"fetch-{vid}").start()
        else:
            s = self.fetch(vid)
        while not s.wait(lambda: s.done, timeout=0.5):
            progress(s.have, s.total)
            if cancelled() or s.cancelled:
                s.cancel()
                raise InterruptedError
            if s.error:
                raise yt.YtError(s.error)
        return s.path

    def uri(self, vid):
        """A file:// or http://127.0.0.1 address GStreamer can play right away. Never blocks."""
        p = self.cached(vid)
        if p:
            try:
                os.utime(p)  # least recently *played* goes first when the cache is trimmed
            except OSError:
                pass
            return p.as_uri()
        self.fetch(vid)
        if not self.server:
            self._serve()
        return f"http://127.0.0.1:{self.server.server_port}/{self.token}/{vid}"

    def size(self):
        try:
            return sum(p.stat().st_size for p in DIR.glob("*.m4a"))
        except OSError:
            return 0

    def trim(self, keep="", limit=None):
        limit = self.settings["cache_mb"] * 1_000_000 if limit is None else limit
        files = []
        for p in DIR.glob("*.m4a"):
            try:
                files.append((p.stat().st_mtime, p.stat().st_size, p))
            except OSError:
                pass
        total = sum(f[1] for f in files)
        for _, size, p in sorted(files):
            if total <= limit:
                break
            if p.stem != keep:
                p.unlink(missing_ok=True)
                total -= size

    def cleanup(self):
        """Leftovers of a killed session."""
        for p in [*DIR.glob("*.part"), *WORK.glob("*")]:
            p.unlink(missing_ok=True)

    def _serve(self):
        streams = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self._answer(False)

            def do_GET(self):
                self._answer(True)

            def _answer(self, body):
                parts = self.path.strip("/").split("/")
                if len(parts) != 2 or parts[0] != streams.token or not re.fullmatch(r"[A-Za-z0-9_-]{11}", parts[1]):
                    return self.send_error(404)
                vid = parts[1]
                p = streams.cached(vid)
                s = None if p else streams.fetch(vid)
                if s and not s.wait(lambda: s.total > 0):
                    return self.send_error(502)
                total = s.total if s else p.stat().st_size
                m = re.match(r"bytes=(\d+)-(\d*)$", self.headers.get("Range") or "")
                pos = int(m[1]) if m else 0
                end = min(int(m[2]), total - 1) if m and m[2] else total - 1
                if pos >= total:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    return self.end_headers()
                self.send_response(206 if m else 200)
                self.send_header("Content-Type", "audio/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - pos + 1))
                if m:
                    self.send_header("Content-Range", f"bytes {pos}-{end}/{total}")
                self.end_headers()
                if not body:
                    return
                try:
                    with open(s.path if s else p, "rb") as f:
                        f.seek(pos)
                        while pos <= end:
                            if s and not s.wait(lambda: s.have > pos):
                                return
                            b = f.read(min(64 << 10, end - pos + 1, (s.have - pos) if s else 1 << 30))
                            if not b:
                                return
                            self.wfile.write(b)
                            pos += len(b)
                except (OSError, ValueError):
                    pass  # the player went away (seek, next song)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True, name="stream-server").start()
