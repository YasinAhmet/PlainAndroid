"""The Spotify page (profile, sync, artists) and the downloads page."""
import os

from gi.repository import Adw, Gio, GLib, Gtk

from . import feeds, spotify
from .downloads import ACTIVE
from .lang import tr

from .pagebase import Page, pill
from .widgets import Cover, Loader, Menu, RowList, box, button, label, menu_button, tick, toggles


def check_dialog(win, title, note, rows, yes, go, extra=None):
    """A dialog with rows to tick. [rows]: [(value, title, subtitle, on)]; [go](the ticked values)."""
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START)
    checks = []
    for v, name, sub, on in rows:
        c = Gtk.CheckButton(active=on, valign=Gtk.Align.CENTER)
        r = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle=GLib.markup_escape_text(sub), activatable_widget=c)
        r.add_prefix(c)
        lst.append(r)
        checks.append((v, c))
    d = Adw.Dialog(title=title, content_width=520, content_height=620)
    ok = Gtk.Button(label=yes, css_classes=["suggested-action"])
    all_ = Gtk.Button(label=tr("All / none", "Tümü / hiçbiri"))

    def flip(*_):
        on = not all(c.get_active() for _, c in checks)
        for _, c in checks:
            c.set_active(on)

    def done(*_):
        got = [v for v, c in checks if c.get_active()]
        d.close()
        if got:
            go(got)
    all_.connect("clicked", flip)
    ok.connect("clicked", done)
    bar = Adw.HeaderBar()
    bar.pack_start(all_)
    bar.pack_end(ok)
    bar.set_show_end_title_buttons(False)
    b = box(vertical=True, spacing=10, margin_start=14, margin_end=14, margin_bottom=14, margin_top=6)
    if note:
        b.append(label(note, "dim", wrap=True))
    if extra:
        b.append(extra)
    b.append(Gtk.ScrolledWindow(child=lst, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
    tv = Adw.ToolbarView(content=b)
    tv.add_top_bar(bar)
    d.set_child(tv)
    d.present(win)


class SpotifyPage(Page):
    root = "spotify"

    def __init__(self, win):
        super().__init__(win, "Spotify")
        self.sp, s = win.app.spotify, win.app.settings
        self.entry = Gtk.Entry(placeholder_text=tr("Profile link, username or playlist link", "Profil bağlantısı, kullanıcı adı ya da liste bağlantısı"), hexpand=True)
        self.entry.connect("activate", lambda *_: self.find(self.entry.get_text()))
        self.go = Gtk.Button(label=tr("Find", "Bul"), css_classes=["pill", "suggested-action"], valign=Gtk.Align.CENTER)
        self.go.connect("clicked", lambda *_: self.find(self.entry.get_text()))
        self.sync = pill(tr("Sync", "Eşitle"), "view-refresh-symbolic", lambda: self.sp.start())
        self.stop = pill(tr("Stop", "Durdur"), "media-playback-stop-symbolic", self.sp.stop)
        self.big, self.sub, self.spin = label("Spotify", "page-title"), label("", "dim"), Adw.Spinner(width_request=18, height_request=18)
        self.now, self.err = label("", "dim", wrap=True), label("", "warning", wrap=True)
        self.save = Adw.SwitchRow(title=tr("Download synced songs", "Eşitlenen şarkıları indir"), active=s["sp_download"],
                                  subtitle=tr("Off: they are only streamed. On: a sync also downloads the songs of every list here", "Kapalı: yalnızca akıştan çalınır. Açık: eşitleme buradaki tüm listelerin şarkılarını da indirir"))
        self.save.connect("notify::active", lambda *_: s.__setitem__("sp_download", self.save.get_active()))
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START)
        self.body.append(box(box(self.big, self.sub, vertical=True, hexpand=True), self.sync, self.stop, menu_button("view-more-symbolic", tr("More", "Diğer"), self.menu), spacing=10, margin_end=10))
        self.body.append(box(self.entry, self.go, button("avatar-default-symbolic", tr("All songs of an artist…", "Bir sanatçının tüm şarkıları…"), self.ask_artist, "circular"), spacing=8, margin_end=10))
        self.body.append(box(self.spin, box(self.now, self.err, vertical=True, hexpand=True), spacing=10, margin_end=10))
        opts = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], margin_end=10)
        opts.append(self.save)
        self.body.append(opts)
        self.empty = label(tr("Convert a public Spotify profile: paste its link (Profile → ⋯ → Share → Copy link to profile), pick its playlists, and their songs are found on YouTube Music. "
                              "Sync again later and the playlists follow what changed on Spotify.\n\nOnly public playlists can be read. No Spotify account or password is needed.",
                              "Herkese açık bir Spotify profilini aktar: bağlantısını yapıştır (Profil → ⋯ → Paylaş → Profil bağlantısını kopyala), listelerini seç; şarkılar YouTube Music'te bulunur. "
                              "Sonra yeniden eşitlediğinde listeler Spotify'daki değişiklikleri takip eder.\n\nYalnızca herkese açık listeler okunabilir. Spotify hesabı ya da parola gerekmez."), "dim", wrap=True, margin_top=8)
        self.body.append(Gtk.ScrolledWindow(child=box(self.empty, self.list, vertical=True, margin_end=10, margin_bottom=14), vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.shape = None
        self.sp.listeners.append(self.show)
        self.connect("hidden", lambda *_: self.show in self.sp.listeners and self.sp.listeners.remove(self.show))
        self.connect("showing", lambda *_: self.show in self.sp.listeners or self.sp.listeners.append(self.show))
        self.show()

    def reload(self):
        self.show()

    def show(self):
        sp, d = self.sp, self.sp.d
        run, ps = sp.running, d["playlists"]
        self.big.set_label(d["user"] or "Spotify")
        self.sub.set_label(" · ".join(x for x in (tr(f"{len(ps)} playlists", f"{len(ps)} liste") if ps else "", tr("synced ", "eşitlendi: ") + feeds.ago(d["synced"]) if d["synced"] else "") if x))
        self.spin.set_visible(run)
        self.now.set_label(sp.progress if run else sp.note)
        self.now.set_visible(bool(self.now.get_label()))
        self.err.set_label(sp.error)
        self.err.set_visible(bool(sp.error))
        self.go.set_sensitive(not run)
        self.sync.set_visible(bool(ps) and not run)
        self.stop.set_visible(run)
        self.empty.set_visible(not ps)
        self.list.set_visible(bool(ps))
        shape = [(p["id"], p["name"]) for p in ps]
        if shape != self.shape:
            self.shape = shape
            self.list.remove_all()
            self.rows = {}
            for p in ps:
                r = Adw.ActionRow(title=GLib.markup_escape_text(p["name"]), activatable=True)
                r.connect("activated", lambda _r, id_=p["id"]: self.open(id_))
                r.add_suffix(menu_button("view-more-symbolic", tr("More", "Diğer"), lambda m, id_=p["id"]: self.row_menu(m, id_)))
                self.list.append(r)
                self.rows[p["id"]] = r
        for p in ps:
            n, lost, left = len(p["tracks"]), len(sp.missing(p)), sp.pending(p)
            parts = [tr(f"{n} songs", f"{n} şarkı")] if p.get("read") else [tr("Not read yet", "Henüz okunmadı")]
            if left:
                parts.append(tr(f"{left} to look up", f"{left} aranacak"))
            if lost:
                parts.append(tr(f"{lost} not found", f"{lost} bulunamadı"))
            self.rows[p["id"]].set_subtitle(" · ".join(parts))

    def open(self, id_):
        p = self.sp.get(id_)
        mine = self.win.app.playlists.by_source(f"spotify:{p['kind']}:{p['id']}")
        if mine:
            self.win.open_root(mine["id"])
        else:
            self.win.toast(tr("Sync it first", "Önce eşitle"))

    def menu(self, m):
        m.add(tr("Look for missing songs again", "Bulunamayanları yeniden ara"), lambda: self.sp.start(read_=False, retry=True))
        if self.sp.d["profile"]:
            m.add(tr("Choose playlists again…", "Listeleri yeniden seç…"), lambda: self.find(self.sp.d["profile"]))
        m.add(tr("Forget this profile…", "Bu profili unut…"), lambda: self.win.confirm(
            tr("Forget the Spotify profile?", "Spotify profili unutulsun mu?"), tr("The converted playlists and downloads stay, they just stop following Spotify.", "Aktarılan listeler ve indirilenler kalır, yalnızca Spotify'ı takip etmeyi bırakır."),
            tr("Forget", "Unut"), self.sp.forget))

    def row_menu(self, m, id_):
        p = self.sp.get(id_)
        m.add(tr("Open", "Aç"), lambda: self.open(id_))
        m.add(tr("Sync this one", "Bunu eşitle"), lambda: self.sp.start(only=id_))
        lost = self.sp.missing(p)
        if lost:
            m.add(tr(f"Not found ({len(lost)})…", f"Bulunamayanlar ({len(lost)})…"), lambda: self.missing(p, lost))
        m.section()
        m.add(tr("Stop syncing this one", "Bunu artık eşitleme"), lambda: self.sp.remove(id_))

    def missing(self, p, lost):
        lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START, margin_start=14, margin_end=14, margin_bottom=14)
        d = Adw.Dialog(title=tr("Not found on YouTube Music", "YouTube Music'te bulunamayanlar"), content_width=460, content_height=520)
        for t in lost:
            r = Adw.ActionRow(title=GLib.markup_escape_text(t.title), subtitle=GLib.markup_escape_text(", ".join(t.artists)), activatable=True, tooltip_text=tr("Search by hand", "Elle ara"))
            r.connect("activated", lambda _r, q=t.query: (d.close(), self.win.do_search(q)))
            r.add_suffix(Gtk.Image(icon_name="system-search-symbolic"))
            lst.append(r)
        tv = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=lst, hscrollbar_policy=Gtk.PolicyType.NEVER))
        tv.add_top_bar(Adw.HeaderBar())
        d.set_child(tv)
        d.present(self.win)

    def find(self, text):
        t = spotify.target(text)
        if t and t[0] == "artist":
            self.sp.read_artist(t[1], "", self.releases)
        elif text.strip():
            self.sp.find(text, self.found)

    def found(self, f):
        if not f.lists:
            self.win.info(f.name, tr("This profile shows no public playlists. On Spotify, open a playlist → ⋯ → Add to profile, then try again.",
                                     "Bu profilde herkese açık liste yok. Spotify'da listeyi aç → ⋯ → Profile ekle, sonra yeniden dene."))
            return
        have = {p["id"] for p in self.sp.d["playlists"]}

        def go(picked):
            self.entry.set_text("")
            self.sp.choose(f, picked)
            self.sp.start(only=picked[0][1] if not f.profile else None)
        s = self.win.app.settings
        sw = Gtk.CheckButton(label=tr("Also download the songs", "Şarkıları indir de"), active=s["sp_download"])
        sw.connect("toggled", lambda *_: (s.__setitem__("sp_download", sw.get_active()), self.save.set_active(sw.get_active())))
        check_dialog(self.win, f.name or "Spotify", tr("Which playlists should be converted and kept in sync?", "Hangi listeler aktarılsın ve eşit tutulsun?"),
                     [(x, x[2], "", not have or not f.profile or x[1] in have) for x in f.lists], tr("Convert", "Aktar"), go, sw)

    # ---- artists ----

    def ask_artist(self):
        def go(name):
            self.sp.find_artists(name, lambda found: self.pick_artist(found))
        self.win.ask_name(tr("All songs of an artist", "Bir sanatçının tüm şarkıları"), "", go, tr("Every release is read from Spotify and found on YouTube Music.", "Tüm yayınları Spotify'dan okunur, YouTube Music'te bulunur."), tr("Search", "Ara"))

    def pick_artist(self, found):
        m = Menu()
        for id_, name in found:
            m.add(name, lambda i=id_, n=name: self.sp.read_artist(i, n, self.releases))
        m.popup(self.go)

    def releases(self, r):
        name, rs = r
        kinds = {"album": tr("Album", "Albüm"), "ep": "EP", "single": tr("Single", "Single"), "compilation": tr("Compilation", "Derleme")}
        check_dialog(self.win, name, tr("Which releases?", "Hangi yayınlar?"), [(x, x.name, f"{kinds[x.kind]} · {x.year or ''}".strip(" ·"), x.kind in ("album", "ep")) for x in rs],
                     tr("Find the songs", "Şarkıları bul"), lambda picked: self.sp.match_artist(name, picked, lambda res: self.artist_done(name, res)))

    def artist_done(self, name, res):
        lists, n, total = res
        songs = [t for _, ts in lists for t in ts]
        if not songs:
            self.win.toast(tr("None of the songs were found", "Şarkıların hiçbiri bulunamadı"))
            return
        d = Adw.AlertDialog(heading=name, body=tr(f"{n} of {total} songs were found.", f"{total} şarkıdan {n} tanesi bulundu."), default_response="save", close_response="no")
        for r, text in (("no", tr("Cancel", "Vazgeç")), ("save", tr("Save as a playlist", "Liste olarak kaydet")), ("load", tr("Save and download", "Kaydet ve indir"))):
            d.add_response(r, text)
        d.set_response_appearance("load", Adw.ResponseAppearance.SUGGESTED)

        def go(_, r):
            if r != "no":
                pid = self.win.app.playlists.create(name, songs)
                if r == "load":
                    self.win.download(songs, name)
                self.win.open_root(pid)
        d.connect("response", go)
        d.present(self.win)


