"""Fills offline areas: one at a time, a few tiles at once, continuing where it stopped."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import threading
import time

from . import geo, land, net
from .lang import tr
from .tiles import DEM, EMPTY, LAND, LAND_Z


def estimate(bbox, layers, max_z, segs=None, corridor=0, min_z=8):
    """(tiles, megabytes) of an area before it is made."""
    n = kb = 0
    for z in range(min_z, max_z + 1):
        if segs:
            k = len(geo.corridor(segs, corridor, z))
        else:
            x0, y0, x1, y1 = geo.tile_range(bbox, z)
            k = (x1 - x0 + 1) * (y1 - y0 + 1)
        for l in layers:
            if z <= l.max_z:
                n += k
                kb += k * l.kb
        if z == 12:
            n += k
            kb += k * DEM.kb
    return n, kb / 1024


class Downloads:
    """[changed]() is called from the worker when there is something new to show."""

    def __init__(self, tiles, changed):
        self.tiles, self.changed = tiles, changed
        self.pack, self.text, self.part = None, "", 0.0
        self.stop, self.thread = threading.Event(), None

    def start(self):
        """Works through the areas that are queued."""
        if not (self.thread and self.thread.is_alive()):
            self.stop.clear()
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def pause(self, p):
        p.info["state"] = "paused"
        p.save()
        if self.pack is p:
            self.stop.set()
        self.changed()

    def resume(self, p):
        p.info["state"] = "queued"
        p.save()
        self.start()

    def _say(self, part, text):
        self.part, self.text = part, text
        self.changed()

    def _run(self):
        while p := next((p for p in reversed(self.tiles.packs) if p.info.get("state") == "queued"), None):
            self.stop.clear()
            self.pack = p
            try:
                err = self._fill(p)
                if not self.stop.is_set():
                    p.info["state"] = "error" if err else "done"
                    p.info["note"] = err or ""
                    p.save()
            except (OSError, ValueError, sqlite3.Error) as e:
                try:
                    p.info["state"], p.info["note"] = "error", str(e)
                    p.save()
                except sqlite3.Error:  # deleted meanwhile, or the disk is full
                    pass
                if p.info.get("state") == "queued":
                    break
            self.pack = None
            self.changed()
            self.tiles.failed.clear()
            self.tiles.ready()
        self.pack = None
        self.changed()

    def _fill(self, p):
        """Returns what is wrong, or None."""
        todo = []
        for l in [DEM, *p.layers]:
            for z in p.zooms(l):
                have = {(x, y) for x, y in p.db.q("SELECT x,y FROM tiles WHERE l=? AND z=?", l.num, z)}
                want = p.tiles(z)
                todo.append((l, z, [t for t in want if t not in have], len(want)))
        total, done = sum(t[3] for t in todo), sum(t[3] - len(t[2]) for t in todo)
        failed, last = [0], [0.0]
        lock = threading.Lock()

        def one(l, z, x, y):
            nonlocal done
            for k in range(4):
                if self.stop.is_set():
                    return
                try:
                    d = net.get(l.url(z, x, y))
                except net.HttpError as e:
                    if e.code in (404, 204, 410):
                        d = EMPTY
                    else:
                        self.stop.wait(1.5 * 2 ** k * (4 if e.code == 429 else 1))
                        continue
                except OSError:
                    self.stop.wait(1.5 * 2 ** k)
                    continue
                p.write(l, z, x, y, d)
                with lock:
                    done += 1
                    if time.time() - last[0] > 0.4:
                        last[0] = time.time()
                        self._say(done / max(1, total), tr(f"{done} of {total} tiles", f"{done} / {total} karo"))
                return
            with lock:
                failed[0] += 1
                if failed[0] > 60 and failed[0] > done:  # no connection: don't knock on every single tile's door
                    self.stop.set()
                    failed[0] = -1

        self._say(done / max(1, total), tr(f"{done} of {total} tiles", f"{done} / {total} karo"))
        layers = {}
        for l, z, miss, _ in todo:
            layers.setdefault(l, []).extend((l, z, x, y) for x, y in miss)
        with ThreadPoolExecutor(sum(l.threads for l in layers)) as pool:
            def lane(q):
                while q and not self.stop.is_set():
                    try:
                        t = q.pop()
                    except IndexError:
                        return
                    one(*t)
            for l, q in layers.items():
                q.reverse()
                for _ in range(l.threads):
                    pool.submit(lane, q)
        if failed[0] == -1:
            self.stop.clear()
            raise OSError(tr("No connection. Resume when you are online.", "Bağlantı yok. Çevrimiçi olunca sürdürün."))
        if self.stop.is_set():
            return None
        if p.info.get("land") == 1:
            self._land(p)
        return tr(f"{failed[0]} tiles failed; Resume tries them again.", f"{failed[0]} karo alınamadı; Sürdür yeniden dener.") if failed[0] else None

    def _land(self, p):
        b = geo.pad(p.bbox, 200)
        if (b[2] - b[0]) * (b[3] - b[1]) > 0.5:
            raise OSError(tr("The area is too large for the private-land layer.", "Alan, özel arazi katmanı için fazla büyük."))
        self._say(0.0, tr("Private land: asking OpenStreetMap…", "Özel arazi: OpenStreetMap'e soruluyor…"))
        shapes = land.fetch(b)
        self._say(0.1, tr("Private land: reading satellite land cover…", "Özel arazi: uydu arazi örtüsü okunuyor…"))
        cov = land.cover(b)
        todo = [(z, x, y) for z in range(LAND_Z[0], LAND_Z[1] + 1) for x, y in p.tiles(z)]
        for i, (z, x, y) in enumerate(todo):
            if self.stop.is_set():
                return
            p.write(LAND, z, x, y, land.render(z, x, y, shapes, cov))
            if i % 10 == 0:
                self._say(0.2 + 0.8 * i / len(todo), tr("Private land: drawing…", "Özel arazi: çiziliyor…") + f" {i} / {len(todo)}")
        p.info["land"] = 2
        p.save()
        self.tiles.forget("LAND")
