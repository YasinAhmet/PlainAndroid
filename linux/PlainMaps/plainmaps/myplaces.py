"""The saved places in the window: their icons on the map, their pages, and their part of the first page."""
from math import floor
import time

from gi.repository import Adw, Gio, GLib, Graphene, Gsk, Gtk, Pango

from . import geo
from .lang import tr
from .mapview import rect, rgba
from .places import COLORS, ICONS, Places, color
from .widgets import bar, button, detail, dot, label, note, row, section

_paths = {}


def draw_icon(s, x, y, r, icon, c, ring=2.0):
    """A coloured disc with a white rim and the icon on it."""
    def disc(q, col, dy=0.0):
        rr = Gsk.RoundedRect()
        rr.init_from_rect(rect(x - q, y - q + dy, 2 * q, 2 * q), q)
        s.push_rounded_clip(rr)
        s.append_color(col, rect(x - q, y - q + dy, 2 * q, 2 * q))
        s.pop()
    if ring:
        disc(r + ring + 1, rgba(0, 0.35), 0.8)
        disc(r + ring, rgba(0xFFFFFF))
    disc(r, rgba(c))
    if icon not in _paths:
        _paths[icon] = Gsk.Path.parse(ICONS[icon][3])
    k = r * 1.24 / 24
    s.save()
    s.translate(Graphene.Point().init(x - 12 * k, y - (12.8 if icon == "warn" else 12) * k))
    s.scale(k, k)
    s.append_fill(_paths[icon], Gsk.FillRule.EVEN_ODD, rgba(0xFFFFFF))
    s.restore()


