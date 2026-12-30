"""The search: one entry in the title bar for both modes, its results as a page of the side panel and as pins on the map."""
from gi.repository import Adw, GLib, Graphene, Gsk, Gtk, Pango

from . import geo, lang, style, trek
from .db import Hit, best, pack, search
from .fishart import Plate
from .fishmode import COLORS
from .lang import tr
from .packs import Packs
from .mapview import rect, rgba
from .places import color
from .text import norm
from .widgets import badge, bar, bg, button, dot, label, note, row, section, spinner

LISTED = 30  # of each kind, until "Show more"
MOST = 200  # of each kind


class Finder:
    """The search of one mode. The window owns the entry and tells the finder of the mode that is shown what happens in it."""
    HINT = ""

    def __init__(self, win, panel):
        self.win, self.p, self.view = win, panel, win.view
        self.kinds, self.token, self.timer, self.rows = "all", 0, 0, {}
        self.lit = None  # the hit pointed at, in the list or on the map
        self.query = ""
        self._forget()
        panel.on_home = self.reset

    def _forget(self):
        """The results go; the text stays."""
        self.token += 1
        self.hits = self.err = None  # what was found offline; None: not known yet
        self.net = self.net_err = None  # what OpenStreetMap answered; None: not asked
        self.asking = self.enter = False  # enter: go to the best result as soon as there is one
        self.best = self.lit = None
        self._stop_timer()

    def _stop_timer(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    # ---------------------------------------------------------------- what each mode has of its own
    def local(self, q, near):
        """Off the main thread: hits without a connection."""
        return []

    def pick(self, hits, q):
        """The hit Enter goes to."""
        return best(hits, q)

    def go(self, h, move):
        """Opens a hit's page; [move]: the map goes there too."""

    def clean(self):
        """Takes what other pages drew off the map."""

    quiet = ()  # pages that leave the other results on the map, as dots

    # ---------------------------------------------------------------- the entry
    near = None
    hand = -1
    pack = None  # the search pack that is asked for instead of the text

    def typed(self, text):
        q = text.strip()
        if q == self.query:
            return
        self.query = q
        self._forget()
        if not q:
            return self.close()
        self._look()

    def _look(self):
        """Searches around the middle of the map, or around the same place as before when only the search itself moved the map since."""
        if self.hand != self.view.hand:
            self.near, self.hand = self.view.center, self.view.hand
        t, q, near = self.token, self.query, self.near
        self.win.split.set_show_sidebar(True)
        if not self.p.cut(self.page):
            self.p.show(self.page)
        elif self.p.dirty:
            self.p.again()
        self.win.area_button()

        def done(hits, err):
            if t != self.token:
                return
            self.hits, self.err, self.best = hits or [], err, self.pick(hits or [], q)
            self._found(self.best)
        if not self.pack and (c := trek.coordinates(q)):
            return done([Hit("spot", None, 0, f"{c[0]:.5f}, {c[1]:.5f}", tr("Go to these coordinates", "Bu koordinatlara git"), *c, style.ACCENT)], None)
        bg(lambda: self.local(q, near), done)

    def _found(self, h):
        if self._top():
            self._list()
        self.view.queue_draw()
        if self.enter:
            if h:
                self.enter = False
                return self.open(h)
            if self.net is None:
                return self.online()
            self.enter = False
        self._stop_timer()
        if self.marked():
            self.timer = GLib.timeout_add(600, self._bring)

    def _bring(self):
        """The nearest results come into view when none is; not while typing goes on."""
        self.timer = 0
        l = sorted(self.marked(), key=lambda h: h.dist)
        w, h = self.view.get_width(), self.view.get_height()
        if self._top() and l and self.hand == self.view.hand and not any(0 < x < w and 40 < y < h for x, y in (self.view.to_screen(geo.mx(h.lon), geo.my(h.lat)) for h in l)):
            near = [h for h in l[:12] if h.dist <= max(3 * l[0].dist, l[0].dist + 3000)]
            self.view.fit(geo.bbox((h.lat, h.lon) for h in near), 15)
        return GLib.SOURCE_REMOVE

    def activate(self, text):
        """Enter: to the best result. What is not in the downloaded cities is asked on the net."""
        self.typed(text)
        if not self.query:
            return
        if self.best:
            self.open(self.best)
        elif self.asking or self.hits is None:
            self.enter = True
        else:
            self.enter = True
            self.online()

    def online(self):
        if self.win.settings["offline"] or self.asking or not self.query or self.pack:
            self.enter = False
            return
        self.asking, self.net, self.net_err = True, None, None
        t, q, box = self.token, self.query, self.view.bbox()
        if self._top():
            self._list()

        def done(r, err):
            if t != self.token:
                return
            self.asking, self.net_err, self.net = False, err, []
            la, lo = self.near
            for name, more, a, o, b in r or ():
                h = Hit("found", None, b, name, more, a, o, style.ACCENT)
                h.dist = geo.dist(la, lo, a, o)
                self.net.append(h)
            self.best = self.net[0] if self.net else self.best
            self._found(self.best)
        bg(lambda: trek.nominatim(q, box, "tr" if lang.turkish() else "en"), done)

    def reset(self):
        """Another first page was opened: the search is over."""
        self.query = ""
        self._forget()
        self.win.entry_text(self)
        self.view.queue_draw()
        self.win.area_button()

    def close(self):
        """Ends the search and goes back to where it was started."""
        i = self.p.find(self.page)
        self.reset()
        if i is not None:
            del self.p.pages[max(1, i):]
            self.p.back_to_top()

    def here(self):
        """The same search around the middle of the map."""
        self._forget()
        self.hand = -1
        self._look()

    @property
    def moved_away(self):
        """The map was moved by hand to where the results are not from."""
        if not self._top() or not self.query or self.hits is None or self.asking or not self.near or self.hand == self.view.hand:
            return False
        x, y = self.view.to_screen(geo.mx(self.near[1]), geo.my(self.near[0]))
        w, h = self.view.get_width(), self.view.get_height()
        return abs(x - w / 2) > w * 0.3 or abs(y - h / 2) > h * 0.3

    # ---------------------------------------------------------------- opening a result
    def open(self, h, move=True):
        self._stop_timer()
        self.lit = None
        if not self.p.cut(self.page):
            self.p.pages.append([self.page, (), 0])
        self.hand = -1  # the next search is about where this one led
        if move and self.win.split.get_collapsed():
            self.win.split.set_show_sidebar(False)  # it would cover the place
            self.view.grab_focus()
        else:
            self.win.split.set_show_sidebar(True)
        self.go(h, move)
        self.view.queue_draw()
        self.win.area_button()

    # ---------------------------------------------------------------- the page
    def _top(self):
        return bool(self.p.pages) and self.p.pages[-1][0] == self.page and self.p is self.win.panel

    def page(self):
        self.p._clear(self.p.top)
        self.clean()
        self._tabs()
        self._list()

    def _tabs(self):
        pass

    def _shown(self):
        return [h for h in self.hits or () if self.kinds in ("all", h.kind) or h.kind == "spot"]

    def _list(self):
        p, self.rows = self.p, {}
        p.fill()
        if self.asking:
            p.add(spinner(tr("Asking OpenStreetMap…", "OpenStreetMap'e soruluyor…")))
        elif self.net is not None:
            p.add(section(tr("From OpenStreetMap", "OpenStreetMap'ten")))
            for h in self.net:
                p.add(self._row(h))
            if not self.net:
                p.add(note(tr(f"No connection: {self.net_err}", f"Bağlantı yok: {self.net_err}") if self.net_err else tr("Nothing found.", "Sonuç bulunamadı.")))
        if self.hits is None:
            return p.add(spinner(tr("Searching…", "Aranıyor…"))) if not self.asking else None
        self._local_list()

    def _local_list(self):
        for h in self._shown():
            self.p.add(self._row(h))

    def _online_button(self):
        if not self.win.settings["offline"] and self.net is None and not self.asking and not self.pack:
            self.p.add(section("OpenStreetMap"), button(tr("Search online", "Çevrimiçi ara"), self.online, "system-search-symbolic", css=("flat",)))

    def _row(self, h):
        far = label(geo.fmt(h.dist), "sub") if h.dist else None
        r = row(h.title, self.sub(h), badge(h.badge, h.color) if h.badge else Plate(h.id.id, 64) if h.kind == "fish" else dot(h.color), far, lambda: self.open(h))
        m, f = Gtk.EventControllerMotion(), Gtk.EventControllerFocus()
        m.connect("enter", lambda *_: self.light(h))
        m.connect("leave", lambda *_: self.light(None))
        f.connect("enter", lambda *_: self.light(h))
        f.connect("leave", lambda *_: self.light(None))
        r.add_controller(m)
        r.add_controller(f)
        self.rows.setdefault(id(h), []).append(r)
        return r

    def sub(self, h):
        return h.sub

    def light(self, h):
        """Shows which pin and which row belong together."""
        if h is self.lit:
            return
        for x, on in ((self.lit, False), (h, True)):
            for r in self.rows.get(id(x), ()) if x else ():
                (r.add_css_class if on else r.remove_css_class)("lit")
        self.lit = h
        self.view.queue_draw()

    def focus_list(self):
        """Down from the entry."""
        if self._top():
            c = self.p.body.get_first_child()
            while c and not isinstance(c, Gtk.Button):
                c = c.get_next_sibling()
            return bool(c) and c.grab_focus()
        return False

    # ---------------------------------------------------------------- for the map
    @property
    def level(self):
        """2: the results are pins, 1: dots around the opened one, 0: another page has the map."""
        if not self.query or not self.p.pages or self.p is not self.win.panel:
            return 0
        if self._top():
            return 2
        return 1 if self.p.find(self.page) is not None and self.p.pages[-1][0] in self.quiet else 0

    def marked(self):
        """The hits that have a place on the map, the best first. Places all, of the rest what the list shows."""
        out, n = [self.best] if self.best else [], {}
        for h in [*(self.net or ()), *self._shown()]:
            n[h.kind] = n.get(h.kind, 0) + 1
            if h is not self.best and (h.kind in ("place", "found", self.kinds) or n[h.kind] <= LISTED):
                out.append(h)
        return [h for h in out if h.kind not in ("line", "fish")]


class CityFinder(Finder):
    HINT = ("Line, stop, place, street or address", "Hat, durak, yer, sokak ya da adres")

    def __init__(self, win, panel, city):
        self.cats = None  # the types of places looked for; None: all
        super().__init__(win, panel)
        self.packs = Packs(self)
        self.city, self.quiet = city, (city.place, city.stop, city._point, win.places.page)

    def typed(self, text):
        if text.strip() != self.query:
            self.pack = None
        super().typed(text)

    def reset(self):
        self.pack = self.cats = None
        super().reset()

    def run(self, p):
        """Searches for a pack's names."""
        self._forget()
        self.pack, self.cats, self.query, self.kinds = p, None, p["name"], "all"
        self.win.entry_text(self)
        if self._top():
            self.p.dirty = True
        self._look()

    def again(self):
        """The same search with other types of places."""
        self._forget()
        if self.cats and not self.pack:
            self.kinds = "place"
        self._look()
        self.p.again()

    def local(self, q, near):
        if self.pack:
            return pack(self.win.stores, self.pack["terms"], near, self.cats)
        mine = [Hit("mine", None, p["id"], p["name"], p["note"].replace("\n", " ") or tr("Saved place", "Kayıtlı yer"), p["lat"], p["lon"], color(p)) for p in self.win.places.data.find(q)]
        waters, fish = self.win.fish.g.find(q) if self.win.fish.on else ((), ())
        mine += [Hit("water", None, w, w.name, w.sort, w.lat, w.lon, COLORS[w.kind]) for w in waters] + [Hit("fish", None, f, f.name, f.latin, 0, 0, COLORS["sea"]) for f in fish]
        for h in mine:
            h.dist = geo.dist(*near, h.lat, h.lon) if h.kind != "fish" else 0
        return mine + search(self.win.stores, q, near, cats=self.cats, limit=MOST)

    def pick(self, hits, q):
        if self.pack:
            return next(iter(hits), None)
        def named(h):
            return any(norm(q) in (norm(t), norm(t).split(" ")[0]) for t in (h.id.both.split(" · ") if h.kind == "fish" else (h.title,)))
        own = next((h for h in hits if h.kind in ("mine", "water", "fish") and named(h)), None)
        return own or self.city.nearest_of_kind(best([h for h in hits if h.kind not in ("mine", "water", "fish")], q) or next(iter(hits), None), hits, q)

    def clean(self):
        self.view.overlay()
        self.view.set_mark()

    def sub(self, h):
        return self.city.kind_name(h)

    def _tabs(self):
        if not self.win.stores:
            return
        if self.pack:
            return self.p.top.append(bar(button(tr("Edit pack", "Paketi düzenle"), lambda p=self.pack: self.packs.edit(p), "document-edit-symbolic", css=("chip",)), self.packs.types_button(), spacing=4))
        g = Adw.ToggleGroup(css_classes=["flat", "kinds"], homogeneous=False)
        for k, t in (("all", tr("All", "Tümü")), ("line", tr("Lines", "Hatlar")), ("stop", tr("Stops", "Duraklar")), ("place", tr("Places", "Yerler")), ("street", tr("Streets", "Sokaklar"))):
            g.add(Adw.Toggle(name=k, label=t))
        g.set_active_name(self.kinds)

        def changed(*_):
            self.kinds = g.get_active_name()
            self._list()
            self.p.scroll.get_vadjustment().set_value(0)
            self.view.queue_draw()
        g.connect("notify::active-name", changed)
        self.p.top.append(g)
        self.tabs = g
        self.p.top.append(bar(self.packs.types_button(), self.packs.add_button(self.query), spacing=4))

    def _local_list(self):
        p = self.p
        if not self.win.stores and not any(h.kind in ("spot", "mine", "water", "fish") for h in self.hits):
            if self.net is None and not self.asking:
                p.add(note(tr("Press Enter to search OpenStreetMap. Lines and stops, and searching without a connection, need a downloaded city.",
                              "OpenStreetMap'te aramak için Enter'a basın. Hatlar, duraklar ve bağlantısız arama için bir şehir indirin.")), self.city._cities_button())
            return
        names = {"mine": tr("My places", "Yerlerim"), "water": tr("Fishing waters", "Balık suları"), "fish": tr("Fish", "Balıklar"), "line": tr("Lines", "Hatlar"), "stop": tr("Stops", "Duraklar"), "place": tr("Places", "Yerler"), "street": tr("Streets", "Sokaklar")}
        l = self._shown()
        if self.pack:
            many = f"{len(l)}+" if len(l) >= 1500 else len(l)
            p.add(note(" · ".join(self.pack["terms"]), "sub"), section(tr(f"{many} places, nearest first", f"{many} yer, en yakından")), *(self._row(h) for h in l[:MOST]))
            if not l:
                p.add(note(self.err or tr("No place in the downloaded cities matches this pack. Edit it to change the names.", "İndirilen şehirlerde bu pakete uyan yer yok. Adları değiştirmek için paketi düzenleyin.")))
            elif len(l) > MOST:
                p.add(note(tr(f"The nearest {MOST} are listed; all of them are on the map.", f"En yakın {MOST} tanesi listelendi; hepsi haritada."), "sub"))
            return
        if self.kinds == "all" and self.best and self.best in l and len(l) > 1:
            p.add(section(tr("Best match (Enter)", "En uygun sonuç (Enter)")), self._row(self.best))
        most, last, n = LISTED if self.kinds == "all" else MOST, None, 0
        for h in l:
            if h.kind != last:
                if h.kind in names:
                    p.add(section(names[h.kind]))
                last, n = h.kind, 0
            n += 1
            if n <= most or h.kind in ("mine", "water", "fish"):
                p.add(self._row(h))
            elif n == most + 1:
                p.add(button(tr("Show more…", "Daha fazla…"), lambda k=h.kind: self.tabs.set_active_name(k), css=("flat",)))
        if not l:
            p.add(note(self.err or tr("Nothing in the downloaded cities.", "İndirilen şehirlerde sonuç yok.")))
        self._online_button()

    def go(self, h, move):
        c = self.city
        if h.kind == "fish":
            self.p.show(self.win.fish.fish, h.id, *self.view.center)
        elif c.picking and h.kind != "line":  # an end of the journey was being looked for
            self.close_for_end()
            c.set_end(c.picking, h.lat, h.lon, h.title)
            if move:
                self.view.go(h.lat, h.lon, max(self.view.zoom, 14))
        elif h.kind == "mine":
            self.p.show(self.win.places.page, h.id, move)
        elif h.kind == "water":
            self.p.show(self.win.fish.water, h.id, move)
        elif h.kind == "line":
            c.open_line(h.store, h.id)
        elif h.kind == "stop":
            self.p.show(c.stop, h.store, h.id, move)
        elif h.kind == "place":
            self.p.show(c.place, h.store, h.id, move)
        else:
            c.point(h.lat, h.lon, None if h.kind == "spot" else h.title, h.sub if h.kind == "found" else None, move=move and h.kind != "found")
            if h.kind == "found" and move:
                self.view.fit(h.id, 17)

    def close_for_end(self):
        """The search is done with; the page below it is drawn by who called."""
        i = self.p.find(self.page)
        del self.p.pages[max(1, i):]
        self.reset()


class TrekFinder(Finder):
    HINT = ("Mountain, village or coordinates", "Dağ, köy ya da koordinat")

    def __init__(self, win, panel, trek_):
        super().__init__(win, panel)
        self.trek, self.quiet = trek_, (trek_._point,)

    def clean(self):
        self.trek.drawing = False
        self.view.set_mark()
        self.trek.draw()

    def _local_list(self):
        super()._local_list()
        if not self.hits and self.net is None and not self.asking:
            self.p.add(note(tr("Place search needs a connection.", "Yer araması bağlantı ister.") if self.win.settings["offline"] else
                            tr("Press Enter to search OpenStreetMap.", "OpenStreetMap'te aramak için Enter'a basın.")))

    def go(self, h, move):
        self.trek.point(h.lat, h.lon, None if h.kind == "spot" else h.title, move=move and h.kind == "spot")
        if h.kind == "found" and move:
            self.view.fit(h.id, 15)


class Pins:
    """Draws the results of the shown mode's finder over everything else on the map, and answers the pointer."""
    W, H = 10, 32  # half a pin's width, and its height
    GAP = 8  # pixels between two dots
    MOST = 12  # pins; the results after them are dots, so that the map stays readable

    def __init__(self, win):
        self.win, self.view = win, win.view
        self.key, self.laid, self.texts = None, [], {}

    @property
    def level(self):
        return self.win.finder.level

    def _layout(self):
        """[(hit, x, y, is a pin or None: hidden, label and its side)] in pixels of the world, so that nothing jumps while the map is moved. The better
        results get the room: what would cover them is a dot, dots that would touch show only the better one until zooming in parts them, and a label is only written where nothing else is."""
        f, w = self.win.finder, self.view.world
        hits, level = f.marked(), f.level
        key = w, level, *map(id, hits)
        if key == self.key:
            return self.laid
        self.key, out, grid = key, [], {}

        def free(box):
            cells = [(i, j) for i in range(int(box[0] // 64), int(box[2] // 64) + 1) for j in range(int(box[1] // 64), int(box[3] // 64) + 1)]
            if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for c in cells for b in grid.get(c, ())):
                return False
            for c in cells:
                grid.setdefault(c, []).append(box)
            return True
        for n, h in enumerate(hits):
            x, y = geo.mx(h.lon) * w, geo.my(h.lat) * w
            out.append([h, x, y, level == 2 and n < self.MOST and free((x - self.W - 1, y - self.H - 2, x + self.W + 1, y + 2)), None])
        for o in out:
            if o[3]:
                tw, th = self._text(o[0].title).get_pixel_size()
                x, y = o[1], o[2] - 20
                for side in (1, -1):
                    a = x + side * (self.W + 5) - (tw if side < 0 else 0)
                    if free((a - 3, y - th / 2 - 1, a + tw + 3, y + th / 2 + 1)):
                        o[4] = side
                        break
        near = {}
        for o in out:
            if o[3]:
                continue
            i, j = int(o[1] // self.GAP), int(o[2] // self.GAP)
            if any((o[1] - x) ** 2 + (o[2] - y) ** 2 < self.GAP ** 2 for a in (i - 1, i, i + 1) for b in (j - 1, j, j + 1) for x, y in near.get((a, b), ())):
                o[3] = None
            else:
                near.setdefault((i, j), []).append((o[1], o[2]))
        self.laid = out
        return out

    def _text(self, text):
        l = self.texts.get(text)
        if not l:
            if len(self.texts) > 600:
                self.texts.clear()
            l = self.texts[text] = self.view.create_pango_layout(text)
            l.set_font_description(Pango.FontDescription("Sans Bold 9"))
            l.set_ellipsize(Pango.EllipsizeMode.END)
            l.set_height(-1)
            if l.get_pixel_size()[0] > 170:
                l.set_width(170 * Pango.SCALE)
        return l

    def _screen(self):
        """The laid out hits that can be seen, at their place in the widget."""
        w, h, world = self.view.get_width(), self.view.get_height(), self.view.world
        ox, oy = w / 2 - self.view.x * world, h / 2 - self.view.y * world
        return [(hit, x + ox, y + oy, pin, side) for hit, x, y, pin, side in self._layout() if -200 < x + ox < w + 200 and -10 < y + oy < h + 40]

    def draw(self, s, w, h):
        if not self.level:
            return
        lit, seen = self.win.finder.lit, self._screen()
        dark = self.view.tiles.dark
        ring = 0x101214 if dark else 0xFFFFFF
        for hit, x, y, pin, _ in reversed(seen):
            if pin is False and hit is not lit:
                self.view._disc(s, x, y, 3.6, ring)
                self.view._disc(s, x, y, 2.8, hit.color)
        for hit, x, y, pin, side in seen:
            if side and hit is not lit:
                self._label(s, hit.title, x, y, side, dark)
        for hit, x, y, pin, _ in sorted(seen, key=lambda o: o[2]):  # the southern ones stand in front
            if pin and hit is not lit:
                self.view.pin(s, x, y, hit.color)
        for hit, x, y, *_ in seen:
            if hit is lit:
                self._label(s, hit.title, x, y, 1 if x < w * 0.7 else -1, dark, True)
                self.view.pin(s, x, y, hit.color, 1.3)

    def _label(self, s, text, x, y, side, dark, big=False):
        l = self._text(text)
        w, h = l.get_pixel_size()
        k = 1.3 if big else 1
        x, y = x + side * (self.W * k + 5) - (w if side < 0 else 0), y - 20 * k
        r = rect(x - 4, y - h / 2 - 1, w + 8, h + 2)
        rr = Gsk.RoundedRect()
        rr.init_from_rect(r, 5)
        s.push_rounded_clip(rr)
        s.append_color(rgba(0x101214 if dark else 0xFFFFFF, 0.95 if big else 0.8), r)
        s.pop()
        s.save()
        s.translate(Graphene.Point().init(x, y - h / 2))
        s.append_layout(l, rgba(0xF0F0F0 if dark else 0x1E2328))
        s.restore()

    def _at(self, sx, sy):
        if sx is None or not self.level:
            return None
        best, bd = None, 1e9
        for hit, x, y, pin, side in self._screen():
            if pin is None:
                continue
            if pin and abs(sx - x) <= self.W + 1 and -self.H - 2 <= sy - y <= 3:
                d = abs(sx - x) / 100  # a pin before the dots around it
            elif (d := (sx - x) ** 2 + (sy - y) ** 2) > 81:
                continue
            if d < bd:
                best, bd = hit, d
        return best

    def tap(self, x, y):
        h = self._at(x, y)
        if h:
            self.win.finder.open(h, False)
        return bool(h)

    on = False

    def hover(self, x, y):
        """Whether the pointer is on a result."""
        h = self._at(x, y)
        if h or self.on:
            self.win.finder.light(h)
            self.view.set_cursor_from_name("pointer" if h else None)
        self.on = bool(h)
        return self.on
