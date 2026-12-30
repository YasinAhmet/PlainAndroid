"""City downloads: one process at a time, so that the window stays smooth and their memory is given back afterwards."""
import json
from pathlib import Path
import subprocess
import sys
import threading

from . import lang
from .lang import tr
from .widgets import later


class Jobs:
    """[changed]() when progress moved, [done](city, error or None) when one ended; both on the main thread."""

    def __init__(self, changed, done):
        self.changed, self.done = changed, done
        self.queue, self.now, self.proc = [], None, None  # (city, kind): "sync" everything, "live" times and announcements
        self.part, self.text = 0.0, ""

    def state(self, city):
        """"" idle, "waiting" or "running"."""
        return "running" if self.now and self.now[0] is city else "waiting" if any(c is city for c, _ in self.queue) else ""

    def start(self, city, kind="sync"):
        if not self.state(city):
            self.queue.append((city, kind))
            self._next()
            self.changed()

    def cancel(self, city):
        self.queue = [q for q in self.queue if q[0] is not city]
        if self.now and self.now[0] is city and self.proc:
            self.cancelled = True
            self.proc.terminate()
        self.changed()

    def shutdown(self):
        self.queue.clear()
        if self.proc:
            self.proc.terminate()

    def _next(self):
        if self.now or not self.queue:
            return
        self.now = city, kind = self.queue.pop(0)
        self.part, self.text, self.cancelled = 0.0, tr("Starting…", "Başlıyor…"), False
        root = str(Path(__file__).resolve().parent.parent)
        self.proc = subprocess.Popen(["nice", "-n", "10", sys.executable, "-c", f"import sys; sys.path.insert(0, {root!r}); from plainmaps.{kind} import main; main()", city.id, "tr" if lang.turkish() else "en"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        threading.Thread(target=self._read, args=(self.proc, city, kind), daemon=True).start()

    def _read(self, proc, city, kind):
        err, ok, tail = None, False, []
        t = threading.Thread(target=lambda: tail.extend(proc.stderr.readlines()[-3:]), daemon=True)
        t.start()
        for line in proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if "f" in d:
                self.part, self.text = d["f"], d["s"]
                later(self.changed)
            ok, err = ok or d.get("done", False), d.get("error", err)
        proc.wait()
        t.join(2)
        if not ok and not err:
            err = tr("Stopped", "Durduruldu") if self.cancelled else (tail[-1].strip() if tail else tr("The download ended unexpectedly", "İndirme beklenmedik biçimde bitti"))

        def end():
            self.now = self.proc = None
            self.done(city, kind, None if ok else err, self.cancelled)
            self._next()
            self.changed()
        later(end)
