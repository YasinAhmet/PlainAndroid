"""The main window: sidebar, pages, queue panel, player bar, menus and dialogs."""
import os
import time

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import remix, spotify, theme, yt
from .grab import unstick
from .lang import tr
from .actions import Actions
from .libpages import LibraryPage
from .model import duration
from .outputs import AUTO, EXTERNAL, SYSTEM, allowed
from .pages import ArtistPage, HomePage, ListingPage, PlaylistPage, SearchPage
from .playqueue import ALL, OFF, ONE
from .phonepage import PhonePage
from .syncpages import DownloadsPage, SpotifyPage
from .widgets import Cover, Link, Menu, TrackList, bg, box, button, clickable, free_memory, label
from .ytpages import CustomFeedsPage, FeedPage, FollowingPage

SPEEDS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)


class Window(Actions, Adw.ApplicationWindow):
    def __init__(self, app):
        s = app.settings
        super().__init__(application=app, title="Plain Media", default_width=s["width"], default_height=s["height"], width_request=760, height_request=420)
        self.app, self.player = app, app.player
        self.tick = self.tidy = 0
        self.dragging = False
        self.was_busy, self.busy_since = 0, 0
        self.nav = Adw.NavigationView(hexpand=True, animate_transitions=False)
        self.nav.connect("notify::visible-page", self._page_changed)

        self.search = Gtk.SearchEntry(placeholder_text=tr("Search, or paste a YouTube / Spotify link", "Ara ya da YouTube / Spotify bağlantısı yapıştır"), width_chars=44)
        self.search.connect("activate", lambda *_: self.do_search(self.search.get_text()))
        self.back = button("go-previous-symbolic", tr("Back", "Geri"), self.nav.pop, "flat")
        menu = Gio.Menu()
        menu.append(tr("Import a playlist…", "Liste aktar…"), "win.import")
        menu.append(tr("Settings", "Ayarlar"), "win.settings")
        menu.append(tr("Quit", "Çıkış"), "app.quit")
        bar = Adw.HeaderBar(title_widget=self.search)
        bar.pack_start(self.back)
        bar.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text=tr("Menu", "Menü")))

        body = box(self._sidebar(), self.nav, self._queue_panel(), vexpand=True)
        self.toasts = Adw.ToastOverlay(child=body)
        view = Adw.ToolbarView(content=box(self.toasts, self._player_bar(), vertical=True))
        view.add_top_bar(bar)
        self.set_content(view)
        tight = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 940sp"))  # the queue leaves more room to the page
        tight.connect("apply", lambda *_: self._sizes(230, 230))
        tight.connect("unapply", lambda *_: self._sizes(290, 320))
        self.add_breakpoint(tight)
        self._actions()

        self.home = HomePage(self)
        self.nav.push(self.home)
        for sig, f in (("track", self._track), ("state", self._state), ("queue", self._queue), ("seeked", self._position), ("failed", lambda _, m: self.toast(m))):
            self.player.connect(sig, f)
        app.playlists.listeners.append(self._playlists)
        app.spotify.listeners.append(self.spotify_changed)
        app.ytsync.listeners.append(self.account_changed)
        app.ytsync.done = self.account_synced
        self.connect("close-request", self._close)
        self.connect("notify::suspended", self._state)
        self.connect("map", self._state)
        self.connect("unmap", self._state)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        mouse = Gtk.GestureClick(button=8)  # the mouse's back button
        mouse.connect("pressed", lambda *_: self.nav.pop())
        self.add_controller(mouse)
        Link.watch(self)
        unstick(self)
        self._playlists()
        self._track()
        self._queue()
        self._state()
        self.set_focus(None)  # not the search entry, so that Space plays and pauses

    # ---- parts ----

    def _sidebar(self):
        self.side = Gtk.ListBox(css_classes=["navigation-sidebar"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.side.connect("row-activated", lambda _, r: self.open_root(r.target))
        for target, icon, text in (
                ("home", "go-home-symbolic", tr("Home", "Ana sayfa")), ("library", "folder-music-symbolic", tr("Library", "Kitaplık")),
                ("feed", "video-x-generic-symbolic", tr("Feed", "Akış")), ("feeds", "view-grid-symbolic", tr("Custom feeds", "Özel akışlar")),
                ("following", "avatar-default-symbolic", tr("Channels", "Kanallar")), ("spotify", "view-refresh-symbolic", "Spotify"),
                ("downloads", "folder-download-symbolic", tr("Downloads", "İndirilenler")),
                ("phone", "phone-symbolic", tr("Phone", "Telefon"))):
            self.side.append(self._side_row(target, icon, text))
        add = Gio.Menu()
        add.append(tr("New playlist…", "Yeni liste…"), "win.new-playlist")
        add.append(tr("Import from Spotify or YouTube…", "Spotify ya da YouTube'dan aktar…"), "win.import")
        self.lists = Gtk.ListBox(css_classes=["navigation-sidebar"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.lists.connect("row-activated", lambda _, r: self.open_root(r.target))
        self.status = label("", "label-dim", max_width_chars=1, hexpand=True, margin_start=14, margin_end=10, margin_bottom=8, visible=False)
        return box(self.side,
                   box(label(tr("Playlists", "Listeler"), "label-dim", hexpand=True),
                       Gtk.MenuButton(icon_name="list-add-symbolic", menu_model=add, css_classes=["flat"], tooltip_text=tr("Add a playlist", "Liste ekle")),
                       margin_start=14, margin_end=6, margin_top=6),
                   Gtk.ScrolledWindow(child=self.lists, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), self.status,
                   vertical=True, width_request=210, hexpand=False, css_classes=["sidebar-box"])

    def _side_row(self, target, icon, text):
        r = Gtk.ListBoxRow(child=box(Gtk.Image(icon_name=icon), label(text, tooltip_text=text, max_width_chars=1, hexpand=True), spacing=10))
        r.target = target
        return r

    def _queue_panel(self):
        self.big = Cover(256)  # with the panel's 290: see _sizes
        clickable(self.big, tr("Go to album", "Albüme git"), self._to_album)
        self.queue = TrackList(self, queue=True)
        self.panel = box(box(self.big, margin_top=16, margin_bottom=10, halign=Gtk.Align.CENTER),
                         box(label(tr("Queue", "Sıra"), "heading", hexpand=True),
                             button("edit-clear-all-symbolic", tr("Clear upcoming", "Sıradakileri temizle"), self.player.clear_upcoming),
                             margin_start=14, margin_end=8),
                         self.queue, vertical=True, width_request=290, hexpand=False, css_classes=["queue-box"], visible=self.app.settings["panel"])
        return self.panel

    def _sizes(self, queue, ends):
        """Widths of the queue panel and of both ends of the player bar (equal, so that the buttons stay in the middle)."""
        self.panel.set_size_request(queue, -1)
        self.big.resize(queue - 34)
        self.left.set_size_request(ends, -1)
        self.right.set_size_request(ends, -1)

    def _to_album(self):
        if self.player.track:
            self.go_album(self.player.track)

    def _player_bar(self):
        p = self.player
        self.cover = Cover(52)
        clickable(self.cover, tr("Go to album", "Albüme git"), self._to_album)
        self.title, self.artist = Link(self._to_album, "heading", max_width_chars=1), Link(lambda: self.go_artist(p.track), "label-dim", max_width_chars=1)
        left = box(self.cover, box(self.title, self.artist, vertical=True, valign=Gtk.Align.CENTER, hexpand=True), spacing=12, width_request=320, hexpand=False)
        self.left = left
        g = Gtk.GestureClick(button=3)
        g.connect("pressed", lambda _g, _n, x, y: p.track and self.track_menu(left, p.track, (x, y)))
        left.add_controller(g)
        self.b_shuffle = button("media-playlist-shuffle-symbolic", tr("Shuffle", "Karıştır"), lambda: p.set_shuffle(not p.q.shuffle))
        self.b_play = button("media-playback-start-symbolic", tr("Play / pause (Space)", "Çal / duraklat (Boşluk)"), p.toggle, "circular", "play-main")
        self.b_repeat = button("media-playlist-repeat-symbolic", tr("Repeat", "Yinele"), self._repeat)
        self.jumps = [button(f"media-seek-{d}-symbolic", tip, lambda n_=n: p.seek(p.position() + n_)) for d, n, tip in
                      (("backward", -10, tr("Back 10 s", "10 sn geri")), ("forward", 10, tr("Forward 10 s", "10 sn ileri")))]  # for long ones
        self.b_heart = button("starred-symbolic", tr("Favourite", "Favori"), lambda: p.track and self.favourite(p.track))
        controls = box(self.b_shuffle, button("media-skip-backward-symbolic", tr("Previous", "Önceki"), p.prev), self.jumps[0], self.b_play, self.jumps[1],
                       button("media-skip-forward-symbolic", tr("Next", "Sonraki"), p.next), self.b_repeat, spacing=8, halign=Gtk.Align.CENTER)
        self.elapsed, self.total = (label("0:00", "label-dim", "numeric", width_chars=6, xalign=x) for x in (1, 0))
        self.seek = Gtk.Scale(hexpand=True, draw_value=False, css_classes=["seek"], adjustment=Gtk.Adjustment(upper=1, step_increment=5, page_increment=10))
        self.seek.update_property([Gtk.AccessibleProperty.LABEL], [tr("Position", "Konum")])
        self.seek.connect("change-value", self._seek_change)
        self.seek.set_has_tooltip(True)
        self.seek.connect("query-tooltip", self._seek_tip)
        center = box(controls, box(self.elapsed, self.seek, self.total, spacing=8), vertical=True, spacing=2, hexpand=True)
        self.b_menu = Gtk.MenuButton(icon_name="view-more-symbolic", css_classes=["flat", "circular"], valign=Gtk.Align.CENTER,
                                     tooltip_text=tr("Speed, sleep timer", "Hız, uyku zamanlayıcısı"), direction=Gtk.ArrowType.UP)
        self.b_menu.set_create_popup_func(self._bar_menu)
        self.b_mute = button("audio-volume-high-symbolic", tr("Mute", "Sesi kapat"), self._mute)
        self.vol = Gtk.Scale(width_request=100, draw_value=False, valign=Gtk.Align.CENTER, adjustment=Gtk.Adjustment(upper=1, step_increment=0.05, page_increment=0.1))
        self.vol.update_property([Gtk.AccessibleProperty.LABEL], [tr("Volume", "Ses")])
        self.vol.set_value(p.volume)
        self.vol.connect("value-changed", lambda s: self.set_volume(s.get_value()))
        self.b_panel = button("sidebar-show-right-symbolic", tr("Show queue", "Sırayı göster"), self._toggle_panel)
        self.vol.set_has_tooltip(True)
        self.vol.connect("query-tooltip", lambda _w, _x, _y, _k, tip: tip.set_text(tr(f"Volume: {p.volume:.0%}", f"Ses: %{p.volume * 100:.0f}")) or True)
        self.right = right = box(Gtk.Box(hexpand=True), self.b_menu, self.b_mute, self.vol, self.b_panel, spacing=4, width_request=320, hexpand=False)
        left.append(self.b_heart)
        self._icons()
        return box(left, center, right, spacing=18, css_classes=["player-bar"])

    # ---- actions and keys ----

    def _actions(self):
        for name, f in (("new-playlist", lambda: self.ask_name(tr("New playlist", "Yeni liste"), "", self.app.playlists.create)), ("import", self.ask_import),
                        ("settings", self.settings), ("find", self.search.grab_focus), ("next", self.player.next), ("prev", self.player.prev),
                        ("back", self.nav.pop), ("louder", lambda: self.set_volume(self.player.volume + 0.05)), ("quieter", lambda: self.set_volume(self.player.volume - 0.05))):
            a = Gio.SimpleAction(name=name)
            a.connect("activate", lambda _a, _p, f_=f: f_())
            self.add_action(a)
        for name, keys in (("win.find", ["<Ctrl>f", "<Ctrl>l"]), ("win.new-playlist", ["<Ctrl>n"]), ("win.next", ["<Ctrl>Right"]), ("win.prev", ["<Ctrl>Left"]),
                           ("win.louder", ["<Ctrl>Up"]), ("win.quieter", ["<Ctrl>Down"]), ("win.back", ["<Alt>Left"]), ("app.quit", ["<Ctrl>q"]), ("window.close", ["<Ctrl>w"])):
            self.app.set_accels_for_action(name, keys)

    def _key(self, _c, key, _code, mods):
        if key == Gdk.KEY_space and not mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK) and not isinstance(self.get_focus(), Gtk.Text) \
                and not self.get_visible_dialog():
            self.player.toggle()
            return True
        return False

    def _bar_menu(self, btn):
        """Built when opened, so the timer shows what is left."""
        g, menu, p = Gio.SimpleActionGroup(), Gio.Menu(), self.player
        sp = Gio.SimpleAction.new_stateful("speed", GLib.VariantType("s"), GLib.Variant("s", str(p.speed)))
        sp.connect("activate", lambda _a, v: p.set_speed(float(v.get_string())))
        now = "song" if p.stop_after else "on" if p.sleep_id else "off"
        sl = Gio.SimpleAction.new_stateful("sleep", GLib.VariantType("s"), GLib.Variant("s", now))
        sl.connect("activate", lambda _a, v: self._sleep(v.get_string()))
        g.add_action(sp)
        g.add_action(sl)
        speed, sleep = Gio.Menu(), Gio.Menu()
        for v in SPEEDS:
            speed.append(f"{v:g}×", f"m.speed::{v}")
        if p.sleep_id:
            left = max(1, round((p.sleep_until - time.time()) / 60))
            sleep.append(tr(f"{left} min left", f"{left} dk kaldı"), "m.sleep::on")
        sleep.append(tr("Off", "Kapalı"), "m.sleep::off")
        for n in (15, 30, 45, 60, 90):
            sleep.append(tr(f"{n} minutes", f"{n} dakika"), f"m.sleep::{n}")
        sleep.append(tr("End of this song", "Bu şarkının sonunda"), "m.sleep::song")
        menu.append_submenu(tr(f"Speed ({p.speed:g}×)", f"Hız ({p.speed:g}×)"), speed)
        menu.append_submenu(tr("Sleep timer", "Uyku zamanlayıcısı"), sleep)
        pop = Gtk.PopoverMenu(menu_model=menu)
        pop.insert_action_group("m", g)
        btn.set_popover(pop)

    def _sleep(self, v):
        if v == "on":
            return
        self.player.sleep(int(v) if v.isdigit() else None, v == "song")
        self.toast(tr("Sleep timer off", "Uyku zamanlayıcısı kapandı") if v == "off" else tr("Stops at the end of this song", "Bu şarkının sonunda duracak")
                   if v == "song" else tr(f"Stops in {v} minutes", f"{v} dakika sonra duracak"))

    # ---- navigation ----

    ROOTS = {"library": LibraryPage, "feed": FeedPage, "feeds": CustomFeedsPage, "following": FollowingPage, "spotify": SpotifyPage, "downloads": DownloadsPage, "phone": PhonePage}

    def open_root(self, target):
        """A sidebar entry: starts a fresh page stack."""
        if target == "home":
            self.home.reload()
            self.nav.replace([self.home])
        elif target in self.ROOTS:
            self.nav.replace([self.home, self.ROOTS[target](self)])
        elif self.app.playlists.get(target):
            self.nav.replace([self.home, PlaylistPage(self, target)])

    def _page_changed(self, *_):
        page = self.nav.get_visible_page()
        if self.tidy:
            GLib.source_remove(self.tidy)
        self.tidy = GLib.timeout_add_seconds(3, self._tidy)
        self.back.set_sensitive(bool(page and self.nav.get_previous_page(page)))
        if page:
            page.refresh()
        target = getattr(page, "root", None) or getattr(page, "pid", None)
        for lb in (self.side, self.lists):
            r = next((x for x in self._rows(lb) if x.target == target), None)
            lb.select_row(r) if r else lb.unselect_all()

    def _tidy(self):
        self.tidy = 0
        return free_memory()

    @staticmethod
    def _rows(lb):
        r = lb.get_first_child()
        while r:
            if isinstance(r, Gtk.ListBoxRow):
                yield r
            r = r.get_next_sibling()

    def open_card(self, c):
        now = getattr(self.nav.get_visible_page(), "card", None)
        if now and (now.kind, now.id) == (c.kind, c.id):
            return  # already there
        self.nav.push(ArtistPage(self, c) if c.kind == "artist" else ListingPage(self, c))

    def do_search(self, q):
        q = q.strip()
        if not q:
            return
        self.set_focus(None)
        if self.open_links(q):
            return
        page = self.nav.get_visible_page()
        if isinstance(page, SearchPage):
            self.nav.pop()  # one search page is enough to go back through
        self.nav.push(SearchPage(self, q))

    def open_music_folder(self):
        self.open_folder(self.app.library.root)

    def open_folder(self, path):
        os.makedirs(path, exist_ok=True)
        Gtk.FileLauncher(file=Gio.File.new_for_path(str(path))).launch(self, None, None)

    def reload_page(self, root=None):
        """The page on screen, after something outside it changed."""
        page = self.nav.get_visible_page()
        if hasattr(page, "reload") and root in (None, page.root):
            page.reload()
        elif page:
            page.refresh()

    # ---- player state ----

    def _track(self, *_):
        t = self.player.track
        self.title.put(t.title if t else tr("Nothing playing", "Bir şey çalmıyor"), None if t else "")
        self.artist.put(t.artist if t else "")
        for c in (self.cover, self.big):
            c.set_can_target(bool(t))
        self.cover.set(t.thumb if t else "")
        self.big.set(t.thumb if t else "")
        self.set_title(f"{t.title} · {t.artist}" if t else "Plain Media")
        for b in self.jumps:
            b.set_visible(bool(t and t.dur >= 600))
        self._heart()
        self.queue.show_row(self.player.q.pos)
        self._refresh()
        self._position()

    def _heart(self):
        t = self.player.track
        self.b_heart.set_visible(bool(t))
        on = bool(t) and self.app.playlists.has("fav", t.key)
        self.b_heart.set_icon_name("starred-symbolic" if on else "non-starred-symbolic")
        (self.b_heart.add_css_class if on else self.b_heart.remove_css_class)("on")

    def _refresh(self):
        self.queue.refresh()
        page = self.nav.get_visible_page()
        if page:
            page.refresh()

    def _state(self, *_):
        p = self.player
        if p.playing:
            self._to_video({"pause": True})  # one of the two at a time
        self.b_play.set_icon_name("content-loading-symbolic" if p.loading and p.playing else "media-playback-pause-symbolic" if p.playing else "media-playback-start-symbolic")
        self.b_play.set_sensitive(p.track is not None)
        # the clock runs only while somebody can see it
        run = p.playing and self.get_mapped() and not self.is_suspended()
        if run and not self.tick:
            self.tick = GLib.timeout_add(500, self._position)
        elif not run and self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0
        self._position()

    def _position(self, *_):
        n, at = self.player.length(), self.player.position()
        self.seek.set_sensitive(n > 0)
        if not self.dragging:
            self.seek.get_adjustment().set_upper(max(n, 1))
            self.seek.set_value(at)
            self.elapsed.set_label(duration(int(at)) or "0:00")
        self.total.set_label(duration(int(n)) or "0:00")
        return GLib.SOURCE_CONTINUE

    def _seek_tip(self, s, x, _y, key, tip):
        """The time under the pointer."""
        r, n = s.get_range_rect(), self.player.length()
        if key or n <= 0 or r.width <= 0:
            return False
        tip.set_text(duration(int(n * max(0, min((x - r.x) / r.width, 1)))) or "0:00")
        return True

    def _seek_change(self, _s, _how, v):
        """Dragging moves the slider at once and seeks when it rests for a moment."""
        if self.dragging:
            GLib.source_remove(self.dragging)
        v = max(0, min(v, self.player.length()))
        self.elapsed.set_label(duration(int(v)) or "0:00")

        def go():
            self.dragging = False
            self.player.seek(v)
            return GLib.SOURCE_REMOVE
        self.dragging = GLib.timeout_add(180, go)
        return False

    def _queue(self, *_):
        ts = self.player.q.play_order()
        old = self.queue.tracks
        if len(ts) != len(old) or any(a is not b for a, b in zip(ts, old)):
            self.queue.set_tracks(ts)
            GLib.idle_add(lambda: self.queue.show_row(self.player.q.pos) and False)
        self.queue.refresh()
        self._icons()

    def _icons(self):
        q = self.player.q
        (self.b_shuffle.add_css_class if q.shuffle else self.b_shuffle.remove_css_class)("on")
        (self.b_repeat.add_css_class if q.repeat != OFF else self.b_repeat.remove_css_class)("on")
        self.b_repeat.set_icon_name("media-playlist-repeat-song-symbolic" if q.repeat == ONE else "media-playlist-repeat-symbolic")
        self.b_repeat.set_tooltip_text({OFF: tr("Repeat: off", "Yineleme: kapalı"), ALL: tr("Repeat: all", "Yineleme: hepsi"), ONE: tr("Repeat: this song", "Yineleme: bu şarkı")}[q.repeat])

    def _repeat(self):
        self.player.set_repeat({OFF: ALL, ALL: ONE, ONE: OFF}[self.player.q.repeat])

    def set_volume(self, v):
        self.player.set_volume(v)
        v = self.player.volume
        if abs(self.vol.get_value() - v) > 0.001:
            self.vol.set_value(v)
        self.b_mute.set_icon_name(f"audio-volume-{'muted' if v == 0 else 'low' if v < 0.34 else 'medium' if v < 0.67 else 'high'}-symbolic")
        if v:
            self.loud = v

    def _mute(self):
        self.set_volume(0 if self.player.volume else getattr(self, "loud", 0.8))

    def _toggle_panel(self):
        on = not self.panel.get_visible()
        self.panel.set_visible(on)
        self.app.settings["panel"] = on

    # ---- playlists ----

    def _playlists(self):
        for r in list(self._rows(self.lists)):
            self.lists.remove(r)
        for p in self.app.playlists.all:
            r = self._side_row(p["id"], "starred-symbolic" if p.get("source") == "fav" else "view-list-symbolic", p["name"])
            g = Gtk.GestureClick(button=3)
            g.connect("pressed", lambda _g, _n, x, y, r_=r: self._playlist_menu(r_, x, y))
            r.add_controller(g)
            self.lists.append(r)
        page = self.nav.get_visible_page()
        if isinstance(page, PlaylistPage):
            page.reload()
        if page:
            self._page_changed()

    def _playlist_menu(self, r, x, y):
        m = Menu()
        m.add(tr("Play", "Çal"), lambda: self.player.play_list(self.app.playlists.tracks(r.target), 0, False))
        m.add(tr("Download", "İndir"), lambda: self.download(self.app.playlists.tracks(r.target), self.app.playlists.get(r.target)["name"]))
        m.add(tr("Rename…", "Yeniden adlandır…"), lambda: self.rename_playlist(r.target))
        m.add(tr("Delete…", "Sil…"), lambda: self.delete_playlist(r.target))
        m.popup(r, (x, y))

    def add_to(self, pid, tracks):
        n, name = self.app.playlists.add(pid, tracks), self.app.playlists.get(pid)["name"]
        self.toast(tr(f"Added to {name}", f"{name} listesine eklendi") if n else tr(f"Already in {name}", f"Zaten {name} listesinde"))

    def save_list(self, name, tracks, source):
        self.app.playlists.mirror(source, name, tracks)  # the same list again is brought up to date
        self.toast(tr(f"Saved: {name}", f"Kaydedildi: {name}"))

    def rename_playlist(self, pid):
        p = self.app.playlists.get(pid)
        self.ask_name(tr("Rename playlist", "Listeyi yeniden adlandır"), p["name"], lambda n: self.app.playlists.rename(pid, n))

    def delete_playlist(self, pid):
        p = self.app.playlists.get(pid)

        def go():
            page = self.nav.get_visible_page()
            if getattr(page, "pid", None) == pid:
                self.open_root("home")
            self.app.playlists.delete(pid)
        self.confirm(tr(f"Delete “{p['name']}”?", f"“{p['name']}” silinsin mi?"), tr("Downloaded songs stay on the computer.", "İndirilen şarkılar bilgisayarda kalır."), tr("Delete", "Sil"), go)

    # ---- downloads ----

    def downloads_changed(self):
        d = self.app.downloader
        n = d.busy
        self.say("downloads", tr(f"Downloading: {n} left", f"İndiriliyor: {n} kaldı") if n else "")
        self._refresh()
        page = self.nav.get_visible_page()
        if isinstance(page, DownloadsPage):
            page.reload()
        if self.was_busy and not n:
            since = [j for j in d.jobs if j.at >= self.busy_since]
            failed = sum(j.state == "failed" for j in since)
            self.toast(tr("Downloads finished", "İndirmeler bitti") + (tr(f", {failed} failed", f", {failed} başarısız") if failed else ""))
            if isinstance(page, LibraryPage):
                page.reload()
        elif n and not self.was_busy:
            self.busy_since = int(time.time())
        self.was_busy = n

    # ---- importing ----

    def ask_import(self):
        self.ask_name(tr("Import a playlist", "Liste aktar"), "", self._import, tr("Paste the link of a public Spotify or YouTube playlist.", "Herkese açık bir Spotify ya da YouTube listesinin bağlantısını yapıştır."), tr("Import", "Aktar"))

    def _import(self, link):
        sp, pl = spotify.target(link), yt.playlist_id(link)
        if sp:
            self.import_spotify(*sp)
        elif pl:
            self.say("import", tr("Reading the playlist…", "Liste okunuyor…"))

            def done(p, err):
                self.say("import", "")
                if err or not p.tracks:
                    self.toast(err or tr("There are no playable songs here.", "Burada çalınabilir şarkı yok."))
                else:
                    self.save_list(p.title or "YouTube", p.tracks, "yt:" + pl)
            bg(lambda: remix.whole(pl), done)
        else:
            self.toast(tr("That isn't a playlist link", "Bu bir liste bağlantısı değil"))

    # ---- messages and dialogs ----

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=3))

    def say(self, who, text):
        """The status line under the playlists; downloads and an import can both be running."""
        self.notes = {**getattr(self, "notes", {}), who: text}
        all_ = "\n".join(v for v in self.notes.values() if v)
        self.status.set_label(all_)
        self.status.set_visible(bool(all_))

    def info(self, title, text):
        d = Adw.AlertDialog(heading=title, body=text)
        d.add_response("ok", tr("OK", "Tamam"))
        d.present(self)

    def confirm(self, title, text, yes, go):
        d = Adw.AlertDialog(heading=title, body=text, default_response="no", close_response="no")
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", yes)
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.connect("response", lambda _, r: r == "yes" and go())
        d.present(self)

    def ask_name(self, title, text, go, body="", yes=None):
        e = Gtk.Entry(text=text, activates_default=True)
        d = Adw.AlertDialog(heading=title, body=body, extra_child=e, default_response="yes", close_response="no")
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", yes or tr("Save", "Kaydet"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_response_enabled("yes", bool(text.strip()))
        e.connect("changed", lambda *_: d.set_response_enabled("yes", bool(e.get_text().strip())))
        d.connect("response", lambda _, r: r == "yes" and e.get_text().strip() and go(e.get_text().strip()))
        d.present(self)
        e.grab_focus()

    def settings(self):
        s = self.app.settings
        d = Adw.PreferencesDialog(title=tr("Settings", "Ayarlar"))
        page, g1, g2 = Adw.PreferencesPage(), Adw.PreferencesGroup(), Adw.PreferencesGroup(title=tr("Storage", "Depolama"))
        langs = ("system", "tr", "en")
        lang = Adw.ComboRow(title=tr("Language", "Dil"), subtitle=tr("Takes effect at the next start", "Bir sonraki açılışta geçerli olur"),
                            model=Gtk.StringList.new([tr("System", "Sistem"), "Türkçe", "English"]), selected=langs.index(s["lang"]) if s["lang"] in langs else 0)
        lang.connect("notify::selected", lambda *_: s.__setitem__("lang", langs[lang.get_selected()]))
        keep = Adw.SwitchRow(title=tr("Keep playing when the window is closed", "Pencere kapanınca çalmaya devam et"), active=s["background"],
                             subtitle=tr("Control it with the media keys; Ctrl+Q quits", "Medya tuşlarıyla yönetilir; Ctrl+Q tamamen kapatır"))
        keep.connect("notify::active", lambda *_: s.__setitem__("background", keep.get_active()))
        g1.add(lang)
        g1.add(keep)
        def combo(title, sub, key, vals, group):
            r = Adw.ComboRow(title=title, subtitle=sub, model=Gtk.StringList.new([t for _, t in vals]), selected=next((i for i, (v, _) in enumerate(vals) if v == s[key]), 0))
            r.connect("notify::selected", lambda *_: s.__setitem__(key, vals[r.get_selected()][0]))
            group.add(r)
        combo(tr("Clicking a YouTube video", "YouTube videosuna tıklayınca"), "", "yt_click", [("watch", tr("Watch it", "İzle")), ("listen", tr("Only listen", "Yalnızca dinle"))], g1)
        combo(tr("Region for blocked videos", "Engelli videolar için bölge"), tr("Tried when a video or page is blocked in your country", "Bir video ya da sayfa ülkende engelliyse denenir"), "region",
              [("", tr("Off", "Kapalı")), *((c, c) for c in ("US", "GB", "DE", "FR", "NL", "SE", "CA", "JP", "TR"))], g1)
        g3 = Adw.PreferencesGroup(title=tr("Downloads", "İndirme"))
        combo(tr("At the same time", "Aynı anda"), "", "parallel", [(n, str(n)) for n in (1, 2, 3, 4)], g3)
        combo(tr("Cover pictures in songs", "Şarkılara kapak resmi"), "", "cover", [("high", tr("Large", "Büyük")), ("low", tr("Small", "Küçük")), ("none", tr("None", "Yok"))], g3)
        find = Adw.SwitchRow(title=tr("Find the real album", "Gerçek albümü bul"), subtitle=tr("Looks a song without an album up on YouTube Music", "Albümü olmayan şarkıyı YouTube Music'te arar"), active=s["find_album"])
        find.connect("notify::active", lambda *_: s.__setitem__("find_album", find.get_active()))
        g3.add(find)
        limit = Adw.SpinRow.new_with_range(100, 20000, 100)
        limit.set_title(tr("Cache limit (MB)", "Önbellek sınırı (MB)"))
        limit.set_subtitle(tr("Played songs are kept here so they start at once", "Çalınan şarkılar hemen başlasın diye burada tutulur"))
        limit.set_value(s["cache_mb"])
        limit.connect("notify::value", lambda *_: s.__setitem__("cache_mb", int(limit.get_value())))
        used = Adw.ActionRow(title=tr("Cache", "Önbellek"), subtitle=f"{self.app.streams.size() / 1e6:.0f} MB")
        clear = Gtk.Button(label=tr("Clear", "Temizle"), valign=Gtk.Align.CENTER)

        def clear_cache(*_):
            t = self.player.track
            self.app.streams.trim(keep=t.key if t else "", limit=0)
            used.set_subtitle(f"{self.app.streams.size() / 1e6:.0f} MB")
        clear.connect("clicked", clear_cache)
        used.add_suffix(clear)
        hist = Adw.ActionRow(title=tr("Listening history", "Dinleme geçmişi"), subtitle=tr("Kept only on this computer", "Yalnızca bu bilgisayarda tutulur"))
        forget = Gtk.Button(label=tr("Clear", "Temizle"), valign=Gtk.Align.CENTER)
        forget.connect("clicked", lambda *_: (self.app.history.clear(), self.home.reload(), forget.set_sensitive(False)))
        hist.add_suffix(forget)
        for r in (limit, used, hist):
            g2.add(r)
        for g in (self.look_group(), g1, self.output_group(d), g3, g2, self.discord_group(d), self.account_group()):
            page.add(g)
        d.add(page)
        d.present(self)

    def look_group(self):
        app, s = self.app, self.app.settings
        g = Adw.PreferencesGroup(title=tr("Appearance", "Görünüm"))
        keys = [*theme.THEMES, theme.CUSTOM]
        names = [tr(*t[:2]) for t in theme.THEMES.values()] + [tr("Custom", "Özel")]
        pick = Adw.ComboRow(title=tr("Theme", "Tema"), model=Gtk.StringList.new(names), selected=keys.index(s["theme"]) if s["theme"] in keys else 0)

        def colour(title, key, now):
            """A row that opens the colour picker; [now]() is the colour in use."""
            def rgba():
                c = Gdk.RGBA()
                c.parse(now())
                return c

            def chosen(*_):
                c = b.get_rgba()
                c = "#" + "".join(f"{round(x * 255):02X}" for x in (c.red, c.green, c.blue))
                if c != now().upper():
                    s[key] = c
                    app.restyle()
                    reset.set_sensitive(bool(s["accent"]))
            b = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(title=title, with_alpha=False), rgba=rgba(), valign=Gtk.Align.CENTER)
            b.connect("notify::rgba", chosen)
            r = Adw.ActionRow(title=title, activatable_widget=b)
            r.add_suffix(b)
            return r, lambda: b.set_rgba(rgba())
        reset = button("edit-undo-symbolic", tr("Back to the standard colour", "Standart renge dön"), lambda: standard(), "flat")
        reset.set_sensitive(bool(s["accent"]))
        back, show_back = colour(tr("Background colour", "Arka plan rengi"), "background_color", lambda: theme.base(s)[0])
        accent, show_accent = colour(tr("Accent colour", "Vurgu rengi"), "accent", lambda: theme.accent(s))
        back.set_subtitle(tr("The text and all other shades follow it", "Yazı ve diğer tüm tonlar buna uyar"))
        back.set_visible(s["theme"] == theme.CUSTOM)

        def themed(*_):
            new = keys[pick.get_selected()]
            if new == theme.CUSTOM and not s["background_color"]:
                s["background_color"] = theme.base(s)[0]  # start from what was on screen
            s["theme"] = new
            app.restyle()
            back.set_visible(new == theme.CUSTOM)
            show_back()

        def standard():
            s["accent"] = ""
            app.restyle()
            show_accent()
            reset.set_sensitive(False)
        pick.connect("notify::selected", themed)
        accent.add_suffix(reset)
        for r in (pick, back, accent):
            g.add(r)
        return g

    def output_group(self, dialog):
        """Which device plays; the rows follow what is connected while the settings are open."""
        s, out = self.app.settings, self.app.outputs
        g = Adw.PreferencesGroup(title=tr("Sound output", "Ses çıkışı"), description=tr("For music and videos. Automatic: a connected headphone or other external device, else the monitor. With neither, nothing plays.",
                                                                                        "Müzik ve videolar için. Otomatik: bağlı kulaklık ya da başka harici aygıt, yoksa monitör. İkisi de yoksa çalmaz."))
        pick = Adw.ComboRow(title=tr("Play on", "Çalınacak yer"))
        g.add(pick)
        keys, rows, busy = [], [], [False]

        def fill():
            mode, was = s["output"], list(keys)
            vals = [(AUTO, tr("Automatic", "Otomatik")), (SYSTEM, tr("The system's output", "Sistemin çıkışı")), *((o.name, o.title) for o in out.outs)]
            if mode not in [k for k, _ in vals]:
                vals.append((mode, (s["output_title"] or mode) + tr(" (not connected)", " (bağlı değil)")))
            busy[0] = True
            keys[:] = vals
            if keys != was:
                pick.set_model(Gtk.StringList.new([t for _, t in vals]))
            pick.set_selected([k for k, _ in vals].index(mode))
            now = out.title(out.target) if out.target else ""
            pick.set_subtitle(GLib.markup_escape_text(tr("Now: ", "Şu an: ") + now) if now else tr("Nothing to play on", "Çalacak aygıt yok") if out.target is None else "")
            ext = [o for o in out.outs if o.kind == EXTERNAL] if mode != SYSTEM else []
            if [o.name for o in ext] != [r.name for r in rows]:
                for r in rows:
                    g.remove(r)
                rows.clear()
                for o in ext:
                    r = Adw.SwitchRow(title=GLib.markup_escape_text(o.title), subtitle=tr("Automatic may use it", "Otomatik seçim bunu kullanabilir")
                                      + (tr("; it has a microphone, so it may only be a headphone jack", "; mikrofonu var, yalnızca kulaklık girişi olabilir") if o.mic else ""))
                    r.name = o.name
                    r.connect("notify::active", lambda r, _: busy[0] or out.use(r.name, r.get_active()))
                    g.add(r)
                    rows.append(r)
            for r, o in zip(rows, ext):
                r.set_active(allowed(o, s["output_use"]))
            busy[0] = False

        pick.connect("notify::selected", lambda *_: busy[0] or out.pick(keys[pick.get_selected()][0]))
        fill()
        out.listeners.append(fill)
        dialog.connect("closed", lambda *_: fill in out.listeners and out.listeners.remove(fill))
        return g

    def discord_group(self, dialog):
        s, dc = self.app.settings, self.app.discord
        g = Adw.PreferencesGroup(title="Discord", description=tr("Shows the song that is playing on your Discord profile. The ID names the app there: make an application called “Plain Media” at discord.com/developers/applications and copy its Application ID.",
                                                                 "Çalan şarkıyı Discord profilinde gösterir. Kimlik, uygulamanın oradaki adını belirler: discord.com/developers/applications adresinde “Plain Media” adlı bir uygulama oluştur ve Application ID değerini kopyala."))
        on = Adw.SwitchRow(title=tr("Show what I'm listening to", "Ne dinlediğimi göster"), subtitle=dc.status(), active=s["discord"])
        id_ = Adw.EntryRow(title=tr("Application ID", "Uygulama kimliği"), text=s["discord_id"], show_apply_button=True, input_purpose=Gtk.InputPurpose.DIGITS)

        def switched(*_):
            s["discord"] = on.get_active()
            dc.changed()

        def named(*_):
            v = id_.get_text().strip()
            ok = not v or v.isascii() and v.isdigit() and 17 <= len(v) <= 20
            id_.remove_css_class("error") if ok else id_.add_css_class("error")
            if ok:
                s["discord_id"] = v
                dc.changed()
        on.connect("notify::active", switched)
        id_.connect("apply", named)
        dc.on_status = on.set_subtitle
        dialog.connect("closed", lambda *_: setattr(dc, "on_status", None))
        g.add(on)
        g.add(id_)
        return g

    def _close(self, *_):
        s = self.app.settings
        if not self.is_maximized():
            s["width"], s["height"] = self.get_default_size()
        if s["background"] and (self.player.playing or self.app.busy()):
            self.set_visible(False)
            GLib.timeout_add_seconds(1, free_memory)
            return True
        self.app.quit()
        return True