class Icon(Gtk.Widget):
    """An icon in the panel."""
    __gtype_name__ = "PlainMapIcon"

    def __init__(self, icon, c, size=26):
        super().__init__(width_request=size, height_request=size, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.icon, self.color = icon, c

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        draw_icon(s, w / 2, h / 2, min(w, h) / 2, self.icon, self.color, 0)


class MyPlaces:
    """[win].places: draws on the map like a plugin does, and gives the other pages their "Save" button."""
    LABEL_Z = 11.5

    def __init__(self, win):
        self.win, self.view, self.data, self.texts = win, win.view, Places(), {}
        self.key, self.laid = None, []
        self.toggle = detail(tr("My places", "Yerlerim"), tr("The places you saved", "Kaydettiğiniz yerler"), win.settings["places"], self._show)
        win.details.append(self.toggle)
        self.view.extras.append(self)

    def _show(self, on):
        self.win.settings["places"] = on
        self.view.queue_draw()

    def _changed(self):
        self.key = None
        self.view.queue_draw()

    # ---------------------------------------------------------------- on the map
    def _layout(self):
        """[(place, x, y, whole or only a dot, label)] in pixels of the world, the newest first."""
        w = self.view.world
        if self.key == w:
            return self.laid
        self.key, self.laid, boxes = w, [], []

        def free(b):
            if any(b[0] < o[2] and b[2] > o[0] and b[1] < o[3] and b[3] > o[1] for o in boxes):
                return False
            boxes.append(b)
            return True
        r = self.radius
        spots = [(p, geo.mx(p["lon"]) * w, geo.my(p["lat"]) * w) for p in self.data.all]
        whole = [free((x - r * .8, y - r * .8, x + r * .8, y + r * .8)) for _, x, y in spots]
        for (p, x, y), on in zip(spots, whole):
            text = None
            if on and self.view.zoom >= self.LABEL_Z and p["name"]:
                tw, th = self._text(p["name"]).get_pixel_size()
                text = free((x - tw / 2 - 3, y + r + 4, x + tw / 2 + 3, y + r + 6 + th)) or None
            self.laid.append((p, x, y, on, text))
        return self.laid

    @property
    def radius(self):
        return 9.5 if self.view.zoom < 8 else 11 if self.view.zoom < 12 else 12.5

    def _text(self, t):
        l = self.texts.get(t)
        if not l:
            l = self.texts[t] = self.view.create_pango_layout(t)
            l.set_font_description(Pango.FontDescription("Sans Semi-Bold 8.5"))
            l.set_ellipsize(Pango.EllipsizeMode.END)
            if l.get_pixel_size()[0] > 150:
                l.set_width(150 * Pango.SCALE)
        return l

    def _screen(self):
        w, h, world = self.view.get_width(), self.view.get_height(), self.view.world
        ox, oy = w / 2 - self.view.x * world, h / 2 - self.view.y * world
        return [(p, x + ox, y + oy, on, t) for p, x, y, on, t in self._layout() if -90 < x + ox < w + 90 and -40 < y + oy < h + 30]

    def draw(self, s, w, h):
        if not self.win.settings["places"]:
            return
        r, dark = self.radius, self.view.tiles.dark
        for p, x, y, on, t in reversed(self._screen()):
            if not on:
                self.view._disc(s, x, y, 6, 0xFFFFFF)
                self.view._disc(s, x, y, 4.5, color(p))
                continue
            if t:
                l = self._text(p["name"])
                tw, th = l.get_pixel_size()
                q = rect(floor(x - tw / 2) - 4, y + r + 4, tw + 8, th + 2)
                rr = Gsk.RoundedRect()
                rr.init_from_rect(q, 5)
                s.push_rounded_clip(rr)
                s.append_color(rgba(0x101214 if dark else 0xFFFFFF, 0.8), q)
                s.pop()
                s.save()
                s.translate(Graphene.Point().init(floor(x - tw / 2), y + r + 5))
                s.append_layout(l, rgba(0xF0F0F0 if dark else 0x1E2328))
                s.restore()
            draw_icon(s, x, y, r, p["icon"], color(p))

    def _at(self, sx, sy):
        if sx is None or not self.win.settings["places"]:
            return None
        return next((p for p, x, y, on, _ in self._screen() if (x - sx) ** 2 + (y - sy) ** 2 < ((self.radius + 3) if on else 7) ** 2), None)

    def tap(self, x, y):
        if self.win.trekking and self.win.trek.drawing:
            return False
        p = self._at(x, y)
        if not p:
            return False
        if self.win.city.picking and not self.win.trekking:
            self.win.city.set_end(self.win.city.picking, p["lat"], p["lon"], p["name"])
        else:
            self.open(p)
        return True

    on = False

    def hover(self, x, y):
        p = self._at(x, y)
        if bool(p) != self.on:
            self.on = bool(p)
            self.view.set_cursor_from_name("pointer" if p else None)

    # ---------------------------------------------------------------- for other pages
    def button(self, lat, lon, name, ref=""):
        p = self.data.near(lat, lon, ref)
        if p:
            return button(tr("Edit saved place", "Kayıtlı yeri düzenle"), lambda: self.edit(p), "document-edit-symbolic")
        return button(tr("Save place", "Yeri kaydet"), lambda: self.new(lat, lon, name, ref), "starred-symbolic")

    def card(self, lat, lon, ref=""):
        """What was saved about the place that is open, or None."""
        p = self.data.near(lat, lon, ref)
        if not p:
            return None
        h = Gtk.Box(spacing=10, css_classes=["card-row"], margin_top=6)
        h.append(Icon(p["icon"], color(p), 28))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        v.append(label(p["name"] or tr("Saved place", "Kayıtlı yer"), "big", wrap=True))
        if p["note"]:
            v.append(label(p["note"], wrap=True, selectable=True))
        h.append(v)
        return h

    def _row(self, p):
        return row(p["name"] or tr("Saved place", "Kayıtlı yer"), p["note"].replace("\n", " ") or None, Icon(p["icon"], color(p)), None, lambda: self.open(p, True))

    def home(self, panel):
        """The first page's part."""
        l = self.data.all
        if l:
            panel.add(section(tr("My places", "Yerlerim")), *(self._row(p) for p in l[:5]),
                      bar(button(tr(f"All {len(l)} places", f"Tüm yerlerim ({len(l)})"), lambda: panel.show(self.list), "view-list-symbolic", css=("flat",))))
        else:
            panel.add(bar(button(tr("My places", "Yerlerim"), lambda: panel.show(self.list), "starred-symbolic", css=("flat",))))

    # ---------------------------------------------------------------- pages
    def open(self, p, move=False):
        self.win.split.set_show_sidebar(True)
        self.win.panel.show(self.page, p["id"], move)

    def new(self, lat, lon, name="", ref=""):
        self.win.split.set_show_sidebar(True)
        self.win.panel.show(self.form, {"name": name or "", "note": "", "icon": "star", "color": f"#{ICONS['star'][2]:06X}", "lat": lat, "lon": lon, "ref": ref})

    def edit(self, p):
        self.win.panel.show(self.form, dict(p))

    def _original(self, p):
        """(store, stop or place) it was saved from, when that is still there."""
        kind, _, rest = p["ref"].partition(":")
        city, _, id = rest.partition(":")
        s = next((s for s in self.win.stores if s.city.id == city), None)
        if not s or not id.isdigit() or kind not in ("stop", "place"):
            return None
        x = s.stop(int(id)) if kind == "stop" else s.place(int(id))
        return (kind, s, x) if x and geo.dist(x.lat, x.lon, p["lat"], p["lon"]) < 100 else None

    def page(self, id, move=False):
        panel, p = self.win.panel, self.data.get(id)
        if not p:
            return panel.back()
        lat, lon = p["lat"], p["lon"]
        if move:
            panel.pages[-1][1] = (id,)
            self.view.go(lat, lon, max(self.view.zoom, 15))
        panel.head(p["name"] or tr("Saved place", "Kayıtlı yer"), f"{lat:.5f}, {lon:.5f}", Icon(p["icon"], color(p), 30))
        if not self.win.trekking:
            self.view.overlay()
        self.view.set_mark()
        text = label(p["note"], wrap=True, selectable=True, focusable=False, margin_top=8, margin_bottom=4)
        panel.fill(text if p["note"] else None)
        city = self.win.city
        if not self.win.trekking:
            panel.add(city._actions(lat, lon, p["name"], p["ref"]))
        else:
            panel.add(bar(self.button(lat, lon, p["name"], p["ref"])))
        if not self.win.trekking and (o := self._original(p)):
            kind, s, x = o
            panel.add(row(x.name if kind == "stop" else x.title, tr("Stop: departures", "Durak: kalkışlar") if kind == "stop" else tr("Place: details", "Yer: ayrıntılar"), dot(0x9AA3AD),
                          None, lambda: panel.show(city.stop if kind == "stop" else city.place, s, x.id, False)))
        if not self.win.trekking:
            panel.add(button(tr("What is around here?", "Çevresinde ne var?"), lambda: city.point(lat, lon, p["name"]), css=("flat",)))
        if p["at"]:
            panel.add(note(tr("Saved on ", "Kaydedildi: ") + time.strftime("%d.%m.%Y", time.localtime(p["at"] / 1000)), "sub"))

    def form(self, d):
        """Name, note, icon and colour. [d] holds what is typed, also when the page is drawn anew."""
        panel, id = self.win.panel, d.get("id")
        panel.head(tr("Edit place", "Yeri düzenle") if id else tr("Save place", "Yeri kaydet"), f"{d['lat']:.5f}, {d['lon']:.5f}")
        self.view.set_mark(d["lat"], d["lon"])
        name = Gtk.Entry(text=d["name"], placeholder_text=tr("Name", "Ad"), margin_top=6)
        name.connect("changed", lambda *_: d.__setitem__("name", name.get_text()))
        text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, top_margin=8, bottom_margin=8, left_margin=8, right_margin=8)
        text.get_buffer().set_text(d["note"])
        text.get_buffer().connect("changed", lambda b: d.__setitem__("note", b.get_text(*b.get_bounds(), False)))
        text.update_property([Gtk.AccessibleProperty.LABEL], [tr("Note", "Not")])
        box = Gtk.ScrolledWindow(child=text, min_content_height=90, max_content_height=220, propagate_natural_height=True, css_classes=["card-row", "noteedit"], margin_top=4)
        icons, colors = Adw.WrapBox(child_spacing=4, line_spacing=4), Adw.WrapBox(child_spacing=4, line_spacing=4)

        def fill():
            panel._clear(icons)
            panel._clear(colors)
            for k, (en, t, _, _) in ICONS.items():
                b = Gtk.Button(child=Icon(k, int(d["color"][1:], 16) if k == d["icon"] else 0x7A828C, 28), css_classes=["flat", "pick", *(("on",) if k == d["icon"] else ())], tooltip_text=tr(en, t))
                b.connect("clicked", lambda *_, k=k: choose(k))
                icons.append(b)
            for c in COLORS:
                b = Gtk.Button(child=dot(c, 22), css_classes=["flat", "pick", *(("on",) if d["color"] == f"#{c:06X}" else ())], tooltip_text=f"#{c:06X}")
                b.connect("clicked", lambda *_, c=c: (d.__setitem__("color", f"#{c:06X}"), GLib.idle_add(lambda: fill() and False)))
                colors.append(b)

        def choose(k):
            if d["color"] == f"#{ICONS[d['icon']][2]:06X}":  # not a colour of the user's own: the new icon's
                d["color"] = f"#{ICONS[k][2]:06X}"
            d["icon"] = k
            GLib.idle_add(lambda: fill() and False)

        def save():
            d["name"] = d["name"].strip() or tr(ICONS[d["icon"]][0], ICONS[d["icon"]][1])
            try:
                p = self.data.put(**d)
            except OSError as e:
                return self.win.toast(tr(f"Could not be saved: {e}", f"Kaydedilemedi: {e}"))
            self._changed()
            if not self.win.settings["places"]:
                self.toggle.set_active(True)
            panel.pages.pop()
            if panel.pages and panel.pages[-1][0] == self.page:
                panel.back_to_top()
            else:
                panel.show(self.page, p["id"])
        name.connect("activate", lambda *_: save())
        fill()
        panel.fill(name, section(tr("Note", "Not")), box, section(tr("Icon", "İkon")), icons, section(tr("Colour", "Renk")), colors,
                   bar(button(tr("Save", "Kaydet"), save, css=("suggested-action",)), button(tr("Cancel", "Vazgeç"), panel.back),
                       button(tr("Delete", "Sil"), lambda: self._delete(id), "user-trash-symbolic", css=("destructive-action",)) if id else None))
        if not id:
            GLib.idle_add(lambda: name.grab_focus() and False)

    def _delete(self, id):
        p, panel = self.data.get(id), self.win.panel
        d = Adw.AlertDialog(heading=tr(f"Delete “{p['name']}”?", f"“{p['name']}” silinsin mi?"), body=tr("The place and its note are removed.", "Yer ve notu silinir."))
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Delete", "Sil"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_, r):
            if r == "yes":
                self.data.remove(id)
                self._changed()
                self.view.set_mark()
                panel.pages = [x for x in panel.pages if not (x[0] == self.page and x[1][0] == id or x[0] == self.form)] or [[self.win.city.home, (), 0]]
                panel.back_to_top()
        d.connect("response", answer)
        d.present(self.win)

    def list(self, q=""):
        panel = self.win.panel
        panel.head(tr("My places", "Yerlerim"), tr(f"{len(self.data.all)} saved", f"{len(self.data.all)} kayıtlı yer"))
        self.view.set_mark()
        out = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        e = Gtk.SearchEntry(placeholder_text=tr("Search names and notes", "Ad ve notlarda ara"), text=q, margin_top=6)

        def fill(*_):
            panel.pages[-1][1] = (e.get_text(),)
            panel._clear(out)
            l = self.data.find(e.get_text())
            for p in l:
                out.append(self._row(p))
            if not l:
                out.append(note(tr("Nothing saved yet. Open a place, a stop or any point of the map and press “Save place”, or right-click the map.",
                                   "Henüz kayıt yok. Bir yeri, durağı ya da haritada herhangi bir noktayı açıp “Yeri kaydet”e basın ya da haritaya sağ tıklayın.") if not self.data.all else tr("No match.", "Eşleşen yok.")))
        e.connect("search-changed", fill)
        panel.fill(e if len(self.data.all) > 5 or q else None, out,
                   bar(button(tr("Export…", "Dışa aktar…"), self._export) if self.data.all else None, button(tr("Import…", "İçe aktar…"), self._import)))
        fill()

    def _export(self):
        def done(d, r):
            try:
                f = d.save_finish(r)
                f.replace_contents(self.data.dump().encode(), None, False, Gio.FileCreateFlags.NONE, None)
                self.win.toast(tr("Exported", "Dışa aktarıldı"))
            except GLib.Error as e:
                if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.win.toast(e.message)
        Gtk.FileDialog(initial_name="plainmaps-places.json").save(self.win, None, done)

    def _import(self):
        def done(d, r):
            try:
                n = self.data.merge(d.open_finish(r).load_contents(None)[1].decode())
                self._changed()
                self.win.toast(tr(f"{n} places added or updated", f"{n} yer eklendi ya da güncellendi"))
                self.win.panel.again()
            except GLib.Error as e:
                if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.win.toast(e.message)
            except (ValueError, OSError):
                self.win.toast(tr("This is not a file of saved places", "Bu, kayıtlı yerler dosyası değil"))
        f = Gtk.FileFilter(name="JSON")
        f.add_suffix("json")
        l = Gio.ListStore()
        l.append(f)
        Gtk.FileDialog(filters=l).open(self.win, None, done)
