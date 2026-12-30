"""The window: one map, a switch between Map and Trekking above it, and the side panel of the chosen mode."""
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import cities, db, details, geo, lang, style, tiles as tiles_, trek  # noqa: E402
from .citypanel import CityPanel  # noqa: E402
from .download import Downloads  # noqa: E402
from .finder import CityFinder, Pins, TrekFinder  # noqa: E402
from .fishmode import FishMode  # noqa: E402
from .grab import unstick  # noqa: E402
from .jobs import Jobs  # noqa: E402
from .lang import tr  # noqa: E402
from .mapview import MapView, Scale, texture  # noqa: E402
from .myplaces import MyPlaces  # noqa: E402
from .panel import Panel  # noqa: E402
from .plugins import ALL as PLUGINS, Plugins, cls as plugin  # noqa: E402
from .trekpanel import TrekPanel  # noqa: E402
from .widgets import Profile, bg, button, detail, later  # noqa: E402


class Window(Adw.ApplicationWindow):
    def __init__(self, app, settings):
        super().__init__(application=app, title="Plain Maps", default_width=settings["width"], default_height=settings["height"], width_request=420, height_request=420)
        if settings["maximized"]:
            self.maximize()
        self.settings = settings
        self.trekking = settings["mode"] == "trek"
        self.stores = db.open_all()
        v = settings["view"]
        try:
            lon, lat, zoom = (float(x) for x in v)
        except (TypeError, ValueError):
            lon, lat, zoom = 28.98, 41.03, 11.0
        self._ready = False
        self.tiles = tiles_.Tiles(texture, self._tiles_ready, settings["cache_mb"])
        self.tiles.stores, self.tiles.offline = self.stores, settings["offline"]
        self.view = MapView(self.tiles, lon, lat, zoom)
        self.dem = trek.Dem(self.tiles)
        self.jobs = Jobs(lambda: self.city.progress(), self._job_done)
        self.downloads = Downloads(self.tiles, lambda: later(lambda: self.trek.progress()))

        self.sm = Adw.StyleManager.get_default()
        self.sm.connect("notify::dark", lambda *_: self.apply_theme())
        self.profile = Profile()
        self._build()
        self.fish = FishMode(self)
        self.places = MyPlaces(self)  # over the fish, under what the plugins show
        self.city, self.trek = CityPanel(self, self.panels["map"]), TrekPanel(self, self.panels["trek"])
        self.finders = {"map": CityFinder(self, self.panels["map"], self.city), "trek": TrekFinder(self, self.panels["trek"], self.trek)}
        self.view.finds = Pins(self)
        self.apply_style(False)
        self.apply_theme()
        self.plugins = Plugins(self)
        self.panels["map"].home(self.city.home)
        self.panels["trek"].home(self.trek.home)
        self.set_mode("trek" if self.trekking else "map", True)
        if any(p.info.get("state") == "queued" for p in self.tiles.packs):
            self.downloads.start()
        GLib.timeout_add_seconds(30, self._tick)
        unstick(self)
        self.connect("close-request", self._close)

    # ---------------------------------------------------------------- building
    def _build(self):
        head = Adw.HeaderBar()
        self.side = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", tooltip_text=tr("Side panel", "Yan panel") + " (F9)", active=True)
        head.pack_start(self.side)
        # the search: always there, in both modes and whatever the panel shows
        self.entry = e = Gtk.SearchEntry(search_delay=200, width_request=320, valign=Gtk.Align.CENTER, css_classes=["find"])
        e.connect("search-changed", lambda *_: None if self.setting else self.finder.typed(e.get_text()))
        e.connect("activate", lambda *_: self.finder.activate(e.get_text()))
        e.connect("stop-search", lambda *_: self.finder.close() if e.get_text() else self.view.grab_focus())
        e.connect("search-started", lambda *_: (e.get_delegate().grab_focus_without_selecting(), e.set_position(-1)))  # typed while the map had the keys
        down = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        down.connect("key-pressed", lambda c, key, *_: key == Gdk.KEY_Down and self.finder.focus_list())
        e.add_controller(down)
        self.head = head
        head.pack_start(e)
        self.mode = Adw.ToggleGroup(homogeneous=True)
        self.mode.add(Adw.Toggle(name="map", label=tr("Map", "Harita"), icon_name="mark-location-symbolic", tooltip="Ctrl+1"))
        self.mode.add(Adw.Toggle(name="trek", label=tr("Trekking", "Trekking"), icon_name="mountain-symbolic", tooltip="Ctrl+2"))
        for i in range(2):  # label and icon side by side
            t = self.mode.get_toggle(i)
            t.set_child(Adw.ButtonContent(label=t.get_label(), icon_name=("mark-location-symbolic", "go-up-symbolic")[i]))
        self.mode.connect("notify::active-name", lambda *_: self.set_mode(self.mode.get_active_name()))
        head.set_title_widget(self.mode)
        menu = Gio.Menu()
        for t, a in ((tr("Offline cities", "Çevrimdışı şehirler"), "win.cities"), (tr("Offline areas (trekking)", "Çevrimdışı alanlar (trekking)"), "win.areas"),
                     (tr("Settings", "Ayarlar"), "win.settings"), (tr("Keyboard shortcuts", "Klavye kısayolları"), "win.keys"), (tr("About Plain Maps", "Plain Maps hakkında"), "win.about")):
            menu.append(t, a)
        head.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True, tooltip_text=tr("Menu", "Menü")))
        self.wifi = Gtk.Image(icon_name="network-offline-symbolic", visible=False)
        head.pack_end(self.wifi)

        self.over = over = Gtk.Overlay(child=self.view)
        zoom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["float"], halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=12, margin_end=12)
        zoom.append(button(icon="zoom-in-symbolic", tip=tr("Zoom in", "Yakınlaş"), on_click=lambda: self.view.zoom_by(1), css=("flat",)))
        zoom.append(button(icon="zoom-out-symbolic", tip=tr("Zoom out", "Uzaklaş"), on_click=lambda: self.view.zoom_by(-1), css=("flat",)))
        self.eye = Gtk.ToggleButton(icon_name="view-reveal-symbolic", active=self.settings["details"], css_classes=["flat"], focus_on_click=False,
                                    tooltip_text=tr("Buttons for what the map shows", "Haritada görünenlerin butonları"))
        self.eye.connect("toggled", lambda b: (self.settings.__setitem__("details", b.get_active()), self._show_details()))
        zoom.append(self.eye)
        over.add_overlay(zoom)

        # the map mode's details, each with its button; plugins add theirs
        self.details = Adw.WrapBox(child_spacing=6, line_spacing=6, halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=12, margin_start=12, margin_end=60)
        self.kinds = [detail(name, tip, id not in self.settings["hidden"], lambda on, id=id: self.show_kind(id, on)) for id, name, tip in details.buttons()]
        for b in self.kinds:
            self.details.append(b)
        over.add_overlay(self.details)

        # the trekking mode's layers
        self.layer = Adw.ToggleGroup(orientation=Gtk.Orientation.HORIZONTAL, homogeneous=True)
        for l in (tiles_.TOPO, tiles_.SAT):
            self.layer.add(Adw.Toggle(name=l.id, label=l.label))
        self.layer.set_active_name(self.settings["layer"] if self.settings["layer"] in ("TOPO", "SAT") else "TOPO")
        self.layer.connect("notify::active-name", lambda *_: self.set_layer(self.layer.get_active_name()))
        self.land = Gtk.ToggleButton(icon_name="security-medium-symbolic", active=self.settings["land"], valign=Gtk.Align.CENTER, css_classes=["flat"],
                                     tooltip_text=tr("Likely private land (in offline areas): amber fields, red houses and yards, hatched military zones, red lines fences",
                                                     "Olası özel arazi (çevrimdışı alanlarda): sarı tarla, kırmızı ev ve avlu, taralı askeri bölge, kırmızı çizgi çit"))
        self.land.connect("toggled", lambda b: (self.settings.__setitem__("land", b.get_active()), self._layers()))
        self.layer_box = Gtk.Box(css_classes=["float"], spacing=2, halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=12, margin_start=12)
        self.layer_box.append(self.layer)
        self.layer_box.append(self.land)
        over.add_overlay(self.layer_box)

        foot = Gtk.Box(spacing=10, halign=Gtk.Align.START, valign=Gtk.Align.END, margin_start=12, margin_bottom=10, can_target=False)
        foot.append(Scale(self.view))
        self.status = Gtk.Label(css_classes=["status"], valign=Gtk.Align.END, visible=False)
        foot.append(self.status)
        over.add_overlay(foot)
        self.credit = Gtk.Label(css_classes=["credit"], halign=Gtk.Align.END, valign=Gtk.Align.END, can_target=False)
        over.add_overlay(self.credit)

        self.area = button(tr("Search this area", "Bu bölgede ara"), lambda: self.finder.here(), "system-search-symbolic", css=("area",))
        self.area.set_halign(Gtk.Align.CENTER)
        self.area.set_valign(Gtk.Align.END)
        self.area.set_margin_bottom(28)
        self.area.set_visible(False)
        over.add_overlay(self.area)

        self.banner = Adw.Banner(button_label=tr("Offline cities", "Çevrimdışı şehirler"))
        self.banner.connect("button-clicked", lambda *_: self.open_cities())
        self.profile.connect("at", lambda _, p: self.trek.draw(p) if p else self.trek.draw())
        self.reveal = Gtk.Revealer(child=self.profile, transition_type=Gtk.RevealerTransitionType.SLIDE_UP, reveal_child=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(self.banner)
        box.append(over)
        box.append(self.reveal)

        self.stack = Gtk.Stack(hhomogeneous=True)
        self.panels = {k: Panel(self) for k in ("map", "trek")}
        for k, p in self.panels.items():
            self.stack.add_named(p, k)
        self.split = Adw.OverlaySplitView(content=box, sidebar=self.stack, min_sidebar_width=340, max_sidebar_width=400, sidebar_width_fraction=0.3)
        self.split.bind_property("show-sidebar", self.side, "active", 3)  # both ways, now too
        self.row = Gtk.Box(margin_start=8, margin_end=8, margin_bottom=8, visible=False)  # the search's own row in a narrow window
        for width, collapsed in ((900, False), (760, True)):
            b = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {width}sp"))
            if collapsed:
                b.add_setter(self.split, "collapsed", True)
            self.add_breakpoint(b)
        self.connect("notify::current-breakpoint", lambda *_: self._place_entry(self.get_current_breakpoint() is not None))
        tv = Adw.ToolbarView(content=self.split)
        tv.add_top_bar(head)
        tv.add_top_bar(self.row)
        self.entry.set_key_capture_widget(tv)  # typing starts a search wherever the focus is
        self.toasts = Adw.ToastOverlay(child=tv)
        self.set_content(self.toasts)

        self.view.connect("moved", lambda *_: self._moved())
        self.view.connect("tapped", self._tapped)
        self.view.connect("menu", self._menu)
        self.view.connect("hover", self._hover)
        self.view.connect("dot-dragged", lambda _, i, la, lo, end: self.trek.dot_dragged(i, la, lo, end))

        for name, fn, keys in (("cities", self.open_cities, ()), ("areas", self.open_areas, ()), ("settings", self.open_settings, ("<Ctrl>comma",)), ("keys", self.open_keys, ("<Ctrl>question",)),
                               ("about", self.open_about, ()), ("find", self.find, ("<Ctrl>f",)), ("map", lambda: self.set_mode("map"), ("<Ctrl>1",)), ("trek", lambda: self.set_mode("trek"), ("<Ctrl>2",)),
                               ("side", lambda: self.side.set_active(not self.side.get_active()), ("F9",)), ("undo", lambda: self.trek.undo() if self.trekking else None, ("<Ctrl>z",)),
                               ("back", self.back, ("<Alt>Left",)), ("forward", self.panel.forward, ("<Alt>Right",)), ("close", self.close, ("<Ctrl>w", "<Ctrl>q"))):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda *_, fn=fn: fn())
            self.add_action(a)
            self.get_application().set_accels_for_action("win." + name, keys)
        k = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.BUBBLE)
        k.connect("key-pressed", lambda c, key, *_: key == Gdk.KEY_Escape and self._escape())
        self.add_controller(k)

    @property
    def panel(self):
        return self.panels["trek" if self.trekking else "map"]

    @property
    def finder(self):
        return self.finders["trek" if self.trekking else "map"]

    def _place_entry(self, narrow):
        if narrow == self.row.get_visible():
            return
        focus = self.get_focus()
        focus = focus and focus.is_ancestor(self.entry)
        if narrow:
            self.head.remove(self.entry)
            self.row.append(self.entry)
        else:
            self.row.remove(self.entry)
            self.head.pack_start(self.entry)
        self.entry.set_hexpand(narrow)
        self.row.set_visible(narrow)
        if focus:
            self.entry.get_delegate().grab_focus_without_selecting()

    setting = False

    def entry_text(self, finder):
        """The entry shows the search of the mode that is on."""
        if finder is self.finder and self.entry.get_text().strip() != finder.query:
            self.setting = True  # it is empty for a moment, which is not the end of the search
            self.entry.set_text(finder.query)
            self.setting = False

    def area_button(self):
        self.area.set_visible(self.finder.moved_away)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    # ---------------------------------------------------------------- modes and layers
    def set_mode(self, mode, first=False):
        """Map or trekking: the same place and zoom, other layers and another panel."""
        trekking = mode == "trek"
        if trekking == self.trekking and not first:
            return
        self.trekking = trekking
        self.settings["mode"] = mode
        self.mode.set_active_name(mode)
        self.stack.set_visible_child_name(mode)
        self.layer_box.set_visible(trekking)
        self._show_details()
        self.view.drag_dots = False
        self.status.set_visible(False)
        self._layers()
        self.fish.mode_changed()
        self.plugins.mode_changed()
        self.entry.set_placeholder_text(tr(*self.finder.HINT))
        self.entry_text(self.finder)
        self.panel.again()  # what it draws on the map
        if not trekking:
            self.show_profile(False)
        self._moved()

    def set_layer(self, id):
        self.settings["layer"] = id
        self.layer.set_active_name(id)
        self._layers()

    def _layers(self):
        if self.trekking:
            self.view.layers = [self.settings["layer"], *(("LAND",) if self.settings["land"] else ())]
        else:
            self.view.layers = ["SEA" if self.fish.on else "STREETS", "CITY"]
        self.view.queue_draw()
        self._credit()

    def _show_details(self):
        self.eye.set_visible(not self.trekking)
        self.details.set_visible(self.eye.get_active() and not self.trekking)
        for b in self.kinds:  # they are about the downloaded cities
            b.set_visible(bool(self.stores))

    def show_kind(self, id, on):
        """Shows or hides one of details.ALL."""
        self.settings["hidden"] = [k for k, *_ in details.ALL if (not on if k == id else k in self.settings["hidden"])]
        self.apply_style()

    def _credit(self):
        l = [tiles_.LAYERS[self.settings["layer"]].credit] if self.trekking else [tiles_.STREETS.credit]
        if self.trekking:
            l.append(tiles_.DEM.credit)
            if self.settings["land"] and any(p.info.get("land") for p in self.tiles.packs):
                l.append(tiles_.LAND.credit)
        else:
            if self.fish.on:
                l += ["EMODnet Bathymetry", "Open-Meteo.com"]
            w, s, e, n = self.view.bbox()
            l += [c.operator for c in (x.city for x in self.stores if x.area[0] < e and x.area[2] > w and x.area[1] < n and x.area[3] > s) if c.bus != cities.OSM]
        self.credit.set_label(" · ".join(l))

    def show_profile(self, on):
        self.reveal.set_reveal_child(on and self.trekking)

    def apply_theme(self):
        self.tiles.dark = self.sm.get_dark()
        self.tiles.forget("STREETS", "SEA", "CITY")

    def apply_style(self, redraw=True):
        s = self.settings
        self.tiles.city_params = s["web_width"], s["web_alpha"], s["rail_width"], details.mask(s["hidden"])
        self.view.line_scale = s["line_width"]
        if redraw:
            self.tiles.redraw_city()
            self.view.queue_draw()

    # ---------------------------------------------------------------- the map's events
    def _tiles_ready(self):
        """From the loading threads: draw once, however many tiles arrived."""
        if not self._ready:
            self._ready = True

            def draw():
                self._ready = False
                self.view.queue_draw()
                off = self.tiles.no_net or self.settings["offline"]
                if off != self.wifi.get_visible():
                    self.wifi.set_visible(off)
                    self.wifi.set_tooltip_text(tr("Offline mode is on (Settings)", "Çevrimdışı kip açık (Ayarlar)") if self.settings["offline"] else tr("No connection: showing what is saved", "Bağlantı yok: kayıtlı olanlar gösteriliyor"))
            GLib.idle_add(lambda: draw() and False)

    _wait = 0

    def _moved(self):
        """A little after the map came to rest."""
        if self._wait:
            GLib.source_remove(self._wait)

        def rest():
            self._wait = 0
            la, lo = self.view.center
            self.settings["view"] = [round(lo, 6), round(la, 6), round(self.view.zoom, 2)]
            c = None if self.trekking or self.view.zoom < 10 else self.city_at(la, lo)
            if c and self.jobs.state(c):
                c = None
            self.banner.set_title(tr(f"{c.label}: lines, stops, timetables and the whole map can be downloaded", f"{c.label}: hatları, durakları, saatleri ve tüm haritası indirilebilir") if c else self.banner.get_title())
            self.banner.set_revealed(bool(c))
            self._credit()
            self.area_button()
            self.trek.moved()
            return GLib.SOURCE_REMOVE
        self._wait = GLib.timeout_add(350, rest)

    def city_at(self, la, lo):
        """A city that could be downloaded for this place."""
        have = {s.city.id for s in self.stores}
        if any(geo.inside(s.area, la, lo) for s in self.stores):
            return None
        return next((c for c in cities.ALL if c.id not in have and geo.inside(c.area, la, lo)), None)

    def _tapped(self, _, la, lo, x, y):
        (self.trek if self.trekking else self.city).tapped(la, lo)
        if not self.trek.drawing and not self.city.picking:
            self.split.set_show_sidebar(True)

    _hovering = False

    def _hover(self, _, la, lo):
        if not self.trekking:
            return
        text = f"{la:.5f}, {lo:.5f}"
        e = self.dem.at(la, lo, False) if self.view.zoom >= 9 and (tuple(geo.tile(la, lo, tiles_.DEM_Z)) in self.dem.mem) else None
        self.status.set_label(text + (f" · {round(e)} m" if e is not None else ""))
        self.status.set_visible(True)
        if e is None and self.view.zoom >= 11 and not self._hovering:  # one tile at a time
            self._hovering = True
            bg(lambda: self.dem.at(la, lo), lambda r, err: setattr(self, "_hovering", False))

    def _menu(self, _, la, lo, x, y):
        if self.trekking and self.trek.drawing:
            i = self.view._dot_at(x, y)
            if i is not None:
                self.trek.remove_point(i)
            return
        m = Gtk.Popover(has_arrow=False, position=Gtk.PositionType.BOTTOM, css_classes=["menu"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        def item(text, fn):
            b = Gtk.Button(child=Gtk.Label(label=text, xalign=0), css_classes=["flat", "item"])
            b.connect("clicked", lambda *_: (m.popdown(), fn()))
            box.append(b)
        if self.trekking:
            item(tr("Start a trail here", "Buradan rota başlat"), lambda: self.trek.new((la, lo)))
            item(tr("What is here?", "Burada ne var?"), lambda: self.trek.point(la, lo))
        else:
            if self.stores:
                item(tr("Journey from here", "Buradan yolculuk"), lambda: self.city.set_end("a", la, lo))
                item(tr("Journey to here", "Buraya yolculuk"), lambda: self.city.set_end("b", la, lo))
            item(tr("What is here?", "Burada ne var?"), lambda: self.city.point(la, lo))
        saved = self.places.data.near(la, lo)
        item(tr("Save this place…", "Bu yeri kaydet…"), lambda: self.places.new(la, lo)) if not saved else item(tr("Edit saved place…", "Kayıtlı yeri düzenle…"), lambda: self.places.edit(saved))
        item(tr("Copy coordinates", "Koordinatları kopyala"), lambda: Gdk.Display.get_default().get_clipboard().set(f"{la:.6f}, {lo:.6f}"))
        item(tr("Trekking mode here", "Burada trekking modu") if not self.trekking else tr("Map mode here", "Burada harita modu"),
             lambda: (self.view.go(la, lo), self.set_mode("map" if self.trekking else "trek")))
        m.set_child(box)
        m.set_parent(self.view)
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = int(x), int(y), 1, 1
        m.set_pointing_to(r)
        m.connect("closed", lambda *_: GLib.idle_add(lambda: m.unparent() and False))
        m.popup()

    def _escape(self):
        if any([p.escape() for p in self.plugins.on.values()]):
            return True
        if self.city.picking:
            self.city.picking = None
            self.panel.again()
            return True
        return self.back()

    def back(self):
        if self.panel.pages[-1][0] == self.finder.page:
            self.finder.close()
            return True
        return self.panel.back()

    def find(self):
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def _tick(self):
        """Departure times go on, unless the panel is being used; the weather is fetched when a new day has begun."""
        if self.fish.active:
            self.fish.advice.tick()
        p = self.panel
        if p.refresh and self.is_active() and not self.trekking:
            f = self.get_focus()
            if not (f and f.is_ancestor(p.body)):
                p.refresh()
        return GLib.SOURCE_CONTINUE

    # ---------------------------------------------------------------- offline data
    def open_cities(self):
        self.set_mode("map")
        self.split.set_show_sidebar(True)
        if self.panel.pages[-1][0] != self.city.city_list:
            self.panel.show(self.city.city_list)

    def open_areas(self):
        self.set_mode("trek")
        self.split.set_show_sidebar(True)
        if self.panel.pages[-1][0] != self.trek.areas:
            self.panel.show(self.trek.areas)

    def reload_stores(self):
        self.stores = db.open_all()
        self.tiles.stores = self.stores
        self.tiles.forget("CITY", "STREETS", "SEA")
        self._show_details()
        self.finders["map"].reset()
        p = self.panels["map"]  # pages of the old database are gone with it
        if p.pages[-1][0] == self.city.city_list:
            p.pages = [[self.city.home, (), 0], p.pages[-1]]
            if self.trekking:
                p.pages.pop()
            else:
                p.again()
        else:
            p.home(self.city.home)
        if self.trekking:
            self.trek.draw()
        self._moved()

    def _job_done(self, city, kind, err, cancelled):
        if err and not cancelled:
            d = Adw.AlertDialog(heading=tr(f"{city.label} could not be downloaded", f"{city.label} indirilemedi"), body=err)
            d.add_response("ok", tr("Close", "Kapat"))
            d.present(self)
        elif not err:
            self.reload_stores()
            self.toast(tr(f"{city.label} is up to date", f"{city.label} güncel") if kind != "sync" else tr(f"{city.label} works offline now", f"{city.label} artık çevrimdışı çalışıyor"))

    # ---------------------------------------------------------------- dialogs
    def open_settings(self):
        s = self.settings
        d = Adw.PreferencesDialog(title=tr("Settings", "Ayarlar"), content_width=520)
        page = Adw.PreferencesPage()
        d.add(page)

        def combo(title, key, choices, done):
            r = Adw.ComboRow(title=title, model=Gtk.StringList.new([t for _, t in choices]))
            r.set_selected(next((i for i, (k, _) in enumerate(choices) if k == s[key]), 0))

            def changed(*_):
                s[key] = choices[r.get_selected()][0]
                done()
            r.connect("notify::selected", changed)
            return r

        def slider(title, key, lo, hi):
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 0.1)
            sc.set_value(s[key])
            sc.set_size_request(190, -1)
            sc.set_valign(Gtk.Align.CENTER)
            sc.connect("value-changed", lambda *_: (s.__setitem__(key, round(sc.get_value(), 1)), self.apply_style()))
            r = Adw.ActionRow(title=title)
            r.add_suffix(sc)
            return r

        g = Adw.PreferencesGroup(title=tr("General", "Genel"))
        g.add(combo(tr("Appearance", "Görünüm"), "theme", (("system", tr("Like the system", "Sistem gibi")), ("dark", tr("Dark", "Koyu")), ("light", tr("Light", "Açık"))), lambda: set_scheme(s)))
        g.add(combo(tr("Language", "Dil"), "lang", (("system", tr("Like the system", "Sistem gibi")), ("en", "English"), ("tr", "Türkçe")),
                    lambda: self.toast(tr("The language changes when Plain Maps is opened again", "Dil, Plain Maps yeniden açılınca değişir"))))
        page.add(g)
        g = Adw.PreferencesGroup(title=tr("Lines on the map", "Haritadaki hatlar"))
        g.add(slider(tr("Bus lines: width", "Otobüs hatları: kalınlık"), "web_width", 0.3, 3))
        g.add(slider(tr("Bus lines: strength", "Otobüs hatları: belirginlik"), "web_alpha", 0.0, 3))
        g.add(slider(tr("Metro, metrobus, tram and ferry lines: width", "Metro, metrobüs, tramvay ve vapur: kalınlık"), "rail_width", 0.3, 3))
        g.add(slider(tr("Chosen line, journey or trail: width", "Seçili hat, yolculuk ya da rota: kalınlık"), "line_width", 0.5, 2.5))
        page.add(g)
        g = Adw.PreferencesGroup(title=tr("Journeys", "Yolculuklar"))
        dol = Adw.SwitchRow(title=tr("Take dolmuş lines too", "Dolmuşları da kullan"), subtitle=tr("They go every few minutes, without a timetable; their times are estimates", "Tarifesiz, birkaç dakikada bir kalkarlar; saatleri tahmindir"), active=s["dolmus"])
        dol.connect("notify::active", lambda *_: (s.__setitem__("dolmus", dol.get_active()), self.panel.again() if self.panel.pages[-1][0] == self.city.route else None))
        g.add(dol)
        page.add(g)
        g = Adw.PreferencesGroup(title=tr("Without a connection", "Bağlantısız kullanım"))
        off = Adw.SwitchRow(title=tr("Offline mode", "Çevrimdışı kip"), subtitle=tr("Load nothing while looking at the map; only what is saved is shown", "Haritaya bakarken hiçbir şey yükleme; yalnızca kayıtlı olanları göster"), active=s["offline"])

        def offline(*_):
            s["offline"] = self.tiles.offline = off.get_active()
            self.tiles.failed.clear()
            self._tiles_ready()
            self.panel.again()
        off.connect("notify::active", offline)
        g.add(off)
        size = Adw.SpinRow.new_with_range(50, 10_000, 50)
        size.set_title(tr("Keep viewed map tiles, up to (MB)", "Bakılan harita karolarını sakla, en çok (MB)"))
        size.set_subtitle(tr(f"{self.tiles.cache.size() >> 20} MB used. The least recently used ones go first.", f"{self.tiles.cache.size() >> 20} MB dolu. En uzun süredir bakılmayanlar önce silinir."))
        size.set_value(s["cache_mb"])

        def limit(*_):
            s["cache_mb"] = int(size.get_value())
            self.tiles.cache.limit = s["cache_mb"] << 20
        size.connect("notify::value", limit)
        g.add(size)
        clear = Adw.ActionRow(title=tr("Viewed map tiles", "Bakılan harita karoları"), subtitle=tr("Offline cities and areas are not touched", "Çevrimdışı şehirlere ve alanlara dokunmaz"))

        def empty():
            self.tiles.cache.clear()
            size.set_subtitle("0 MB")
            d.add_toast(Adw.Toast(title=tr("Emptied", "Boşaltıldı")))
        clear.add_suffix(button(tr("Empty", "Boşalt"), empty))
        g.add(clear)
        page.add(g)
        g = Adw.PreferencesGroup(title=tr("Plugins", "Eklentiler"))
        for id in PLUGINS:
            r = Adw.SwitchRow(title=plugin(id).TITLE, subtitle=plugin(id).SUBTITLE, active=id in self.plugins.on)
            r.connect("notify::active", lambda r, _, id=id: self.plugins.set(id, r.get_active()))
            g.add(r)
        page.add(g)
        d.present(self)

    def open_keys(self):
        d = Adw.ShortcutsDialog()
        for title, items in ((tr("Map", "Harita"), ((tr("Map mode", "Harita modu"), "<Ctrl>1"), (tr("Trekking mode", "Trekking modu"), "<Ctrl>2"), (tr("Zoom", "Yakınlaştır"), "plus minus"), (tr("Move", "Kaydır"), "Left Right Up Down"))),
                             (tr("Panel", "Panel"), ((tr("Search", "Ara"), "<Ctrl>f"), (tr("Back", "Geri"), "Escape <Alt>Left"), (tr("Forward", "İleri"), "<Alt>Right"), (tr("Side panel", "Yan panel"), "F9"), (tr("Undo while drawing a trail", "Rota çizerken geri al"), "<Ctrl>z"),
                                                   (tr("Settings", "Ayarlar"), "<Ctrl>comma")))):
            s = Adw.ShortcutsSection(title=title)
            for t, a in items:
                s.add(Adw.ShortcutsItem(title=t, accelerator=a))
            d.add(s)
        d.present(self)

    def open_about(self):
        a = Adw.AboutDialog(application_name="Plain Maps", application_icon="app.plain.Maps", version="1.0", comments=tr(
            "One map with city transit and trekking that keeps working without a connection.", "Şehir içi ulaşımı ve trekkingi tek haritada toplayan, bağlantısız da çalışan harita."))
        a.add_legal_section(tr("Map data", "Harita verisi"), None, Gtk.License.CUSTOM,
                            "© OpenStreetMap contributors (ODbL)\n© OpenTopoMap (CC-BY-SA)\nEsri, Maxar, Earthstar Geographics\nMapzen terrain tiles\nESA WorldCover 2021 (CC BY 4.0)\nEMODnet Bathymetry (CC BY 4.0)\nWeather: Open-Meteo.com (CC BY 4.0)\nİBB Açık Veri Portalı · İETT\nEGO · ESHOT · Kocaeli Büyükşehir Belediyesi\nMetro İstanbul · Şehir Hatları · İzmir Metro · Tram İzmir · İZBAN · İZDENİZ\nBRouter · Nominatim\nOverture Maps Foundation, overturemaps.org: Meta, Microsoft and others (CDLA-Permissive-2.0), Foursquare OS Places © Foursquare Labs, Inc. (Apache-2.0, changed: filtered and merged)")
        a.present(self)

    def _close(self, *_):
        s = self.settings
        s.d["maximized"] = self.is_maximized()
        if not self.is_maximized():
            s.d["width"], s.d["height"] = self.get_width(), self.get_height()
        la, lo = self.view.center
        s.d["view"] = [round(lo, 6), round(la, 6), round(self.view.zoom, 2)]
        s.save()
        self.plugins.stop()
        self.jobs.shutdown()
        self.downloads.stop.set()
        return False


def set_scheme(s):
    Adw.StyleManager.get_default().set_color_scheme({"dark": Adw.ColorScheme.FORCE_DARK, "light": Adw.ColorScheme.FORCE_LIGHT}.get(s["theme"], Adw.ColorScheme.DEFAULT))
