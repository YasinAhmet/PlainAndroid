"""The trekking mode's pages: trails (drawn or imported), their elevation, and offline areas."""
import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import download, geo, lang, style, tiles, trek
from .lang import tr
from .mapview import Dot, Line
from .widgets import bar, bg, button, dot, label, note, row, section, spinner

COLORS = (0xE8A447, 0xE53935, 0xD81B60, 0x8E24AA, 0x1E88E5, 0x00897B, 0x43A047, 0xFFFFFF)
MOST_TILES = 60_000


def length(m):
    return f"{m / 1000:.1f} km" if m >= 995 else f"{round(m)} m"


def hours(s):
    m = round(s / 60)
    return tr(f"{m // 60} h {m % 60:02d} min", f"{m // 60} sa {m % 60:02d} dk") if m >= 60 else tr(f"{m} min", f"{m} dk")


class TrekPanel:
    def __init__(self, win, panel):
        self.win, self.p, self.view = win, panel, win.view
        self.trails = trek.load_trails()
        self.open = None  # the trail whose page is shown
        self.drawing = False
        self.busy = 0  # legs being asked for
        self.cards = {}  # offline areas shown: id → (bar, label)

    # ---------------------------------------------------------------- drawing on the map
    def draw(self, spot=None):
        """All shown trails, the open one on top. [spot]: the place pointed at in the diagram."""
        lines = [Line(t.parts(), t.color, 3, alpha=0.75) for t in self.trails if t.shown and t is not self.open]
        dots = []
        t = self.open
        if t:
            lines.append(Line(t.parts(), t.color, 4.5))
            if self.drawing:
                dots = [Dot(q[0], q[1], t.color, 5.5, 0x101214, str(i + 1) if len(t.points) < 40 else None) for i, q in enumerate(t.points)]
            elif t.segs:
                a, b = t.segs[0][0], t.segs[-1][-1]
                dots = [Dot(b[0], b[1], 0xEF5350, 6, 0x101214), Dot(a[0], a[1], 0x66BB6A, 6, 0x101214)]
        self.view.drag_dots = self.drawing
        if spot:
            dots = [*dots, Dot(spot[2], spot[3], 0xFFFFFF, 5, 0x101214)]
        self.view.overlay(lines, dots)
        self.win.profile.set(trek.profile(t.segs) if t else []) if not spot and self.win.trekking else None
        self.win.show_profile(bool(t and t.segs and len(self.win.profile.pts) > 1))

    # ---------------------------------------------------------------- first page
    def home(self):
        p = self.p
        self.open, self.drawing = None, False
        self.view.set_mark()
        self.draw()
        p._clear(p.top)
        self._home()

    def _home(self):
        p = self.p
        p.token += 1
        p.fill(bar(button(tr("New trail", "Yeni rota"), self.new, "document-edit-symbolic", css=("suggested-action",)),
                   button(tr("Import…", "İçe aktar…"), self.import_, "document-open-symbolic", tip=tr("GPX, KML or KMZ", "GPX, KML ya da KMZ")),
                   button(tr("Offline areas", "Çevrimdışı alanlar"), lambda: p.show(self.areas), "folder-download-symbolic")))
        p.add(section(tr("Trails", "Rotalar")))
        for t in reversed(self.trails):
            l, up, *_ = trek.stats(t.segs)
            eye = Gtk.ToggleButton(icon_name="view-reveal-symbolic" if t.shown else "view-conceal-symbolic", active=t.shown, css_classes=["flat", "circular"], tooltip_text=tr("Show on the map", "Haritada göster"))

            def toggled(b, t=t):
                t.shown = b.get_active()
                b.set_icon_name("view-reveal-symbolic" if t.shown else "view-conceal-symbolic")
                t.save()
                self.draw()
            eye.connect("toggled", toggled)
            p.add(row(t.name, f"{length(l)}" + (f" · ↑ {round(up)} m" if up else ""), dot(t.color, 13), eye, lambda t=t: p.show(self.trail, t, True)))
        if not self.trails:
            p.add(note(tr("Draw a trail by clicking the map: it follows the paths between your clicks. Or import a GPX, KML or KMZ file.",
                          "Haritaya tıklayarak rota çizin: tıklamalarınızın arasında patikaları izler. Ya da GPX, KML veya KMZ dosyası açın.")))
        p.add(section(tr("Here", "Burada")))
        self.here = note("")
        p.add(self.here)
        self.moved()

    def moved(self):
        """Daylight at the middle of the map."""
        if not self.p.pages or self.p.pages[-1][0] != self.home or not hasattr(self, "here"):
            return
        s = trek.sun(*self.view.center)
        self.here.set_label(tr(f"Sunrise {s[0]:%H:%M} · sunset {s[1]:%H:%M}", f"Gün doğumu {s[0]:%H:%M} · gün batımı {s[1]:%H:%M}") if s else "")

    # ---------------------------------------------------------------- any point
    def tapped(self, lat, lon):
        if self.drawing:
            return self.append(lat, lon)
        # a trail that was clicked opens
        m = self.view.meters_per_px() * 9
        for t in reversed(self.trails):
            if t.shown and t is not self.open and any(geo.dist(lat, lon, q[0], q[1]) < m + 15 for s in t.segs for q in s):
                return self.p.show(self.trail, t)
        self.point(lat, lon)

    def point(self, lat, lon, name=None, move=False):
        if self.p.pages[-1][0] == self._point:
            self.p.replace(self._point, lat, lon, name)
        else:
            self.p.show(self._point, lat, lon, name)
        if move:
            self.view.go(lat, lon, max(self.view.zoom, 14))

    def _point(self, lat, lon, name):
        p = self.p
        p.head(name or tr("This place", "Bu nokta"), f"{lat:.5f}, {lon:.5f} · {geo.plus_code(lat, lon)}")
        self.open, self.drawing = None, False
        self.draw()
        self.view.set_mark(lat, lon)

        def copy():
            Gdk.Display.get_default().get_clipboard().set(f"{lat:.6f}, {lon:.6f}")
            self.win.toast(tr("Coordinates copied", "Koordinatlar kopyalandı"))
        p.fill(bar(button(tr("Start a trail here", "Buradan rota başlat"), lambda: self.new((lat, lon)), "document-edit-symbolic"),
                   button(icon="edit-copy-symbolic", tip=tr("Copy coordinates", "Koordinatları kopyala"), on_click=copy),
                   self.win.places.button(lat, lon, name)), self.win.places.card(lat, lon))
        e = label("…", "big")
        p.add(section(tr("Elevation", "Yükseklik")), e)
        t = p.token
        bg(lambda: self.win.dem.at(lat, lon), lambda r, err: t == p.token and e.set_label(f"{round(r)} m" if r is not None else tr("Unknown without a connection", "Bağlantı olmadan bilinmiyor")))
        if s := trek.sun(lat, lon):
            p.add(section(tr("Daylight today", "Bugün gün ışığı")), label(f"{s[0]:%H:%M} – {s[1]:%H:%M}", "big"))

    # ---------------------------------------------------------------- a trail
    def trail(self, t, fit=False):
        p = self.p
        self.open, self.drawing = t, False
        self.view.set_mark()
        self.draw()
        if fit and p.pages[-1][1][-1:] == (True,):
            p.pages[-1][1] = (t,)
            if b := t.box():
                self.view.fit(b, 16)
        p.head(t.name, None, dot(t.color, 14))
        e = Adw.EntryRow(title=tr("Name", "Ad"), text=t.name, show_apply_button=True)

        def rename(*_):
            t.name = e.get_text().strip() or t.name
            t.save()
            p.again()
        e.connect("apply", rename)
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], margin_top=8)
        box.append(e)
        colors = Gtk.Box(spacing=2, margin_top=6)
        for c in COLORS:
            b = Gtk.Button(child=dot(c, 16), css_classes=["flat", "circular"], tooltip_text=tr("Colour", "Renk"))
            b.connect("clicked", lambda *_, c=c: (setattr(t, "color", c), t.save(), p.again()))
            colors.append(b)
        p.fill(*self._stats(t),
               bar(button(tr("Edit", "Düzenle"), lambda: p.show(self.edit, t), "document-edit-symbolic") if t.points or not t.segs else None,
                   button(tr("Take offline…", "Çevrimdışı al…"), lambda: self.new_area(t), "folder-download-symbolic"),
                   button(tr("Save as GPX…", "GPX olarak kaydet…"), lambda: self.export(t), "document-save-symbolic"),
                   button(tr("Zoom to it", "Tamamını göster"), lambda: self.view.fit(t.box(), 16)) if t.box() else None,
                   button(tr("Reverse", "Ters çevir"), lambda: self.reverse(t)),
                   button(icon="user-trash-symbolic", tip=tr("Delete", "Sil"), on_click=lambda: self.delete(t))),
               box, colors)
        if t.segs and any(q[2] is None for s in t.segs for q in s):
            tk = p.token
            wait = spinner(tr("Reading elevations…", "Yükseklikler okunuyor…"))
            p.add(wait)

            def done(r, err):
                if r and any(q[2] is not None for s in r for q in s):
                    if not t.legs:
                        t.segs = r
                        t.save()
                        if tk == p.token and all(q[2] is not None for s in r for q in s):
                            return p.again()
                if tk == p.token:
                    p.body.remove(wait)
                    p.add(note(tr("Some elevations are unknown without a connection.", "Bazı yükseklikler bağlantı olmadan bilinmiyor.")))
            segs = [list(s) for s in t.segs]
            bg(lambda: [trek.with_elevation(self.win.dem, s) for s in segs], done)

    def _stats(self, t):
        l, up, down, lo, hi, secs = trek.stats(t.segs)
        if not l:
            return [note(tr("Nothing drawn yet.", "Henüz çizilmedi."))]
        g = Gtk.Grid(column_spacing=18, row_spacing=6, margin_top=8)
        items = [(tr("Length", "Uzunluk"), length(l)), (tr("Walking time", "Yürüyüş süresi"), hours(secs))]
        if hi is not None:
            items += [(tr("Climb", "Tırmanış"), f"↑ {round(up)} m"), (tr("Descent", "İniş"), f"↓ {round(down)} m"), (tr("Highest", "En yüksek"), f"{round(hi)} m"), (tr("Lowest", "En alçak"), f"{round(lo)} m")]
        for i, (k, v) in enumerate(items):
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            b.append(label(k, "sub"))
            b.append(label(v, "big"))
            g.attach(b, i % 3, i // 3, 1, 1)
        return [g, note(tr("Time without breaks: 5 km/h plus an hour for every 600 m of climb.", "Molasız süre: saatte 5 km, her 600 m tırmanış için bir saat fazla."), "sub")]

    def reverse(self, t):
        t.segs = [s[::-1] for s in reversed(t.segs)]
        t.points, t.legs = t.points[::-1], [l[::-1] for l in reversed(t.legs)]
        t.save()
        self.p.again()

    def delete(self, t):
        d = Adw.AlertDialog(heading=tr("Delete this trail?", "Bu rota silinsin mi?"), body=t.name)
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Delete", "Sil"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_, r):
            if r == "yes":
                t.delete()
                self.trails.remove(t)
                self.p.home(self.home)
        d.connect("response", answer)
        d.present(self.win)

    # ---------------------------------------------------------------- drawing a trail
    def new(self, start=None):
        n = 1 + sum(t.name.startswith(tr("Trail", "Rota")) for t in self.trails)
        t = trek.Trail.new(tr(f"Trail {n}", f"Rota {n}"))
        t.color = COLORS[len(self.trails) % (len(COLORS) - 1)]
        if start:
            t.points = [start]
        self.trails.append(t)
        self.p.home(self.home)
        self.p.show(self.trail, t)
        self.p.show(self.edit, t)

    def edit(self, t):
        p = self.p
        self.open, self.drawing = t, True
        self.view.set_mark()
        self.draw()
        p.head(tr("Draw the trail", "Rotayı çiz"), t.name)
        snap = Adw.SwitchRow(title=tr("Follow paths", "Patikaları izle"), subtitle=tr("Asks brouter.de for the hiking route between two points. Off, or without a connection: straight lines.",
                                                                                 "İki nokta arasındaki yürüyüş yolunu brouter.de'ye sorar. Kapalıyken ya da bağlantı yokken düz çizgi."), active=self.win.settings["snap"])
        snap.connect("notify::active", lambda *_: self.win.settings.__setitem__("snap", snap.get_active()))
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], margin_top=8)
        box.append(snap)
        self.state = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        p.fill(note(tr("Click the map to add points. Drag a point to move it, right-click it to remove it.", "Nokta eklemek için haritaya tıklayın. Noktayı sürükleyerek taşıyın, sağ tıklayarak kaldırın.")),
               box, bar(button(tr("Undo", "Geri al"), self.undo, "edit-undo-symbolic", tip="Ctrl+Z"), button(tr("Done", "Bitti"), p.back, css=("suggested-action",))), self.state)
        self._drawn()

    def _drawn(self, waiting=False):
        """The trail being drawn changed."""
        t = self.open
        self.draw()
        if self.drawing and hasattr(self, "state"):
            self.p._clear(self.state)
            for w in self._stats(t):
                self.state.append(w)
            if self.busy:
                self.state.append(spinner(tr("Finding the path…", "Yol aranıyor…")))
            elif getattr(self, "straight", False):
                self.state.append(note(tr("The last part is a straight line: no path was found, or there is no connection.", "Son parça düz çizgi: yol bulunamadı ya da bağlantı yok."), "warn"))

    def _leg(self, t, i):
        """Asks for the way between points i and i+1; a straight line stands in until it is there."""
        a, b = t.points[i], t.points[i + 1]
        t.legs[i] = [(a[0], a[1], None), (b[0], b[1], None)]
        t.relink()
        snap = self.win.settings["snap"] and not self.win.settings["offline"]
        self.busy += 1

        def done(r, err):
            self.busy -= 1
            if r and i < len(t.legs) and t.points[i] == a and i + 1 < len(t.points) and t.points[i + 1] == b:
                t.legs[i] = r[0]
                self.straight = snap and not r[1]
                t.relink()
                t.save()
            if self.open is t:
                self._drawn()
        bg(lambda: trek.leg(self.win.dem, a, b, snap), done)

    def append(self, lat, lon):
        t = self.open
        t.points.append((lat, lon))
        if len(t.points) > 1:
            t.legs.append([])
            self._leg(t, len(t.points) - 2)
        t.save()
        self._drawn()

    def undo(self):
        t = self.open
        if t and self.drawing and t.points:
            t.points.pop()
            if t.legs:
                t.legs.pop()
            t.relink()
            t.save()
            self._drawn()

    def remove_point(self, i):
        t = self.open
        if i >= len(t.points):
            return
        t.points.pop(i)
        if t.legs:
            if i == 0:
                t.legs.pop(0)
            else:
                t.legs.pop(i - 1)
                if i < len(t.points):  # the two legs around it become one
                    self._leg(t, i - 1)
        t.relink()
        t.save()
        self._drawn()

    def dot_dragged(self, i, lat, lon, end):
        t = self.open
        if not self.drawing or i >= len(t.points):
            return
        if not end:
            self.view.dots[i].x, self.view.dots[i].y = geo.mx(lon), geo.my(lat)
            return self.view.queue_draw()
        t.points[i] = lat, lon
        for k in (i - 1, i):
            if 0 <= k < len(t.legs):
                self._leg(t, k)
        t.save()
        self._drawn()

    # ---------------------------------------------------------------- files
    def import_(self):
        f = Gtk.FileFilter(name="GPX, KML, KMZ")
        for s in ("gpx", "kml", "kmz"):
            f.add_suffix(s)
        d = Gtk.FileDialog(title=tr("Import a trail", "Rota içe aktar"), default_filter=f)

        def done(d, r):
            try:
                self.open_files(d.open_multiple_finish(r))
            except GLib.Error:
                pass  # closed without choosing
        d.open_multiple(self.win, None, done)

    def open_files(self, files):
        got = None
        for f in files:
            try:
                _, data, _ = f.load_contents(None)
                name, segs = trek.parse(bytes(data))
            except (OSError, GLib.Error) as e:
                self.win.toast(f"{f.get_basename()}: {e.message if isinstance(e, GLib.Error) else e}")
                continue
            got = trek.Trail.new(name or f.get_basename().rpartition(".")[0], segs)
            got.id += f"_{len(self.trails)}"
            got.color = COLORS[len(self.trails) % (len(COLORS) - 1)]
            got.save()
            self.trails.append(got)
        if got:
            self.win.set_mode("trek")
            self.p.home(self.home)
            self.p.show(self.trail, got, True)

    def export(self, t):
        d = Gtk.FileDialog(title=tr("Save as GPX", "GPX olarak kaydet"), initial_name=t.name.replace("/", "-") + ".gpx")

        def done(d, r):
            try:
                d.save_finish(r).replace_contents(trek.gpx(t).encode(), None, False, Gio.FileCreateFlags.NONE, None)
                self.win.toast(tr("Saved", "Kaydedildi"))
            except GLib.Error as e:
                if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.win.toast(e.message)
        d.save(self.win, None, done)

    # ---------------------------------------------------------------- offline areas
    def areas(self):
        p, tl, dl = self.p, self.win.tiles, self.win.downloads
        self.open, self.drawing = None, False
        self.draw()
        p.head(tr("Offline areas", "Çevrimdışı alanlar"), tr("Topo and satellite maps with elevations", "Yükseklikleriyle topo ve uydu haritaları"))
        p.fill(bar(button(tr("Save the visible area…", "Görünen alanı kaydet…"), lambda: self.new_area(), "list-add-symbolic", css=("suggested-action",))))
        self.cards = {}
        for a in tl.packs:
            i, state = a.info, a.info.get("state")
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, css_classes=["card-row"], margin_top=8)
            v.append(label(i["name"], "big"))
            v.append(label(" + ".join(l.label for l in a.layers) + (f" + {tiles.LAND.label}" if i.get("land") else "") + f" · z{i['maxZ']} · {a.size() / 1048576:.0f} MB", "sub", wrap=True))
            if state != "done":
                run = dl.pack is a
                b = Gtk.ProgressBar(fraction=dl.part if run else 0)
                t = label(dl.text if run else {"queued": tr("Waiting…", "Sırada…"), "paused": tr("Paused", "Duraklatıldı")}.get(state, i.get("note") or tr("Failed", "Başarısız")), "sub", wrap=True)
                v.append(b)
                v.append(t)
                self.cards[a.id] = b, t, state

            def show(a=a):
                self.view.fit(a.bbox, 15)
                self.win.set_layer(a.layers[0].id)
            v.append(bar(button(tr("Show", "Göster"), show),
                         button(tr("Pause", "Duraklat"), lambda a=a: (dl.pause(a), p.again())) if state == "queued" else None,
                         button(tr("Resume", "Sürdür"), lambda a=a: (dl.resume(a), p.again())) if state in ("paused", "error") else None,
                         button(icon="user-trash-symbolic", tip=tr("Delete", "Sil"), on_click=lambda a=a: self._delete_area(a))))
            p.add(v)
        if not tl.packs:
            p.add(note(tr("Zoom to where you are going and save it, or open a trail and take only the strip along it.",
                          "Gideceğiniz yere yakınlaşıp kaydedin ya da bir rotayı açıp yalnızca boyunca uzanan şeridi alın.")))

    def _delete_area(self, a):
        d = Adw.AlertDialog(heading=tr("Delete this offline area?", "Bu çevrimdışı alan silinsin mi?"), body=a.info["name"])
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Delete", "Sil"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_, r):
            if r == "yes":
                self.win.downloads.pause(a)
                self.win.tiles.packs = [x for x in self.win.tiles.packs if x is not a]
                a.delete()
                self.p.again()
        d.connect("response", answer)
        d.present(self.win)

    def progress(self):
        """The running download moved on."""
        if not self.p.pages or self.p.pages[-1][0] != self.areas:
            return
        dl = self.win.downloads
        if {a.id: a.info.get("state") for a in self.win.tiles.packs if a.info.get("state") != "done"} != {k: c[2] for k, c in self.cards.items()}:
            return self.p.again()
        if dl.pack and dl.pack.id in self.cards:
            b, t, _ = self.cards[dl.pack.id]
            b.set_fraction(dl.part)
            t.set_label(dl.text)

    def new_area(self, trail=None):
        """The dialog that makes an offline area: what is visible, or the strip along a trail."""
        view = trail.box() if trail else self.view.bbox()
        if not view:
            return self.win.toast(tr("Draw the trail first", "Önce rotayı çizin"))
        page = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(description=tr("The strip along the trail.", "Rota boyunca uzanan şerit.") if trail else tr("Everything that is visible on the map now.", "Haritada şu an görünen her yer."))
        page.add(g)
        name = Adw.EntryRow(title=tr("Name", "Ad"), text=trail.name if trail else time.strftime(tr("Area %d.%m.%Y", "Alan %d.%m.%Y")))
        topo = Adw.SwitchRow(title=tiles.TOPO.label, subtitle="OpenTopoMap", active=self.win.settings["layer"] == "TOPO")
        sat = Adw.SwitchRow(title=tiles.SAT.label, subtitle="Esri World Imagery", active=self.win.settings["layer"] == "SAT")
        land_ = Adw.SwitchRow(title=tr("Likely private land", "Olası özel arazi"), subtitle=tr("Fields, houses, fences and military zones, worked out from OpenStreetMap and satellite land cover", "Tarla, ev, çit ve askeri bölgeler; OpenStreetMap ve uydu arazi örtüsünden çıkarılır"), active=True)
        zoom = Adw.SpinRow.new_with_range(12, 18, 1)
        zoom.set_title(tr("Detail (zoom level)", "Ayrıntı (yakınlaştırma)"))
        zoom.set_value(16)
        width = Adw.SpinRow.new_with_range(0.2, 10, 0.2)
        width.set_title(tr("Distance on each side (km)", "İki yanda uzaklık (km)"))
        width.set_value(1.0)
        for w in (name, topo, sat, land_, zoom, width if trail else None):
            if w:
                g.add(w)
        size = Adw.ActionRow(title=tr("Size", "Boyut"))
        g.add(size)
        ok = Gtk.Button(label=tr("Download", "İndir"), css_classes=["suggested-action"])
        head = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        no = Gtk.Button(label=tr("Cancel", "Vazgeç"))
        head.pack_start(no)
        head.pack_end(ok)
        tv = Adw.ToolbarView(content=page)
        tv.add_top_bar(head)
        d = Adw.Dialog(title=tr("Offline area", "Çevrimdışı alan"), child=tv, content_width=460, content_height=560)
        no.connect("clicked", lambda *_: d.close())
        segs = None
        if trail:  # a point every 100 m is enough to follow
            segs = []
            for s in trail.segs:
                q = [s[0]]
                q += [x for i, x in enumerate(s) if i == len(s) - 1 or geo.dist(q[-1][0], q[-1][1], x[0], x[1]) >= 100 and not q.append(x)]
                segs.append([(x[0], x[1]) for x in dict.fromkeys(q)])

        def values():
            m = width.get_value() * 1000
            return [l for l, w in ((tiles.TOPO, topo), (tiles.SAT, sat)) if w.get_active()], int(zoom.get_value()), m, geo.pad(view, m) if trail else view

        def changed(*_):
            layers, z, m, box = values()
            n, mb = download.estimate(box, layers, z, segs, m) if layers else (0, 0)
            big = n > MOST_TILES
            size.set_subtitle(tr(f"About {mb:.0f} MB in {n} tiles", f"Yaklaşık {mb:.0f} MB, {n} karo") + (tr(": too many. Choose a smaller area or less detail.", ": çok fazla. Daha küçük alan ya da daha az ayrıntı seçin.") if big else ""))
            ok.set_sensitive(bool(layers) and not big)
        for w, s in ((topo, "notify::active"), (sat, "notify::active"), (zoom, "notify::value"), (width, "notify::value")):
            w.connect(s, changed)
        changed()

        def start(*_):
            layers, z, m, box = values()
            a = tiles.Pack.create(name.get_text().strip() or tr("Area", "Alan"), box, layers, z, segs, m, land_.get_active())
            self.win.tiles.packs = [a, *self.win.tiles.packs]
            self.win.downloads.start()
            d.close()
            if self.p.pages[-1][0] == self.areas:
                self.p.again()
            else:
                self.p.show(self.areas)
        ok.connect("clicked", start)
        d.present(self.win)
