"""Fishing mode: the sea by its depth, the waters with their fish on the map, and the pages about them."""
from math import floor
import time

from gi.repository import Graphene, Gsk, Gtk, Pango

from . import depth, fishing, geo, style, wiki
from .advicepage import AdvicePage
from .fishart import Months, Plate, score, shut
from .fishing import both
from .lang import tr
from .mapview import rect, rgba
from .myplaces import draw_icon
from .widgets import bg, button, detail, dot, label, note, row, section

SEA, LAKE, SPOT = 0x1E6FB8, 0x2E9E8F, 0xE07B2E
COLORS = {"sea": SEA, "lake": LAKE, "spot": SPOT}
# from which zoom there are icons, and names with them
FROM = {"sea": (4.5, 4.5), "lake": (6.5, 8.5), "spot": (8.5, 10.5)}
STEP = 118  # pixels between the depth numbers
BANDS = ("0", "5", "10", "20", "50", "100", "200", "500", "1000")


class FishMode:
    """[win].fish: a toggle next to the map's details; draws and answers clicks like a plugin."""

    def __init__(self, win):
        self.win, self.view, self.texts, self.numbers = win, win.view, {}, {}
        self.g = fishing.guide()
        self.wiki, self.advice = wiki.Wiki(self), AdvicePage(self)
        self.on = win.settings["fishing"] and self.g is not None
        self.legend = self._legend()
        win.over.add_overlay(self.legend)
        self.toggle = detail(tr("Fishing", "Balık modu"), tr("Depth of the sea and the lakes, which fish are found where now, and where to go this week", "Denizin ve göllerin derinliği; nerede şu an hangi balık bulunur, bu hafta nereye gidilir"), self.on, self._set)
        self.toggle.set_visible(self.g is not None)
        win.details.append(self.toggle)
        self.view.extras.append(self)
        self._apply()

    @property
    def active(self):
        return self.on and not self.win.trekking

    def _set(self, on):
        self.on = self.win.settings["fishing"] = on
        self._apply()
        self.win._layers()
        if self.active:
            self.win.split.set_show_sidebar(True)
            self.win.panel.show(self.home)
        elif self.win.panel.pages[-1][0] in (self.home, self.water, self.sea, self.fish, self.advice.page, self.wiki.index, self.wiki.group, self.wiki.article):
            self.win.panel.home(self.win.city.home)

    def _apply(self):
        self.win.tiles.fishing = self.on
        self.legend.set_visible(self.active)
        self.win.tiles.redraw_city()
        if self.on:
            bg(depth.load, lambda *_: self.view.queue_draw())
            self.advice.tick()
        self.view.queue_draw()

    def mode_changed(self):
        self.legend.set_visible(self.active)

    def _legend(self):
        """The bands' colours with the depths where they begin."""
        class Legend(Gtk.Widget):
            __gtype_name__ = "PlainMapDepths"

            def do_snapshot(w, s):
                cw, h = w.get_width() / 9, w.get_height()
                ink = w.get_color()
                for i, c in enumerate(style.sea(self.win.tiles.dark)):
                    x0, x1 = floor(i * cw), floor((i + 1) * cw)
                    s.append_color(rgba(c), rect(x0, 0, x1 - x0, 7))
                    l = w.create_pango_layout(BANDS[i] + (" m" if i == 8 else ""))
                    l.set_font_description(Pango.FontDescription("Sans 7"))
                    s.save()
                    s.translate(Graphene.Point().init(x0 + 1, h - 13))
                    s.append_layout(l, ink)
                    s.restore()
        w = Legend(css_classes=["depths"], halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=26, can_target=False)
        w.set_size_request(286, 31)
        return w

    # ---------------------------------------------------------------- on the map
    def _text(self, t, font="Sans Medium 8.5"):
        l = self.texts.get((t, font))
        if not l:
            l = self.texts[t, font] = self.view.create_pango_layout(t)
            l.set_font_description(Pango.FontDescription(font))
        return l

    def _laid(self):
        """[(water, x, y, radius, whole or a dot, label)] in the widget; the seas and the larger lakes get the room."""
        z, w, h, boxes, out = self.view.zoom, self.view.get_width(), self.view.get_height(), [], []

        def free(b):
            if any(b[0] < o[2] and b[2] > o[0] and b[1] < o[3] and b[3] > o[1] for o in boxes):
                return False
            boxes.append(b)
            return True
        # laid out in the world's pixels, so all of them count, seen or not: nothing changes while the map is moved
        world = self.view.world
        ox, oy = w / 2 - self.view.x * world, h / 2 - self.view.y * world
        for x in sorted(self.g.waters, key=lambda x: (x.kind != "sea", x.kind != "lake", -(x.bounds[2] - x.bounds[0]) if x.bounds else 0)):
            icons, names = FROM[x.kind]
            if z < icons or x.kind == "sea" and z > 12:
                continue
            px, py, r = geo.mx(x.lon) * world, geo.my(x.lat) * world, 9.5 if x.kind == "sea" else 8.5
            on, text = free((px - r, py - r, px + r, py + r)), None
            if on and z >= names:
                tw, th = self._text(x.name).get_pixel_size()
                if free((px - tw / 2 - 4, py + r + 2, px + tw / 2 + 4, py + r + 5 + th)):
                    text = x.name
            if -90 < px + ox < w + 90 and -30 < py + oy < h + 20:
                out.append((x, px + ox, py + oy, r, on, text))
        return out

    def draw(self, s, w, h):
        if not self.active:
            return
        self._depths(s, w, h)
        dark = self.view.tiles.dark
        for x, px, py, r, on, text in reversed(self._laid()):
            if not on:
                self.view._disc(s, px, py, 4, 0xFFFFFF)
                self.view._disc(s, px, py, 3, COLORS[x.kind])
                continue
            draw_icon(s, px, py, r, "fish", COLORS[x.kind], 1.5)
            if text:
                l = self._text(text)
                tw, th = l.get_pixel_size()
                q = rect(floor(px - tw / 2) - 4, floor(py + r) + 4, tw + 8, th + 1)
                rr = Gsk.RoundedRect()
                rr.init_from_rect(q, 5)
                s.push_rounded_clip(rr)
                s.append_color(rgba(0x101214 if dark else 0xFFFFFF, 0.72), q)
                s.pop()
                s.save()
                s.translate(Graphene.Point().init(floor(px - tw / 2), floor(py + r) + 4))
                s.append_layout(l, rgba(0xF0F0F0 if dark else 0x1E2328))
                s.restore()

    def _depths(self, s, w, h):
        """Numbers on a grid that stays with the map, only where it is water for certain."""
        z = floor(self.view.zoom * 2) / 2
        if z < 8 or not depth._state:
            return
        if self.numbers.get("z") != z:
            self.numbers = {"z": z}
        step = STEP / (256 * 2 ** z)
        x0, y0 = self.view.x - w / 2 / self.view.world, self.view.y - h / 2 / self.view.world
        x1, y1 = self.view.x + w / 2 / self.view.world, self.view.y + h / 2 / self.view.world
        ink = rgba(0xFFFFFF, 0.72) if self.view.tiles.dark else rgba(0x0B3A5C, 0.85)
        ink_deep = rgba(0xFFFFFF, 0.8)
        for j in range(floor(y0 / step), floor(y1 / step) + 1):
            for i in range(floor(x0 / step), floor(x1 / step) + 2):
                if (i, j) not in self.numbers:
                    x, y = (i + (0.5 if j & 1 else 0)) * step, (j + 0.5) * step
                    la, lo = geo.lat(y), geo.lon(x)
                    m = depth.lake(la, lo) if z >= 11 and self.g.lake(la, lo) else depth.at(la, lo) if depth.open_sea(la, lo, 3) else None
                    self.numbers[i, j] = (x, y, m) if m and m >= 1 else None
                if q := self.numbers[i, j]:
                    m = q[2]
                    l = self._text(f"{m:.0f}", "Sans 7.5")
                    x, y = self.view.to_screen(q[0], q[1])
                    tw, th = l.get_pixel_size()
                    s.save()
                    s.translate(Graphene.Point().init(floor(x - tw / 2), floor(y - th / 2)))
                    s.append_layout(l, ink_deep if m >= 100 else ink)
                    s.restore()

    def _at(self, sx, sy):
        if sx is None or not self.active:
            return None
        return next((x for x, px, py, r, on, text in self._laid() if (px - sx) ** 2 + (py - sy) ** 2 < (r + 3 if on else 7) ** 2
                     or text and 0 < sy - py - r < 20 and abs(sx - px) < self._text(text).get_pixel_size()[0] / 2 + 4), None)

    def _wet(self, sx, sy):
        """Whether the map shows sea here: the pixels around the point have the colours of the depths. None: there is no tile yet."""
        c = {tuple(v.to_bytes(3, "big")) for v in style.sea(self.view.tiles.dark)}
        for px in self.view.pixels(sx, sy, 3):
            if px and any(p in c for p in px):
                return True
            if px:
                return False
        return None

    def tap(self, sx, sy):
        if not self.active or self.win.city.picking:
            return False
        if self.win.places._at(sx, sy):
            return False  # it opens that
        if w := self._at(sx, sy):
            self.show(w)
            return True
        lat, lon = self.view.at(sx, sy)
        if w := self.g.lake(lat, lon):
            self.show(w, at=(lat, lon))
            return True
        wet = self._wet(sx, sy)
        if depth.at(lat, lon) and (depth.open_sea(lat, lon) if wet is None else wet) and self.g.sea(lat, lon):
            self.win.split.set_show_sidebar(True)
            self._replace(self.sea, lat, lon)
            return True
        return False

    pointed = False

    def hover(self, x, y):
        p = bool(self._at(x, y))
        if p != self.pointed:
            self.pointed = p
            self.view.set_cursor_from_name("pointer" if p else None)

    # ---------------------------------------------------------------- pages
    def _replace(self, page, *args):
        """Clicking from water to water doesn't pile up pages."""
        p = self.win.panel
        (p.replace if p.pages[-1][0] in (self.sea, self.water) else p.show)(page, *args)

    def show(self, w, move=False, at=None):
        self.win.split.set_show_sidebar(True)
        self._replace(self.water, w, move, at)

    def _sources(self, *more):
        return note(" ".join((*more, tr("Which fish live where, months, percentages, gear, tips and how baits are hooked: general knowledge, not a survey; how the fish live and what they eat after FishBase and Wikipedia. Sizes, limits and closed seasons: amateur fishing communiqué 6/2 (2024/21, 2026/26), shortened. Check the current communiqué and local bans before fishing. Lake depths are estimates. The fish are drawings: don't rely on them alone to tell venomous or protected species.",
                                       "Hangi balığın nerede olduğu, aylar, yüzdeler, takım, tüyolar ve yem takma anlatımları genel bilgidir, ölçüm değildir; davranış ve beslenme FishBase ve Vikipedi'den derlendi. Boy, limit ve yasak dönemleri 6/2 numaralı (2024/21, 2026/26) amatör balıkçılık tebliğinden kısaltılmıştır. Avlanmadan önce güncel tebliğe ve yerel yasaklara bakın. Göl derinlikleri tahmindir. Balık görselleri çizimdir: zehirli ya da korunan türleri ayırırken yalnızca onlara güvenmeyin."))), "sub")

    @staticmethod
    def _not_for_navigation():
        return tr(f"Depths: {depth.SOURCE}, about 115 m apart near the cities and 460 m elsewhere; not for navigation.",
                  f"Derinlikler: {depth.SOURCE}, şehirlerin yakınında yaklaşık 115 m, başka yerlerde 460 m aralıklı; seyir için kullanılmaz.")

    def nearby(self, la, lo):
        """The waters advice is given for: those close enough to go to."""
        return [w for w in self.g.waters if w.kind != "sea" and geo.dist(la, lo, w.lat, w.lon) < 150_000] or sorted((w for w in self.g.waters if w.kind != "sea"), key=lambda w: geo.dist(la, lo, w.lat, w.lon))[:25]

    def _fish_row(self, f, n, lat, lon, m=None):
        """[n]: how likely it is; [m]: the depth it is judged for."""
        shut_, off = f.closed_now(lat, lon), f.fits(m) < .6
        if shut_:
            words = [] if f.forbidden else [tr("closed: ", "yasak: ") + f.season_text(lat, lon)]
        elif off:
            words = [(tr("too shallow here", "burası sığ") if m < f.range[0] else tr("too deep here", "burası derin")) + f" ({f.deep.replace('-', '–')} m)"]
        else:
            words = [tr("best: ", "en iyi: ") + f.best_text()] if f.best else []
        words += [f"min {f.size}"] if f.size else []
        words += [f.most_text()] if f.most and not f.forbidden else []
        return row(f.both, " · ".join(words) or f.latin, Plate(f.id, 88), shut() if shut_ else score(n), lambda: self.win.panel.show(self.fish, f, lat, lon, m), sub_lines=4, wrap=True)

    def _list(self, w, lat, lon, m=None):
        """A water's fish, what is found now first."""
        p, l = self.win.panel, self.g.listed(w, lat, lon, m)
        if not l:
            return p.add(note(tr("No fish to go for here.", "Burada avlanacak balık yok.")))
        p.add(note(tr("The percentage is an estimate for today: how good it is compared with the fish's own best time" + (", at this depth." if m else "."),
                      "Yüzde bugün için bir tahmindir: balığın kendi en iyi zamanına göre" + (" ve bu derinlikte" if m else "") + " ne kadar bulunduğunu gösterir."), "sub"))
        free = [x for x in l if not x[0].closed_now(lat, lon)]
        for name, g in ((tr("Found now", "Şu an bulunur"), [x for x in free if x[1] >= 45]), (tr("Few now", "Şu an az bulunur"), [x for x in free if 20 <= x[1] < 45]),
                        (tr("Not the time or place", "Şu an zamanı ya da yeri değil"), [x for x in free if x[1] < 20]), (tr("Closed season or forbidden", "Av yasağında"), [x for x in l if x not in free])):
            if g:
                p.add(section(f"{name} ({len(g)})"), *(self._fish_row(f, n, lat, lon, m) for f, n in g))

    def home(self):
        p = self.win.panel
        p.head(tr("Fishing", "Balık modu"), tr("Click the sea, a lake or a fish icon", "Denize, bir göle ya da balık ikonuna tıklayın"))
        self.view.overlay()
        self.view.set_mark()
        p.fill(self.advice.link())
        p.add(row(tr("Fishing guide", "Balıkçılık rehberi"), tr(f"{len(self.g.fish)} fish and {len(self.g.wiki)} articles: baits and how to hook them, lures, rigs, skills", f"{len(self.g.fish)} balık, {len(self.g.wiki)} madde: yemler ve nasıl takıldıkları, yapay yemler, takımlar, teknikler"),
                  Gtk.Image(icon_name="accessories-dictionary-symbolic"), None, lambda: p.show(self.wiki.index)))
        la, lo = self.view.center
        near = sorted(self.g.waters, key=lambda w: geo.dist(la, lo, w.lat, w.lon))
        for kind, n, title in (("sea", 4, tr("Seas", "Denizler")), ("spot", 6, tr("Spots, nearest first", "Meralar, en yakından")), ("lake", 6, tr("Lakes, nearest first", "Göller, en yakından"))):
            l = [w for w in near if w.kind == kind]
            p.add(section(f"{title} ({len(l)})"), *(self._water_row(w, la, lo) for w in l[:n]))
            if len(l) > n:
                more = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                b = button(tr(f"{len(l) - n} more…", f"{len(l) - n} tane daha…"), css=("flat",))

                def show(b, more=more, l=l[n:]):
                    b.set_visible(False)
                    for w in l:
                        more.append(self._water_row(w, la, lo))
                b.connect("clicked", show)
                p.add(b, more)
        here = [(f, n) for f, n in self.g.ranked(self.g.fish, la, lo) if n >= 70 and not f.closed_now(la, lo)]
        p.add(section(tr(f"At their best now ({len(here)})", f"Şu an en iyi zamanı olanlar ({len(here)})")), *(self._fish_row(f, n, la, lo) for f, n in here))
        p.add(self._sources(self._not_for_navigation()))

    def _water_row(self, w, la, lo):
        l = [f.name.split(" (")[0] for f, _ in self.g.listed(w) if not f.closed_now(w.lat, w.lon)]
        return row(w.name, ", ".join(l[:4]) + ("…" if len(l) > 4 else "") if l else w.sort, dot(COLORS[w.kind]), None if w.kind == "sea" else label(geo.fmt(geo.dist(la, lo, w.lat, w.lon)), "sub"), lambda: self.win.panel.show(self.water, w, True))

    def _about(self, w):
        if x := both(w.about):
            self.win.panel.add(note(x))

    def _rules(self, w):
        if x := both(w.rules):
            self.win.panel.add(section(tr("Rules here", "Buradaki kurallar")), note("⚠ " + x, "warn"))

    def water(self, w, move=False, at=None):
        """[at]: where in a lake was clicked, (lat, lon)."""
        p, (lat, lon) = self.win.panel, at or (w.lat, w.lon)
        m = depth.lake(lat, lon) if at else depth.at(lat, lon) if w.kind == "spot" else None
        if not at and m and m < 2:
            m = None  # the grid is too coarse for the shoreline itself
        p.head(w.name, " · ".join(x for x in (w.sort, tr(f"about {depth.fmt(m)} deep here", f"burada yaklaşık {depth.fmt(m)} derin") if m else "", w.deepest) if x), dot(COLORS[w.kind], 14))
        self.view.overlay()
        self.view.set_mark(*((lat, lon) if at or w.kind == "spot" else ()))
        if move:
            p.pages[-1][1] = (w, False, at)
            if w.kind == "spot":
                self.view.go(w.lat, w.lon, max(self.view.zoom, 13))
            else:
                self.view.fit(w.bounds or w.box, 13)
        p.fill(self.win.city._actions(lat, lon, w.name) if at or w.kind == "spot" else None, self.win.places.card(lat, lon) if at or w.kind == "spot" else None)
        self._about(w)
        p.add(*self.advice.of(w))
        if at and m and not depth.measured(lat, lon):
            p.add(note(tr("The lake's depth is an estimate from its shape and its known greatest depth.", "Göl derinliği, gölün biçiminden ve bilinen en derin yerinden hesaplanan bir tahmindir."), "sub"))
        self._list(w, lat, lon, m if at else None)
        self._rules(w)
        p.add(self._sources())

    def sea(self, lat, lon):
        p, w, m = self.win.panel, self.g.sea(lat, lon), depth.at(lat, lon)
        p.head(w.name, f"{lat:.5f}, {lon:.5f}", dot(SEA, 14))
        self.view.overlay()
        self.view.set_mark(lat, lon)
        p.fill(label(tr(f"About {depth.fmt(m)} deep", f"Derinlik yaklaşık {depth.fmt(m)}") if m else "", "big", margin_top=8),
               self.win.city._actions(lat, lon, w.name), self.win.places.card(lat, lon))
        self._about(w)
        near = [x for x in sorted((x for x in self.g.waters if x.kind == "spot"), key=lambda x: geo.dist(lat, lon, x.lat, x.lon))[:3] if geo.dist(lat, lon, x.lat, x.lon) < 15_000]
        if near:
            p.add(section(tr("Spots close by", "Yakındaki meralar")), *(self._water_row(x, lat, lon) for x in near))
        self._list(w, lat, lon, m)
        self._rules(w)
        p.add(self._sources(self._not_for_navigation()))

    def fish(self, f, lat, lon, m=None):
        """[m]: the depth of the place it was opened for."""
        p, month = self.win.panel, time.localtime().tm_mon
        p.head(f.both, f.latin)
        self.view.set_mark()
        closed, near, look, n = f.closed_now(lat, lon), self.g.around(lat, lon), fishing.look(f.id), 0
        n = f.now(near, m)
        l = note("⛔ " + (tr("Catching it is forbidden all year. Put it back at once.", "Avlanması tüm yıl yasaktır. Yakalanırsa hemen bırakın.") if f.forbidden else tr("Closed season now: it may not be kept.", "Şu an av yasağında: alıkonulamaz.")), "warn") if closed else None
        if l:
            l.set_margin_top(6)
        h = Gtk.Box(spacing=8, margin_top=12)
        h.append(label(tr("Found through the year", "Yıl içinde bulunma durumu"), "section", hexpand=True))
        h.append(shut() if closed else score(n, True))
        p.fill(self.wiki.path("fish", f.name.split(" (")[0]), l, *self.wiki.drawing(f.id), note(look.note, "sub") if look else None, h,
               Months([f.chance((15, i), near) for i in range(1, 13)], [f.closed_now(lat, lon, (15, i)) for i in range(1, 13)], month))
        if f.swing:
            p.add(note(tr(f"Changes a lot from year to year: between 2014 and 2025 the best year brought {f.swing} times as much to İstanbul's fish market as the worst.",
                          f"Yıldan yıla çok değişir: 2014–2025 arasında İstanbul balık haline en iyi yılda en kötü yılın {f.swing} katı geldi."), "sub"))
        if not closed and f.fits(m) < .6:
            p.add(note(tr(f"The month is counted together with the depth you clicked ({depth.fmt(m)}), which does not suit it.", f"Yüzdede tıkladığınız yerin derinliği de ({depth.fmt(m)}) hesaba katıldı; bu balık için uygun değil."), "sub"))
        for value, name in ((f.size and tr(f"At least {f.size}", f"En az {f.size}"), tr("Size limit", "Boy sınırı")), (not f.forbidden and f.most and f.most_text().capitalize(), tr("Daily limit", "Günlük limit")),
                            (f.season_text(lat, lon) + ("" if f.forbidden or not f.season(lat, lon) else tr(" · closed now", " · şu anda yasak") if closed else tr(" · open now", " · şu anda serbest")), tr("Closed season (here)", "Av yasağı (burada)") if f.closed == "cyp" else tr("Closed season", "Av yasağı")),
                            (look and tr(f"{look.usual} cm, at most about {look.most} cm", f"{look.usual} cm, en çok yaklaşık {look.most} cm"), tr("Usual length", "Olağan boyu")),
                            (f.best_text(), tr("Best months", "En iyi aylar")), (f.deep and f"{f.deep.replace('-', '–')} m", tr("Depth it is found at", "Bulunduğu derinlik"))):
            if value:
                p.add(row(value, name))
        sought, parts = both(f.bait) != "—", []

        def part(title, short, *body):
            w = section(title)
            parts.append((short, w))
            p.add(w, *body)
        part(tr("How it lives", "Davranışı"), tr("Life", "Davranış"), self.wiki.text(both(f.life)))
        if sought:
            part(tr("Bait and lures", "Yem ve yapay yem"), tr("Bait", "Yem"), self.wiki.text(both(f.bait)), self.wiki.cards(fishing.links(both(f.bait))))
            part(tr("Why these baits", "Neden bu yemler?"), tr("Why", "Neden"), self.wiki.text(both(f.why)))
            if f.hook:
                part(tr("Putting the bait on", "Yem nasıl takılır?"), tr("Hooking", "Takma"), *self.wiki.hooking(f))
            part(tr("Catching it", "Avlanması"), tr("Catching", "Av"), label(tr("Gear", "Takım"), "sub"), self.wiki.text(both(f.gear)), label(tr("How", "Nasıl"), "sub", margin_top=6), self.wiki.text(both(f.how)))
        else:
            part(tr("What it eats", "Ne yer?"), tr("Food", "Beslenme"), self.wiki.text(both(f.why)))
            part(tr("Beware", "Dikkat"), tr("Beware", "Dikkat"), self.wiki.text(both(f.how)))
        part(tr("Tips", "Tüyolar"), tr("Tips", "Tüyolar"), *self.wiki.steps(both(f.tips).split(" • "), False))
        l = self.g.where(f, lat, lon)
        if l:
            part(tr(f"Where it is found ({len(l)})", f"Bulunduğu yerler ({len(l)})"), tr("Where", "Nerede"), *(self._water_row(w, lat, lon) for w in l[:14]))
        p.contents(parts)
        p.add(self._sources())