# ---- downloads ----

class JobList(RowList):
    @staticmethod
    def key(j):
        return j.id

    def activate_row(self, i):
        self.win.open_job(self.store.get_item(i).t)

    def bulk(self):
        d = self.win.app.downloader
        return [("media-playback-stop-symbolic", tr("Cancel", "İptal et"), lambda js, _b: d.cancel([j for j in js if j.state in ACTIVE])),
                ("view-refresh-symbolic", tr("Try again", "Yeniden dene"), lambda js, _b: d.retry(js)),
                ("edit-clear-all-symbolic", tr("Remove from the list (files stay)", "Listeden kaldır (dosyalar kalır)"), lambda js, _b: d.remove(js))]

    def _setup(self, _, item):
        r = Gtk.Box(spacing=12, css_classes=["track-row"])
        r.item, r.tick, r.cover = item, tick(), Cover(72, height=40)
        r.title, r.info = label("", "t-title"), label("", "label-dim")
        r.bar = Gtk.ProgressBar(css_classes=["thin"], visible=False)
        r.mark = Gtk.Image(css_classes=["dim"], pixel_size=16)
        for w in (r.tick, r.cover, box(r.title, r.info, r.bar, vertical=True, spacing=2, valign=Gtk.Align.CENTER, hexpand=True), r.mark,
                  button("view-more-symbolic", tr("More", "Diğer"), lambda: self.menu(r, None))):
            r.append(w)
        g = Gtk.GestureClick(button=3)
        g.connect("pressed", lambda g_, _n, x, y: self.menu(r, (x, y)))
        r.add_controller(g)
        item.set_child(r)

    def _bind(self, _, item):
        r, r.t = item.get_child(), item.get_item().t
        t = r.t.t
        r.cover.set(t.get("thumb", ""), "video-x-generic-symbolic" if r.t.kind == "video" else "folder-music-symbolic")
        r.title.set_label(t.get("title") or t["key"])
        self.rows.add(r)
        self._state(r)

    def _state(self, r):
        j = r.t
        self._tick(r)
        run = j.state == "running"
        r.bar.set_visible(run)
        size = ""
        if run:
            r.bar.set_fraction(min(j.got / j.total, 1) if j.total > 0 else 0)
            size = f"{j.got / 1e6:.1f} / {j.total / 1e6:.1f} MB" if j.total > 0 else ""
        elif j.size:
            size = f"{j.size / 1e6:.1f} MB"
        state = {"queued": tr("Waiting", "Sırada"), "running": tr("Downloading", "İndiriliyor"), "canceled": tr("Canceled", "İptal edildi"), "failed": j.err}.get(j.state, "")
        kind = (j.note or f"Video {j.p}p") if j.kind == "video" else "Opus" if j.fmt == "opus" else "M4A"
        r.info.set_label(" · ".join(x for x in (state, j.t.get("artist", ""), kind, size, j.batch, feeds.ago(j.at) if j.state == "done" else "") if x))
        r.info.set_tooltip_text(r.info.get_label())
        r.mark.set_from_icon_name({"done": "object-select-symbolic", "failed": "dialog-warning-symbolic", "queued": "content-loading-symbolic"}.get(j.state))

    def menu(self, r, at):
        j, m, d, win = r.t, Menu(), self.win.app.downloader, self.win
        if j.state == "done" and os.path.exists(j.path):
            m.add(tr("Open", "Aç"), lambda: win.open_job(j))
            m.add(tr("Show in its folder", "Klasöründe göster"), lambda: Gtk.FileLauncher(file=Gio.File.new_for_path(j.path)).open_containing_folder(win, None, None))
        if j.state in ACTIVE:
            m.add(tr("Cancel", "İptal et"), lambda: d.cancel([j]))
            if j.batch_id:
                m.add(tr("Cancel all of this list", "Bu listenin tümünü iptal et"), lambda: d.cancel([x for x in d.jobs if x.batch_id == j.batch_id and x.state in ACTIVE]))
        elif j.state != "done":
            m.add(tr("Try again", "Yeniden dene"), lambda: d.retry([j]))
        if j.state not in ACTIVE:
            m.add(tr("Remove from the list (file stays)", "Listeden kaldır (dosya kalır)"), lambda: d.remove([j]))
        m.section()
        m.add(tr("Select", "Seç"), lambda: self.select(j.id))
        m.popup(r, at)


class DownloadsPage(Page):
    root = "downloads"

    def __init__(self, win):
        super().__init__(win, tr("Downloads", "İndirilenler"))
        self.kind = "all"
        self.sub = label("", "dim", hexpand=True)

        def menu(m):
            d = win.app.downloader
            m.add(tr("Try failed ones again", "Başarısızları yeniden dene"), lambda: d.retry([j for j in d.jobs if j.state == "failed"]))
            m.add(tr("Cancel all", "Tümünü iptal et"), lambda: d.cancel([j for j in d.jobs if j.state in ACTIVE]))
            m.add(tr("Clear the list (files stay)", "Listeyi temizle (dosyalar kalır)"), lambda: d.remove(list(d.jobs)))
            m.section()
            m.add(tr("Open the Music folder", "Müzik klasörünü aç"), win.open_music_folder)
            m.add(tr("Open the Videos folder", "Videolar klasörünü aç"), lambda: win.open_folder(win.app.videos))
        self.body.append(box(box(label(tr("Downloads", "İndirilenler"), "page-title"), self.sub, vertical=True, hexpand=True),
                             pill(tr("From a link…", "Bağlantıdan…"), "list-add-symbolic", win.ask_link), menu_button("view-more-symbolic", tr("More", "Diğer"), menu), spacing=10, margin_end=10))
        self.body.append(toggles([("all", tr("All", "Tümü")), ("live", tr("In progress", "Sürüyor")), ("failed", tr("Failed", "Başarısız")), ("done", tr("Finished", "Biten"))], "all", self.pick))
        self.list, self.loader = JobList(win, hexpand=True), Loader()
        self.lists.append(self.list)
        self.body.append(self.loader)
        self.tick = 0
        self.connect("map", lambda *_: self.watch())
        self.reload()

    def pick(self, kind):
        self.kind = kind
        self.reload()

    def reload(self):
        d = self.win.app.downloader
        want = {"all": None, "live": ACTIVE, "failed": ("failed", "canceled"), "done": ("done",)}[self.kind]
        js = [j for j in d.jobs if not want or j.state in want]
        js.sort(key=lambda j: ({"running": 0, "queued": 1}.get(j.state, 2), j.id if j.state in ACTIVE else -j.at))
        if [j.id for j in js] != [j.id for j in self.list.tracks]:
            self.list.set_tracks(js)
        else:
            self.list.refresh()
        n = d.stats(d.jobs)
        self.sub.set_label(" · ".join(x for x in (tr(f"{n['running'] + n['queued']} in progress", f"{n['running'] + n['queued']} sürüyor") if d.busy else "", tr(f"{n['done']} finished", f"{n['done']} bitti"),
                                                  tr(f"{n['failed']} failed", f"{n['failed']} başarısız") if n["failed"] else "") if x))
        self.loader.show(self.list if js else tr("Nothing here.", "Burada bir şey yok."))
        self.watch()

    def watch(self):
        """Progress moves once a second, only while the page is seen and something is running."""
        if not self.tick and self.win.app.downloader.busy and self.get_mapped():
            def step():
                self.list.refresh()
                self.tick = self.tick if self.win.app.downloader.busy and self.get_mapped() else 0
                return bool(self.tick)
            self.tick = GLib.timeout_add(1000, step)
